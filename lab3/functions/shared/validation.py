from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any

SENSOR_TYPES = ("temperature", "humidity", "light", "camera")

SENSOR_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
OBJECT_KEY_RE = re.compile(r"^camera/[A-Za-z0-9_-]{1,64}/[A-Za-z0-9_./-]{1,200}$")

REQUIRED_FIELDS = ("sensor_id", "sensor_type", "value", "unit", "location", "measured_at")


class ValidationError(ValueError):
    pass


def parse_utc(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValidationError(f"{field}: очікується рядок ISO 8601 в UTC")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValidationError(f"{field}: некоректний формат ISO 8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(None):
        raise ValidationError(f"{field}: час має бути в UTC (суфікс Z або +00:00)")
    return parsed.astimezone(timezone.utc)


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{field}: очікується число")
    if not math.isfinite(value):
        raise ValidationError(f"{field}: число має бути скінченним")
    return float(value)


def validate_measurement(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ValidationError("тіло запиту має бути JSON-об'єктом")

    missing = [f for f in REQUIRED_FIELDS if f not in body]
    if missing:
        raise ValidationError(f"відсутні обов'язкові поля: {', '.join(missing)}")

    sensor_id = body["sensor_id"]
    if not isinstance(sensor_id, str) or not SENSOR_ID_RE.match(sensor_id):
        raise ValidationError("sensor_id: рядок 1–64 символи [A-Za-z0-9_-]")

    sensor_type = body["sensor_type"]
    if sensor_type not in SENSOR_TYPES:
        raise ValidationError(f"sensor_type: одне з {', '.join(SENSOR_TYPES)}")

    value = _number(body["value"], "value")

    unit = body["unit"]
    if not isinstance(unit, str) or not unit.strip() or len(unit) > 16:
        raise ValidationError("unit: непорожній рядок до 16 символів")

    location = body["location"]
    if not isinstance(location, dict) or "lat" not in location or "lon" not in location:
        raise ValidationError("location: об'єкт з полями lat і lon")
    lat = _number(location["lat"], "location.lat")
    lon = _number(location["lon"], "location.lon")
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValidationError("location: lat у [-90, 90], lon у [-180, 180]")

    measured_at = parse_utc(body["measured_at"], "measured_at")

    result: dict[str, Any] = {
        "sensor_id": sensor_id,
        "sensor_type": sensor_type,
        "value": value,
        "unit": unit.strip(),
        "location": {"lat": lat, "lon": lon},
        "measured_at": measured_at.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
    }

    if sensor_type == "camera":
        object_key = body.get("object_key")
        if not isinstance(object_key, str) or not OBJECT_KEY_RE.match(object_key) or ".." in object_key:
            raise ValidationError("object_key: обов'язковий для camera, формат camera/<sensor_id>/...")
        if not object_key.startswith(f"camera/{sensor_id}/"):
            raise ValidationError("object_key: має належати цьому sensor_id")
        result["object_key"] = object_key

    return result
