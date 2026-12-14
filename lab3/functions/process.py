from __future__ import annotations

import json
import logging
import uuid

import psycopg

from shared import db, dynamo, storage
from shared.processing import ProcessingError, process
from shared.validation import ValidationError, parse_utc, validate_measurement

log = logging.getLogger()
log.setLevel(logging.INFO)


def handle_record(record: dict) -> None:
    attempt = record.get("attributes", {}).get("ApproximateReceiveCount", "?")
    try:
        envelope = json.loads(record["body"])
        event_id = str(uuid.UUID(envelope["event_id"]))
        received_at = envelope["received_at"]
        measurement = validate_measurement(envelope["measurement"])
    except (ValueError, KeyError, TypeError, ValidationError) as exc:
        raise ProcessingError(f"некоректний конверт повідомлення: {exc}") from exc

    sensor_id = measurement["sensor_id"]
    measured_at = parse_utc(measurement["measured_at"], "measured_at")

    dynamo.put_raw(event_id, measurement, received_at)

    if measurement["sensor_type"] == "camera":
        size = storage.object_size(measurement["object_key"])
        if size is None:
            raise ProcessingError(f"об'єкт {measurement['object_key']} не знайдено в S3")
        measurement["value"] = float(size)

    db.ensure_schema()
    previous = None if measurement["sensor_type"] == "camera" else db.previous_value(sensor_id, measured_at)
    result = process(measurement, previous)

    inserted = db.insert_measurement(
        {
            "event_id": event_id,
            "sensor_id": sensor_id,
            "sensor_type": measurement["sensor_type"],
            "value": measurement["value"],
            "unit": measurement["unit"],
            "normalized_value": result.normalized_value,
            "normalized_unit": result.normalized_unit,
            "derived_value": result.derived_value,
            "derived_unit": result.derived_unit,
            "delta": result.delta,
            "status": result.status,
            "note": result.note,
            "lat": measurement["location"]["lat"],
            "lon": measurement["location"]["lon"],
            "object_key": measurement.get("object_key"),
            "measured_at": measured_at,
            "received_at": parse_utc(received_at, "received_at"),
        }
    )
    log.info(
        "%s event=%s sensor=%s type=%s value=%s%s status=%s attempt=%s",
        "stored" if inserted else "duplicate-skipped",
        event_id,
        sensor_id,
        measurement["sensor_type"],
        result.normalized_value,
        result.normalized_unit,
        result.status,
        attempt,
    )


def handler(event, context):
    failures = []
    for record in event.get("Records", []):
        try:
            handle_record(record)
        except psycopg.OperationalError as exc:
            db.reset()
            log.error("database error sqs_id=%s: %s", record["messageId"], exc)
            failures.append({"itemIdentifier": record["messageId"]})
        except Exception as exc:
            attempt = record.get("attributes", {}).get("ApproximateReceiveCount", "?")
            log.error("cannot process sqs_id=%s attempt=%s: %s", record["messageId"], attempt, exc)
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}
