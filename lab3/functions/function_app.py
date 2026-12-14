from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import azure.functions as func

from shared import blobs, cosmos_store, db
from shared.config import api_key_ok
from shared.processing import ProcessingError, process
from shared.validation import SENSOR_ID_RE, ValidationError, parse_utc, validate_measurement

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)
log = logging.getLogger("lab3")

MAX_HISTORY_LIMIT = 1000
DEFAULT_HISTORY_LIMIT = 100


def _json(body: Any, status: int) -> func.HttpResponse:
    return func.HttpResponse(
        json.dumps(body, ensure_ascii=False, default=str),
        status_code=status,
        mimetype="application/json",
        charset="utf-8",
    )


def _error(status: int, message: str) -> func.HttpResponse:
    return _json({"error": message}, status)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _unauthorized(req: func.HttpRequest) -> func.HttpResponse | None:
    if not api_key_ok(req.headers.get("x-api-key")):
        return _error(401, "відсутній або невірний заголовок x-api-key")
    return None


@app.function_name("ingest")
@app.route(route="measurements", methods=["POST"])
@app.service_bus_queue_output(
    arg_name="out",
    connection="SERVICEBUS_CONNECTION",
    queue_name="%SERVICEBUS_QUEUE%",
)
def ingest(req: func.HttpRequest, out: func.Out[str]) -> func.HttpResponse:
    if (denied := _unauthorized(req)) is not None:
        return denied

    try:
        body = req.get_json()
    except ValueError:
        return _error(400, "тіло запиту не є коректним JSON")

    try:
        measurement = validate_measurement(body)
    except ValidationError as exc:
        return _error(400, str(exc))

    event_id = str(uuid.uuid4())
    envelope = {
        "event_id": event_id,
        "received_at": _iso(datetime.now(timezone.utc)),
        "measurement": measurement,
    }
    out.set(json.dumps(envelope, ensure_ascii=False))
    return _json({"message_id": event_id, "status": "queued"}, 202)


@app.function_name("process_measurement")
@app.service_bus_queue_trigger(
    arg_name="msg",
    connection="SERVICEBUS_CONNECTION",
    queue_name="%SERVICEBUS_QUEUE%",
)
def process_measurement(msg: func.ServiceBusMessage) -> None:
    delivery = msg.delivery_count
    try:
        envelope = json.loads(msg.get_body().decode("utf-8"))
        event_id = str(uuid.UUID(envelope["event_id"]))
        received_at = envelope["received_at"]
        measurement = validate_measurement(envelope["measurement"])
    except (ValueError, KeyError, TypeError, ValidationError) as exc:
        log.error("poison message sb_id=%s delivery=%s: %s", msg.message_id, delivery, exc)
        raise ProcessingError(f"некоректний конверт повідомлення: {exc}") from exc

    sensor_id = measurement["sensor_id"]
    measured_at = parse_utc(measurement["measured_at"], "measured_at")

    if cosmos_store.enabled():
        cosmos_store.upsert_raw(event_id, measurement, received_at)

    if measurement["sensor_type"] == "camera":
        size = blobs.object_size(measurement["object_key"]) if blobs.enabled() else None
        if size is None:
            raise ProcessingError(f"об'єкт {measurement['object_key']} не знайдено в сховищі")
        measurement["value"] = float(size)

    db.ensure_schema()
    previous = None if measurement["sensor_type"] == "camera" else db.previous_value(sensor_id, measured_at)

    try:
        result = process(measurement, previous)
    except ProcessingError as exc:
        log.error("cannot process event=%s sensor=%s delivery=%s: %s", event_id, sensor_id, delivery, exc)
        raise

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
        "%s event=%s sensor=%s type=%s value=%s%s status=%s delivery=%s",
        "stored" if inserted else "duplicate-skipped",
        event_id,
        sensor_id,
        measurement["sensor_type"],
        result.normalized_value,
        result.normalized_unit,
        result.status,
        delivery,
    )


def _sql_row(row: dict[str, Any]) -> dict[str, Any]:
    item = {
        "event_id": str(row["event_id"]),
        "sensor_id": row["sensor_id"],
        "sensor_type": row["sensor_type"],
        "value": row["value"],
        "unit": row["unit"],
        "normalized": {"value": row["normalized_value"], "unit": row["normalized_unit"]},
        "location": {"lat": row["lat"], "lon": row["lon"]},
        "measured_at": _iso(row["measured_at"]),
        "received_at": _iso(row["received_at"]),
        "processed_at": _iso(row["processed_at"]),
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


def _with_image_url(item: dict[str, Any]) -> dict[str, Any]:
    key = item.get("object_key")
    if key and blobs.enabled():
        url, expires = blobs.read_url(key)
        item["image_url"] = url
        item["image_url_expires_at"] = _iso(expires)
    return item


@app.function_name("history")
@app.route(route="sensors/{sensor_id}/history", methods=["GET"])
def history(req: func.HttpRequest) -> func.HttpResponse:
    if (denied := _unauthorized(req)) is not None:
        return denied

    sensor_id = req.route_params.get("sensor_id", "")
    if not SENSOR_ID_RE.match(sensor_id):
        return _error(400, "sensor_id: рядок 1–64 символи [A-Za-z0-9_-]")

    try:
        end = parse_utc(req.params["to"], "to") if req.params.get("to") else datetime.now(timezone.utc)
        start = parse_utc(req.params["from"], "from") if req.params.get("from") else end - timedelta(hours=1)
    except ValidationError as exc:
        return _error(400, str(exc))
    if start >= end:
        return _error(400, "from має бути раніше за to")

    try:
        limit = int(req.params.get("limit", DEFAULT_HISTORY_LIMIT))
    except ValueError:
        return _error(400, "limit: ціле число")
    if not 1 <= limit <= MAX_HISTORY_LIMIT:
        return _error(400, f"limit: від 1 до {MAX_HISTORY_LIMIT}")

    source = req.params.get("source", "sql")
    if source == "sql":
        db.ensure_schema()
        items = [_sql_row(r) for r in db.history(sensor_id, start, end, limit)]
    elif source == "cosmos":
        if not cosmos_store.enabled():
            return _error(501, "Cosmos DB не налаштовано")
        items = cosmos_store.history(sensor_id, _iso(start), _iso(end), limit)
    else:
        return _error(400, "source: sql або cosmos")

    return _json([_with_image_url(i) for i in items], 200)


@app.function_name("create_upload_url")
@app.route(route="uploads", methods=["POST"])
def create_upload_url(req: func.HttpRequest) -> func.HttpResponse:
    if (denied := _unauthorized(req)) is not None:
        return denied
    if not blobs.enabled():
        return _error(501, "Blob Storage не налаштовано")
    try:
        body = req.get_json()
    except ValueError:
        return _error(400, "тіло запиту не є коректним JSON")
    sensor_id = body.get("sensor_id") if isinstance(body, dict) else None
    if not isinstance(sensor_id, str) or not SENSOR_ID_RE.match(sensor_id):
        return _error(400, "sensor_id: рядок 1–64 символи [A-Za-z0-9_-]")

    object_key = blobs.new_object_key(sensor_id, datetime.now(timezone.utc))
    url, expires = blobs.upload_url(object_key)
    return _json(
        {
            "object_key": object_key,
            "upload_url": url,
            "method": "PUT",
            "headers": {"x-ms-blob-type": "BlockBlob", "content-type": "image/png"},
            "expires_at": _iso(expires),
        },
        201,
    )
