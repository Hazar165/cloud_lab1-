from __future__ import annotations

import json
import time
from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key

from .config import env

RAW_TTL_SECONDS = 30 * 24 * 3600

_table = None


def table():
    global _table
    if _table is None:
        _table = boto3.resource("dynamodb").Table(env("RAW_TABLE"))
    return _table


def _to_dynamo(value: Any) -> Any:
    return json.loads(json.dumps(value), parse_float=Decimal)


def _from_dynamo(value: Any) -> Any:
    if isinstance(value, list):
        return [_from_dynamo(v) for v in value]
    if isinstance(value, dict):
        return {k: _from_dynamo(v) for k, v in value.items()}
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def put_raw(event_id: str, raw: dict[str, Any], received_at: str) -> None:
    item = _to_dynamo(raw)
    item["event_id"] = event_id
    item["received_at"] = received_at
    item["expires_at"] = int(time.time()) + RAW_TTL_SECONDS
    table().put_item(Item=item)


def history(sensor_id: str, start: str, end_inclusive: str, limit: int) -> list[dict[str, Any]]:
    result = table().query(
        KeyConditionExpression=Key("sensor_id").eq(sensor_id) & Key("measured_at").between(start, end_inclusive),
        ScanIndexForward=False,
        Limit=limit,
    )
    items = []
    for item in result.get("Items", []):
        item.pop("expires_at", None)
        items.append(_from_dynamo(item))
    return items
