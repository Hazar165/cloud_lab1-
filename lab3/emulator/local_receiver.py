from __future__ import annotations

import argparse
import json
import threading
import time
import uuid
from collections import Counter
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TYPES = {"temperature", "humidity", "light", "camera"}
REQUIRED = ("sensor_id", "sensor_type", "value", "unit", "location", "measured_at")

stats: Counter = Counter()
lock = threading.Lock()


def validate(body: object) -> str | None:
    if not isinstance(body, dict):
        return "body must be a JSON object"
    missing = [f for f in REQUIRED if f not in body]
    if missing:
        return f"missing fields: {', '.join(missing)}"
    if body["sensor_type"] not in TYPES:
        return "unknown sensor_type"
    if isinstance(body["value"], bool) or not isinstance(body["value"], (int, float)):
        return "value must be a number"
    loc = body["location"]
    if not isinstance(loc, dict) or not all(isinstance(loc.get(k), (int, float)) for k in ("lat", "lon")):
        return "location must have numeric lat and lon"
    ts = body["measured_at"]
    if not isinstance(ts, str) or not ts.endswith("Z"):
        return "measured_at must be ISO 8601 UTC"
    try:
        datetime.fromisoformat(ts[:-1] + "+00:00")
    except ValueError:
        return "measured_at must be ISO 8601 UTC"
    return None


class Handler(BaseHTTPRequestHandler):
    api_key = "local-dev-key"
    port = 7071

    def log_message(self, *args):
        pass

    def reply(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def read_body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("content-length", 0)))

    def do_POST(self):
        raw = self.read_body()
        if self.headers.get("x-api-key") != self.api_key:
            with lock:
                stats["401"] += 1
            return self.reply(401, {"error": "invalid x-api-key"})
        try:
            body = json.loads(raw)
        except ValueError:
            return self.reply(400, {"error": "invalid JSON"})

        if self.path == "/uploads":
            key = f"camera/{body.get('sensor_id')}/{uuid.uuid4().hex}.png"
            return self.reply(201, {
                "object_key": key,
                "upload_url": f"http://localhost:{self.port}/blob/{key}?sig=local",
                "method": "PUT",
                "headers": {"x-ms-blob-type": "BlockBlob", "content-type": "image/png"},
            })

        if self.path != "/measurements":
            return self.reply(404, {"error": "not found"})
        error = validate(body)
        with lock:
            stats["400" if error else body["sensor_id"]] += 1
        if error:
            return self.reply(400, {"error": error})
        return self.reply(202, {"message_id": str(uuid.uuid4()), "status": "queued"})

    def do_PUT(self):
        size = len(self.read_body())
        with lock:
            stats["blob_bytes"] += size
            stats["blobs"] += 1
        self.send_response(201)
        self.end_headers()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=7071)
    parser.add_argument("--api-key", default="local-dev-key")
    args = parser.parse_args()
    Handler.api_key, Handler.port = args.api_key, args.port

    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)

    def printer():
        while True:
            time.sleep(5)
            with lock:
                print(time.strftime("%H:%M:%S"), dict(stats), flush=True)

    threading.Thread(target=printer, daemon=True).start()
    print(f"local receiver on http://localhost:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
