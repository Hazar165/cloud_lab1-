from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import psycopg

from shared import db, dynamo, storage
from shared.http import error, path_param, query, response, unauthorized
from shared.timeutil import iso, now
from shared.validation import SENSOR_ID_RE, ValidationError, parse_utc

log = logging.getLogger()
log.setLevel(logging.INFO)

MAX_LIMIT = 1000
DEFAULT_LIMIT = 100


def sql_row(row: dict[str, Any]) -> dict[str, Any]:
    item = {
        "event_id": str(row["event_id"]),
        "sensor_id": row["sensor_id"],
        "sensor_type": row["sensor_type"],
        "value": row["value"],
        "unit": row["unit"],
        "normalized": {"value": row["normalized_value"], "unit": row["normalized_unit"]},
        "location": {"lat": row["lat"], "lon": row["lon"]},
        "measured_at": iso(row["measured_at"]),
        "received_at": iso(row["received_at"]),
        "processed_at": iso(row["processed_at"]),
        "status": row["status"],
    }
    if row["derived_value"] is not None:
        item["derived"] = {"value": row["derived_value"], "unit": row["derived_unit"]}
    if row["delta"] is not None:
        item["delta"] = row["delta"]
    if row["note"]:
        item["note"] = row["note"]
    if row["object_key"]:
        item["object_key"] = row["object_key"]
    return item


def with_image_url(item: dict[str, Any]) -> dict[str, Any]:
    key = item.get("object_key")
    if key:
        url, expires = storage.read_url(key)
        item["image_url"] = url
        item["image_url_expires_at"] = iso(expires)
    return item


def handler(event, context):
    if (denied := unauthorized(event)) is not None:
        return denied

    sensor_id = path_param(event, "sensor_id")
    if not SENSOR_ID_RE.match(sensor_id):
        return error(400, "sensor_id: рядок 1–64 символи [A-Za-z0-9_-]")

    params = query(event)
    try:
        end = parse_utc(params["to"], "to") if params.get("to") else now()
        start = parse_utc(params["from"], "from") if params.get("from") else end - timedelta(hours=1)
    except ValidationError as exc:
        return error(400, str(exc))
    if start >= end:
        return error(400, "from має бути раніше за to")

    try:
        limit = int(params.get("limit", DEFAULT_LIMIT))
    except ValueError:
        return error(400, "limit: ціле число")
    if not 1 <= limit <= MAX_LIMIT:
        return error(400, f"limit: від 1 до {MAX_LIMIT}")

    source = params.get("source", "sql")
    if source == "sql":
        try:
            db.ensure_schema()
            items = [sql_row(r) for r in db.history(sensor_id, start, end, limit)]
        except psycopg.OperationalError:
            db.reset()
            raise
    elif source == "dynamodb":
        end_inclusive = iso(end - timedelta(milliseconds=1))
        items = dynamo.history(sensor_id, iso(start), end_inclusive, limit)
    else:
        return error(400, "source: sql або dynamodb")

    return response(200, [with_image_url(i) for i in items])
