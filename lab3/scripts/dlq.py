from __future__ import annotations

import json
import os
import sys

import boto3

USAGE = "usage: python scripts/dlq.py peek | resubmit <event_id> | purge <event_id> | redrive-all"

sqs = boto3.client("sqs", region_name=os.environ.get("AWS_REGION"))
DLQ_URL = os.environ["DLQ_URL"]
QUEUE_URL = os.environ["QUEUE_URL"]


def receive(visibility: int) -> list[dict]:
    return sqs.receive_message(
        QueueUrl=DLQ_URL,
        MaxNumberOfMessages=10,
        VisibilityTimeout=visibility,
        WaitTimeSeconds=2,
        AttributeNames=["All"],
        MessageAttributeNames=["All"],
    ).get("Messages", [])


def peek() -> None:
    seen: dict[str, dict] = {}
    for _ in range(5):
        batch = receive(visibility=15)
        if not batch:
            break
        for m in batch:
            seen.setdefault(m["MessageId"], m)
    for m in seen.values():
        sqs.change_message_visibility(QueueUrl=DLQ_URL, ReceiptHandle=m["ReceiptHandle"], VisibilityTimeout=0)
    print("DLQ messages:", len(seen))
    for m in seen.values():
        print(json.dumps({
            "sqs_message_id": m["MessageId"],
            "receive_count": m["Attributes"].get("ApproximateReceiveCount"),
            "body": json.loads(m["Body"]),
        }, ensure_ascii=False, indent=2))


def take(event_id: str, fix: bool) -> None:
    for m in receive(visibility=30):
        body = json.loads(m["Body"])
        if body.get("event_id") != event_id:
            sqs.change_message_visibility(QueueUrl=DLQ_URL, ReceiptHandle=m["ReceiptHandle"], VisibilityTimeout=0)
            continue
        if fix:
            print("current body:", json.dumps(body["measurement"], ensure_ascii=False))
            unit = input("new unit (empty — keep): ").strip()
            if unit:
                body["measurement"]["unit"] = unit
            sqs.send_message(QueueUrl=QUEUE_URL, MessageBody=json.dumps(body, ensure_ascii=False))
            print("resubmitted", event_id)
        else:
            print("purged", event_id)
        sqs.delete_message(QueueUrl=DLQ_URL, ReceiptHandle=m["ReceiptHandle"])
        return
    print("not found:", event_id)


def redrive_all() -> None:
    dlq_arn = sqs.get_queue_attributes(QueueUrl=DLQ_URL, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    task = sqs.start_message_move_task(SourceArn=dlq_arn)
    print("move task:", task["TaskHandle"])


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(USAGE)
    command = sys.argv[1]
    if command == "peek":
        peek()
    elif command in ("resubmit", "purge") and len(sys.argv) == 3:
        take(sys.argv[2], fix=command == "resubmit")
    elif command == "redrive-all":
        redrive_all()
    else:
        sys.exit(USAGE)
