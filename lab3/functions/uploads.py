from __future__ import annotations

from shared import storage
from shared.http import BadRequest, error, json_body, response, unauthorized
from shared.timeutil import iso, now
from shared.validation import SENSOR_ID_RE


def handler(event, context):
    if (denied := unauthorized(event)) is not None:
        return denied
    try:
        body = json_body(event)
    except BadRequest as exc:
        return error(400, str(exc))
    sensor_id = body.get("sensor_id") if isinstance(body, dict) else None
    if not isinstance(sensor_id, str) or not SENSOR_ID_RE.match(sensor_id):
        return error(400, "sensor_id: рядок 1–64 символи [A-Za-z0-9_-]")

    object_key = storage.new_object_key(sensor_id, now())
    url, expires = storage.upload_url(object_key)
    return response(
        201,
        {
            "object_key": object_key,
            "upload_url": url,
            "method": "PUT",
            "headers": {"content-type": "image/png"},
            "expires_at": iso(expires),
        },
    )
