import boto3
import datetime
import os
import csv

# AWS clients
ec2 = boto3.client('ec2')
ssm = boto3.client('ssm')
s3 = boto3.client('s3')
sns = boto3.client('sns')

#  Environment variables
BUCKET_NAME = os.environ['BUCKET_NAME']
TOPIC_ARN = os.environ['TOPIC_ARN']

print("DEBUG TOPIC_ARN:", TOPIC_ARN)

# Batch ID
BATCH_ID = f"batch-{datetime.date.today()}"


#  Get snapshot name
def get_snapshot_name(snapshot):
    if 'Tags' in snapshot:
        for tag in snapshot['Tags']:
            if tag['Key'].lower() == 'name':
                return tag['Value']
    return "N/A"


# Check approval
def is_batch_approved():
    try:
        response = ssm.get_parameter(
            Name=f"/snapshot-cleanup/{BATCH_ID}"
        )
        return response['Parameter']['Value'].lower() == "approved"
    except:
        return False


#  Filter "unisure"
def has_unisure_tag(snapshot):
    if 'Tags' in snapshot:
        for tag in snapshot['Tags']:
            if 'unisure' in tag['Value'].lower():
                return True
    return False


#  Send approval email
def send_approval_email(snapshots):
    message = f"""
⚠️ Approval Required for Snapshot Cleanup

Batch ID: {BATCH_ID}

Snapshots identified:

{chr(10).join(snapshots)}

Please approve in AWS:
Systems Manager → Parameter Store
Path: /snapshot-cleanup/{BATCH_ID}
"""

    sns.publish(
        TopicArn=TOPIC_ARN,
        Subject="⚠️ Approval Required - Snapshot Cleanup",
        Message=message
    )


#  Create CSV report
def create_csv(deleted_snapshots, snapshot_map):
    file_path = "/tmp/deleted_snapshots.csv"

    with open(file_path, "w", newline="") as file:
        writer = csv.writer(file)

        # Header
        writer.writerow(["Snapshot ID", "Snapshot Name", "Deleted Time"])

        for snap_id in deleted_snapshots:
            writer.writerow([
                snap_id,
                snapshot_map.get(snap_id, "N/A"),
                datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
            ])

    return file_path


#  Upload to S3 with 7‑day link
def upload_to_s3(file_path):
    key = f"reports/deleted_{BATCH_ID}.csv"

    s3.upload_file(
        Filename=file_path,
        Bucket=BUCKET_NAME,
        Key=key,
        ExtraArgs={
            "ContentType": "text/csv",
            "ContentDisposition": "attachment"
        }
    )

    url = s3.generate_presigned_url(
        'get_object',
        Params={'Bucket': BUCKET_NAME, 'Key': key},
        ExpiresIn=604800   #  7 days
    )

    return url


#  Send report email
def send_result_email(url, count):
    message = f"""
  Snapshot Cleanup Completed

Batch ID: {BATCH_ID}
Total Deleted: {count}

Download Report:
{url}
"""

    sns.publish(
        TopicArn=TOPIC_ARN,
        Subject=" Snapshot Deletion Report",
        Message=message
    )


#  MAIN FUNCTION
def lambda_handler(event, context):

    snapshots = ec2.describe_snapshots(OwnerIds=['self'])['Snapshots']

    target_snapshots = []

    #  Filter snapshots
    for snapshot in snapshots:
        if has_unisure_tag(snapshot):
            target_snapshots.append(snapshot)

    print("Matching snapshots:", [s['SnapshotId'] for s in target_snapshots])

    #  CASE 1: No snapshots at all → send message
    if not target_snapshots:
        message = f"""
Snapshots Report:

No snapshot found older than 1 min
"""

        sns.publish(
            TopicArn=TOPIC_ARN,
            Subject="Snapshots Report",
            Message=message
        )

        return {"status": "No snapshots found"}

    #  CASE 2: Approval pending
    if not is_batch_approved():
        send_approval_email([s['SnapshotId'] for s in target_snapshots])
        print("Approval email sent")

        return {"status": "Waiting for approval"}

    #  CASE 3: Delete snapshots
    deleted = []
    snapshot_map = {}

    for snapshot in target_snapshots:
        snap_id = snapshot['SnapshotId']
        snapshot_map[snap_id] = get_snapshot_name(snapshot)

        try:
            ec2.delete_snapshot(SnapshotId=snap_id)
            print(f"Deleted: {snap_id}")
            deleted.append(snap_id)
        except Exception as e:
            print(f"Error deleting {snap_id}: {str(e)}")

    #  CASE 4: No deletions after approval
    if not deleted:
        message = f"""
Snapshots Report:

No snapshot found older than 1 min
"""

        sns.publish(
            TopicArn=TOPIC_ARN,
            Subject="Snapshots Report",
            Message=message
        )

        return {"status": "No snapshots deleted"}

    #  CASE 5: Send CSV report
    file_path = create_csv(deleted, snapshot_map)
    url = upload_to_s3(file_path)
    send_result_email(url, len(deleted))

    return {
        "status": "Completed",
        "deleted": len(deleted),
        "report": url
    }