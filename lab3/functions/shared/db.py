from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .config import env

log = logging.getLogger(__name__)

_conn: psycopg.Connection | None = None
_schema_ready = False

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS measurements (
    event_id         uuid PRIMARY KEY,
    sensor_id        text             NOT NULL,
    sensor_type      text             NOT NULL
                     CHECK (sensor_type IN ('temperature', 'humidity', 'light', 'camera')),
    value            double precision NOT NULL,
    unit             text             NOT NULL,
    normalized_value double precision NOT NULL,
    normalized_unit  text             NOT NULL,
    derived_value    double precision,
    derived_unit     text,
    delta            double precision,
    status           text             NOT NULL
                     CHECK (status IN ('ok', 'out_of_range', 'anomaly')),
    note             text,
    lat              double precision NOT NULL,
    lon              double precision NOT NULL,
    object_key       text,
    measured_at      timestamptz      NOT NULL,
    received_at      timestamptz      NOT NULL,
    processed_at     timestamptz      NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS measurements_sensor_time_idx
    ON measurements (sensor_id, measured_at DESC);
"""


def connection() -> psycopg.Connection:
    global _conn
    if _conn is None or _conn.closed or _conn.broken:
        _conn = psycopg.connect(
            env("PG_DSN"),
            autocommit=True,
            connect_timeout=10,
            application_name="lab3-lambda",
        )
    return _conn


def reset() -> None:
    global _conn
    if _conn is not None:
        try:
            _conn.close()
        except Exception:
            pass
    _conn = None


def ensure_schema() -> None:
    global _schema_ready
    if _schema_ready:
        return
    conn = connection()
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(3003)")
        conn.execute(SCHEMA_SQL)
    _schema_ready = True


def previous_value(sensor_id: str, measured_at: datetime) -> float | None:
    with connection().cursor() as cur:
        row = cur.execute(
            """
            SELECT normalized_value FROM measurements
            WHERE sensor_id = %s AND measured_at < %s
            ORDER BY measured_at DESC
            LIMIT 1
            """,
            (sensor_id, measured_at),
        ).fetchone()
    return None if row is None else row[0]


def insert_measurement(record: dict[str, Any]) -> bool:
    with connection().cursor() as cur:
        row = cur.execute(
            """
            INSERT INTO measurements (
                event_id, sensor_id, sensor_type, value, unit,
                normalized_value, normalized_unit, derived_value, derived_unit,
                delta, status, note, lat, lon, object_key, measured_at, received_at
            ) VALUES (
                %(event_id)s, %(sensor_id)s, %(sensor_type)s, %(value)s, %(unit)s,
                %(normalized_value)s, %(normalized_unit)s, %(derived_value)s, %(derived_unit)s,
                %(delta)s, %(status)s, %(note)s, %(lat)s, %(lon)s, %(object_key)s,
                %(measured_at)s, %(received_at)s
            )
            ON CONFLICT (event_id) DO NOTHING
            RETURNING event_id
            """,
            record,
        ).fetchone()
    return row is not None


def history(sensor_id: str, start: datetime, end: datetime, limit: int) -> list[dict[str, Any]]:
    with connection().cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            """
            SELECT event_id, sensor_id, sensor_type, value, unit,
                   normalized_value, normalized_unit, derived_value, derived_unit,
                   delta, status, note, lat, lon, object_key,
                   measured_at, received_at, processed_at
            FROM measurements
            WHERE sensor_id = %s AND measured_at >= %s AND measured_at < %s
            ORDER BY measured_at DESC
            LIMIT %s
            """,
            (sensor_id, start, end, limit),
        ).fetchall()
    return rows
