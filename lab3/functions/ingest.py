from __future__ import annotations

import json
import logging
import uuid

import boto3

from shared.config import env
from shared.http import BadRequest, error, json_body, response, unauthorized
from shared.timeutil import iso, now
from shared.validation import ValidationError, validate_measurement

log = logging.getLogger()
log.setLevel(logging.INFO)

sqs = boto3.client("sqs")


def handler(event, context):
    if (denied := unauthorized(event)) is not None:
        return denied

    try:
        measurement = validate_measurement(json_body(event))
    except (BadRequest, ValidationError) as exc:
        return error(400, str(exc))

    event_id = str(uuid.uuid4())
    envelope = {
        "event_id": event_id,
        "received_at": iso(now()),
        "measurement": measurement,
    }
    sent = sqs.send_message(
        QueueUrl=env("QUEUE_URL"),
        MessageBody=json.dumps(envelope, ensure_ascii=False),
        MessageAttributes={
            "sensor_type": {"DataType": "String", "StringValue": measurement["sensor_type"]},
            "event_id": {"DataType": "String", "StringValue": event_id},
        },
    )
    log.info("queued event=%s sqs_id=%s sensor=%s", event_id, sent["MessageId"], measurement["sensor_id"])
    return response(202, {"message_id": event_id, "status": "queued"})
