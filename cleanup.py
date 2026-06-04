import boto3
import datetime
import os
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
from email.mime.text import MIMEText
from openpyxl import Workbook

# AWS clients
ec2 = boto3.client('ec2', region_name='us-east-1')
ssm = boto3.client('ssm', region_name='us-east-1')
ses = boto3.client('ses', region_name='us-east-1')

# Email config
SENDER = "akhilaab7406@gmail.com"
RECEIVER = "akhilaab7406@gmail.com"

# Parameter
BATCH_ID = "batch-latest"


#  Ensure parameter exists (only once)
def ensure_parameter_exists():
    try:
        ssm.get_parameter(Name=f"/snapshot-cleanup/{BATCH_ID}")
        print(" Parameter exists")
    except ssm.exceptions.ParameterNotFound:
        print(" Creating parameter...")
        ssm.put_parameter(
            Name=f"/snapshot-cleanup/{BATCH_ID}",
            Value="pending",
            Type="String"
        )


#  Check approval
def is_approved():
    try:
        response = ssm.get_parameter(Name=f"/snapshot-cleanup/{BATCH_ID}")
        value = response['Parameter']['Value']
        print("DEBUG VALUE:", value)
        return value.strip().lower() == "approved"
    except:
        return False


#  Reset approval
def reset_approval():
    ssm.put_parameter(
        Name=f"/snapshot-cleanup/{BATCH_ID}",
        Value="pending",
        Type="String",
        Overwrite=True
    )
    print(" Reset → pending")


#  Helpers
def get_snapshot_name(snapshot):
    if 'Tags' in snapshot:
        for tag in snapshot['Tags']:
            if tag['Key'].lower() == 'name':
                return tag['Value']
    return "N/A"


def get_snapshot_age(start_time):
    return (datetime.datetime.utcnow() - start_time.replace(tzinfo=None)).days


def has_unisure_tag(snapshot):
    if 'Tags' in snapshot:
        for tag in snapshot['Tags']:
            if 'unisure' in tag['Value'].lower():
                return True
    return False


#  Excel
def create_detection_excel(snapshots, file):
    wb = Workbook()
    ws = wb.active

    ws.append(["Snapshot ID", "Name", "Created", "Age"])

    for s in snapshots:
        ws.append([
            s['SnapshotId'],
            get_snapshot_name(s),
            s['StartTime'].strftime("%Y-%m-%d %H:%M:%S"),
            get_snapshot_age(s['StartTime'])
        ])

    wb.save(file)


def create_deletion_excel(snapshots, file):
    wb = Workbook()
    ws = wb.active

    ws.append(["Snapshot ID", "Name", "Created", "Age", "Deleted Time"])

    for s in snapshots:
        ws.append([
            s['SnapshotId'],
            get_snapshot_name(s),
            s['StartTime'].strftime("%Y-%m-%d %H:%M:%S"),
            get_snapshot_age(s['StartTime']),
            datetime.datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        ])

    wb.save(file)


#  Email (with attachment)
def send_email_attachment(file, subject, body):
    msg = MIMEMultipart()
    msg['Subject'] = subject
    msg['From'] = SENDER
    msg['To'] = RECEIVER

    msg.attach(MIMEText(body, 'plain'))

    with open(file, "rb") as f:
        part = MIMEApplication(f.read())
        part.add_header('Content-Disposition', 'attachment', filename=file)
        msg.attach(part)

    ses.send_raw_email(
        Source=SENDER,
        Destinations=[RECEIVER],
        RawMessage={'Data': msg.as_string()}
    )


#  Simple email (no attachment)
def send_simple_email(subject, body):
    ses.send_email(
        Source=SENDER,
        Destination={'ToAddresses': [RECEIVER]},
        Message={
            'Subject': {'Data': subject},
            'Body': {'Text': {'Data': body}}
        }
    )


#  MAIN
def main():

    print("\n===== NEW EXECUTION =====")

    ensure_parameter_exists()

    snapshots = ec2.describe_snapshots(OwnerIds=['self'])['Snapshots']
    target = [s for s in snapshots if has_unisure_tag(s)]

    total_found = len(target)
    print("Total Found:", total_found)

    #  NO SNAPSHOT CASE (NO EXCEL )
    if total_found == 0:
        send_simple_email(
            "No older snapshot found",
            "No of snapshot found: 0"
        )
        return

    #  NOT APPROVED → DETECTION MAIL
    if not is_approved():

        if not os.path.exists("snapshot_detection.xlsx"):

            file = "snapshot_detection.xlsx"
            create_detection_excel(target, file)

            body = f"""
Total number of older snapshots found: {total_found}

Approve in SSM Parameter Store:

Name: /snapshot-cleanup/{BATCH_ID}
Value: approved
"""

            send_email_attachment(
                file,
                "Snapshot Detection Report",
                body
            )
            print(" Detection email sent")

        return

    #  APPROVED → DELETE
    deleted = []

    for s in target:
        try:
            ec2.delete_snapshot(SnapshotId=s['SnapshotId'])
            deleted.append(s)
            print("Deleted:", s['SnapshotId'])
        except Exception as e:
            print("Error:", e)

    total_deleted = len(deleted)

    if total_deleted == 0:
        return

    file = "deleted_snapshots.xlsx"
    create_deletion_excel(deleted, file)

    body = f"""
Snapshot cleanup completed.

No of deleted snapshots: {total_deleted}
"""

    send_email_attachment(
        file,
        "Snapshot Cleanup Completed",
        body
    )

    print(" Deletion email sent")

    #  Cleanup detection file
    if os.path.exists("snapshot_detection.xlsx"):
        os.remove("snapshot_detection.xlsx")

    reset_approval()


#  ENTRY
if __name__ == "__main__":
    main()