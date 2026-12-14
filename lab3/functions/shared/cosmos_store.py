from __future__ import annotations

import threading
from typing import Any

from azure.cosmos import CosmosClient

from .config import env, optional

_container = None
_lock = threading.Lock()


def enabled() -> bool:
    return bool(optional("COSMOS_ENDPOINT") and optional("COSMOS_KEY"))


def container():
    global _container
    if _container is None:
        with _lock:
            if _container is None:
                client = CosmosClient(env("COSMOS_ENDPOINT"), credential=env("COSMOS_KEY"))
                _container = client.get_database_client(env("COSMOS_DATABASE", "telemetry")) \
                    .get_container_client(env("COSMOS_CONTAINER", "raw_measurements"))
    return _container


def upsert_raw(event_id: str, raw: dict[str, Any], received_at: str) -> None:
    doc = dict(raw)
    doc["id"] = event_id
    doc["received_at"] = received_at
    container().upsert_item(doc)


def history(sensor_id: str, start: str, end: str, limit: int) -> list[dict[str, Any]]:
    query = (
        "SELECT TOP @limit c.id, c.sensor_id, c.sensor_type, c[\"value\"], c.unit, "
        "c.location, c.measured_at, c.received_at, c.object_key "
        "FROM c WHERE c.sensor_id = @sensor_id "
        "AND c.measured_at >= @start AND c.measured_at < @end "
        "ORDER BY c.measured_at DESC"
    )
    items = container().query_items(
        query=query,
        parameters=[
            {"name": "@limit", "value": limit},
            {"name": "@sensor_id", "value": sensor_id},
            {"name": "@start", "value": start},
            {"name": "@end", "value": end},
        ],
        partition_key=sensor_id,
    )
    return [{k: v for k, v in item.items() if not k.startswith("_")} for item in items]
