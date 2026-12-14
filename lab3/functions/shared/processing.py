from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


class ProcessingError(Exception):
    pass


@dataclass(frozen=True)
class Result:
    normalized_value: float
    normalized_unit: str
    derived_value: float | None
    derived_unit: str | None
    delta: float | None
    status: str
    note: str | None


TEMPERATURE_RANGE_C = (-40.0, 85.0)
HUMIDITY_RANGE_PCT = (0.0, 100.0)
LIGHT_RANGE_LUX = (0.0, 65535.0)

TEMPERATURE_JUMP_C = 5.0
HUMIDITY_JUMP_PCT = 15.0
LIGHT_JUMP_RATIO = 3.0
LUX_PER_FOOTCANDLE = 10.7639
CAMERA_MAX_BYTES = 1_048_576


def _to_celsius(value: float, unit: str) -> float:
    u = unit.strip().lower().replace("°", "")
    if u in ("c", "celsius"):
        return value
    if u in ("f", "fahrenheit"):
        return (value - 32.0) * 5.0 / 9.0
    if u in ("k", "kelvin"):
        return value - 273.15
    raise ProcessingError(f"temperature: невідома одиниця '{unit}'")


def _in_range(value: float, bounds: tuple[float, float]) -> bool:
    return bounds[0] <= value <= bounds[1]


def process_temperature(msg: dict[str, Any], previous: float | None) -> Result:
    celsius = round(_to_celsius(msg["value"], msg["unit"]), 3)
    fahrenheit = round(celsius * 9.0 / 5.0 + 32.0, 3)
    delta = None if previous is None else round(celsius - previous, 3)

    if not _in_range(celsius, TEMPERATURE_RANGE_C):
        status, note = "out_of_range", f"поза діапазоном {TEMPERATURE_RANGE_C} °C"
    elif delta is not None and abs(delta) > TEMPERATURE_JUMP_C:
        status, note = "anomaly", f"стрибок {delta:+.2f} °C"
    else:
        status, note = "ok", None
    return Result(celsius, "C", fahrenheit, "F", delta, status, note)


def process_humidity(msg: dict[str, Any], previous: float | None) -> Result:
    u = msg["unit"].strip().lower()
    if u in ("%", "pct", "percent", "%rh", "rh"):
        pct = msg["value"]
    elif u in ("fraction", "ratio"):
        pct = msg["value"] * 100.0
    else:
        raise ProcessingError(f"humidity: невідома одиниця '{msg['unit']}'")
    pct = round(pct, 3)
    delta = None if previous is None else round(pct - previous, 3)

    if not _in_range(pct, HUMIDITY_RANGE_PCT):
        status, note = "out_of_range", "відносна вологість поза 0–100 %"
    elif delta is not None and abs(delta) > HUMIDITY_JUMP_PCT:
        status, note = "anomaly", f"стрибок {delta:+.2f} %"
    else:
        status, note = "ok", None
    return Result(pct, "%", None, None, delta, status, note)


def process_light(msg: dict[str, Any], previous: float | None) -> Result:
    u = msg["unit"].strip().lower()
    if u in ("lx", "lux"):
        lux = msg["value"]
    elif u in ("fc", "footcandle", "footcandles"):
        lux = msg["value"] * LUX_PER_FOOTCANDLE
    else:
        raise ProcessingError(f"light: невідома одиниця '{msg['unit']}'")
    lux = round(lux, 3)
    footcandles = round(lux / LUX_PER_FOOTCANDLE, 3)
    delta = None if previous is None else round(lux - previous, 3)

    if not _in_range(lux, LIGHT_RANGE_LUX):
        status, note = "out_of_range", f"поза діапазоном {LIGHT_RANGE_LUX} lx"
    elif previous is not None and previous > 1 and lux > 1 and (
        lux / previous > LIGHT_JUMP_RATIO or previous / lux > LIGHT_JUMP_RATIO
    ):
        status, note = "anomaly", f"зміна в {max(lux / previous, previous / lux):.1f} раза"
    else:
        status, note = "ok", None
    return Result(lux, "lx", footcandles, "fc", delta, status, note)


def process_camera(msg: dict[str, Any], previous: float | None) -> Result:
    if msg["unit"].strip().lower() not in ("b", "byte", "bytes"):
        raise ProcessingError(f"camera: невідома одиниця '{msg['unit']}'")
    size = msg["value"]
    if size <= 0 or size > CAMERA_MAX_BYTES:
        status, note = "out_of_range", "розмір знімка поза 1 Б – 1 МБ"
    else:
        status, note = "ok", None
    return Result(size, "bytes", None, None, None, status, note)


HANDLERS: dict[str, Callable[[dict[str, Any], float | None], Result]] = {
    "temperature": process_temperature,
    "humidity": process_humidity,
    "light": process_light,
    "camera": process_camera,
}


def process(msg: dict[str, Any], previous: float | None) -> Result:
    handler = HANDLERS.get(msg.get("sensor_type"))
    if handler is None:
        raise ProcessingError(f"невідомий sensor_type '{msg.get('sensor_type')}'")
    return handler(msg, previous)
