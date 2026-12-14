from __future__ import annotations

import base64
import json
from typing import Any

from .config import api_key_ok


class BadRequest(ValueError):
    pass


def response(status: int, body: Any) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json; charset=utf-8"},
        "body": json.dumps(body, ensure_ascii=False, default=str),
    }


def error(status: int, message: str) -> dict[str, Any]:
    return response(status, {"error": message})


def header(event: dict[str, Any], name: str) -> str | None:
    headers = event.get("headers") or {}
    return headers.get(name.lower())


def unauthorized(event: dict[str, Any]) -> dict[str, Any] | None:
    if not api_key_ok(header(event, "x-api-key")):
        return error(401, "відсутній або невірний заголовок x-api-key")
    return None


def json_body(event: dict[str, Any]) -> Any:
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise BadRequest("тіло запиту не є коректним JSON") from exc


def query(event: dict[str, Any]) -> dict[str, str]:
    return event.get("queryStringParameters") or {}


def path_param(event: dict[str, Any], name: str) -> str:
    return (event.get("pathParameters") or {}).get(name, "")
