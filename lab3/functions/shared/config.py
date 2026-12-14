from __future__ import annotations

import hmac
import os


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None or value == "":
        raise RuntimeError(f"не задано змінну середовища {name}")
    return value


def api_key_ok(provided: str | None) -> bool:
    expected = os.environ.get("INGEST_API_KEY", "")
    if not expected or not provided:
        return False
    return hmac.compare_digest(provided.encode(), expected.encode())
