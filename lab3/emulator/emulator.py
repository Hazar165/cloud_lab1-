from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import random
import signal
import struct
import sys
import time
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import aiohttp

log = logging.getLogger("emulator")

MIN_INTERVAL_MS = 20
MAX_INTERVAL_MS = 100
CAMERA_MIN_S = 10
CAMERA_MAX_S = 30
MAX_IMAGE_BYTES = 1_048_576


@dataclass
class Sensor:
    sensor_id: str
    sensor_type: str
    unit: str
    interval_ms: int
    lat: float
    lon: float
    base: float = 0.0
    noise: float = 1.0
    spike_probability: float = 0.0
    minimum: float | None = None
    maximum: float | None = None
    state: float = field(init=False)
    sent: int = 0
    errors: int = 0

    def __post_init__(self) -> None:
        self.state = self.base

    def next_value(self) -> float:
        self.state += (self.base - self.state) * 0.05 + random.gauss(0, self.noise)
        value = self.state
        if self.spike_probability and random.random() < self.spike_probability:
            value = value * random.choice((3.5, 0.2)) if self.sensor_type == "light" else value + random.choice((-1, 1)) * 12
        if self.minimum is not None:
            value = max(self.minimum, value)
        if self.maximum is not None:
            value = min(self.maximum, value)
        return round(value, 2)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def env_key(sensor_id: str) -> str:
    return sensor_id.upper().replace("-", "_") + "_INTERVAL_MS"


def load_config() -> tuple[str, str, int, list[Sensor]]:
    path = Path(os.environ.get("EMULATOR_CONFIG", Path(__file__).with_name("config.json")))
    if not path.exists():
        path = Path(__file__).with_name("config.example.json")
    raw = json.loads(path.read_text(encoding="utf-8"))

    url = os.environ.get("EMULATOR_URL", raw.get("url", "")).rstrip("/")
    api_key = os.environ.get("EMULATOR_API_KEY", raw.get("api_key", ""))
    duration = int(os.environ.get("EMULATOR_DURATION", raw.get("duration_seconds", 300)))
    if not url or not api_key:
        sys.exit("задайте url і api_key у конфігурації або EMULATOR_URL / EMULATOR_API_KEY")

    sensors = []
    for item in raw["sensors"]:
        interval = int(os.environ.get(env_key(item["sensor_id"]), item["interval_ms"]))
        if item["sensor_type"] == "camera":
            if not CAMERA_MIN_S * 1000 <= interval <= CAMERA_MAX_S * 1000:
                sys.exit(f"{item['sensor_id']}: інтервал камери має бути 10–30 с")
        elif not MIN_INTERVAL_MS <= interval <= MAX_INTERVAL_MS:
            sys.exit(f"{item['sensor_id']}: інтервал має бути {MIN_INTERVAL_MS}–{MAX_INTERVAL_MS} мс, задано {interval}")
        sensors.append(
            Sensor(
                sensor_id=item["sensor_id"],
                sensor_type=item["sensor_type"],
                unit=item["unit"],
                interval_ms=interval,
                lat=item["location"]["lat"],
                lon=item["location"]["lon"],
                base=item.get("base", 0.0),
                noise=item.get("noise", 1.0),
                spike_probability=item.get("spike_probability", 0.0),
                minimum=item.get("min"),
                maximum=item.get("max"),
            )
        )
    return url, api_key, duration, sensors


def make_png(width: int = 320, height: int = 240) -> bytes:
    t = time.time()
    rows = []
    for y in range(height):
        row = bytearray([0])
        for x in range(width):
            r = int(127 + 127 * math.sin(x / 23 + t))
            g = int(127 + 127 * math.sin(y / 17 - t))
            b = random.randint(0, 255)
            row += bytes((r, g, b))
        rows.append(bytes(row))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"".join(rows), 6)) + chunk(b"IEND", b"")


class Emulator:
    def __init__(self, url: str, api_key: str, sensors: list[Sensor]):
        self.url = url
        self.headers = {"x-api-key": api_key, "content-type": "application/json"}
        self.sensors = sensors
        self.stop = asyncio.Event()
        self.inflight: set[asyncio.Task] = set()
        self.last_error: str | None = None

    async def post_measurement(self, session: aiohttp.ClientSession, sensor: Sensor, body: dict) -> None:
        try:
            async with session.post(f"{self.url}/measurements", json=body, headers=self.headers) as resp:
                if resp.status == 202:
                    sensor.sent += 1
                else:
                    sensor.errors += 1
                    self.last_error = f"{sensor.sensor_id}: HTTP {resp.status} {(await resp.text())[:200]}"
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            sensor.errors += 1
            self.last_error = f"{sensor.sensor_id}: {type(exc).__name__} {exc}"

    def body(self, sensor: Sensor, value: float, **extra) -> dict:
        return {
            "sensor_id": sensor.sensor_id,
            "sensor_type": sensor.sensor_type,
            "value": value,
            "unit": sensor.unit,
            "location": {"lat": sensor.lat, "lon": sensor.lon},
            "measured_at": utc_now(),
            **extra,
        }

    async def run_scalar(self, session: aiohttp.ClientSession, sensor: Sensor) -> None:
        interval = sensor.interval_ms / 1000
        next_at = time.monotonic()
        while not self.stop.is_set():
            task = asyncio.create_task(self.post_measurement(session, sensor, self.body(sensor, sensor.next_value())))
            self.inflight.add(task)
            task.add_done_callback(self.inflight.discard)
            next_at += interval
            delay = next_at - time.monotonic()
            if delay < 0:
                next_at = time.monotonic()
                delay = 0
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass

    async def camera_shot(self, session: aiohttp.ClientSession, sensor: Sensor) -> None:
        try:
            image = await asyncio.to_thread(make_png)
            if len(image) > MAX_IMAGE_BYTES:
                raise ValueError("знімок більший за 1 МБ")
            async with session.post(f"{self.url}/uploads", json={"sensor_id": sensor.sensor_id}, headers=self.headers) as resp:
                if resp.status != 201:
                    raise RuntimeError(f"/uploads HTTP {resp.status} {(await resp.text())[:200]}")
                ticket = await resp.json()
            async with session.put(ticket["upload_url"], data=image, headers=ticket["headers"]) as resp:
                if resp.status not in (200, 201):
                    raise RuntimeError(f"PUT object HTTP {resp.status} {(await resp.text())[:200]}")
            log.info("camera %s uploaded %s (%d B)", sensor.sensor_id, ticket["object_key"], len(image))
            await self.post_measurement(session, sensor, self.body(sensor, len(image), object_key=ticket["object_key"]))
        except Exception as exc:
            sensor.errors += 1
            self.last_error = f"{sensor.sensor_id}: {exc}"

    async def run_camera(self, session: aiohttp.ClientSession, sensor: Sensor) -> None:
        while not self.stop.is_set():
            await self.camera_shot(session, sensor)
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=sensor.interval_ms / 1000)
            except asyncio.TimeoutError:
                pass

    async def report(self, started: float) -> None:
        while not self.stop.is_set():
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass
            self.log_totals(started)

    def log_totals(self, started: float) -> None:
        elapsed = max(time.monotonic() - started, 0.001)
        sent = sum(s.sent for s in self.sensors)
        errors = sum(s.errors for s in self.sensors)
        per_sensor = ", ".join(f"{s.sensor_id}={s.sent}/{s.errors}" for s in self.sensors)
        log.info("sent=%d errors=%d rate=%.1f msg/s inflight=%d [%s]", sent, errors, sent / elapsed, len(self.inflight), per_sensor)
        if self.last_error:
            log.warning("last error: %s", self.last_error)
            self.last_error = None

    async def run(self, duration: int) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self.stop.set)
        if duration > 0:
            loop.call_later(duration, self.stop.set)

        timeout = aiohttp.ClientTimeout(total=15)
        connector = aiohttp.TCPConnector(limit=100)
        started = time.monotonic()
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as session:
            workers = [
                self.run_camera(session, s) if s.sensor_type == "camera" else self.run_scalar(session, s)
                for s in self.sensors
            ]
            await asyncio.gather(self.report(started), *workers)
            if self.inflight:
                await asyncio.wait(self.inflight, timeout=15)
        log.info("stopped")
        self.log_totals(started)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    url, api_key, duration, sensors = load_config()
    for s in sensors:
        log.info("sensor %s type=%s unit=%s interval=%d ms", s.sensor_id, s.sensor_type, s.unit, s.interval_ms)
    log.info("target=%s duration=%s", url, f"{duration}s" if duration else "until Ctrl+C")
    asyncio.run(Emulator(url, api_key, sensors).run(duration))


if __name__ == "__main__":
    main()
