from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from .config import env
from .timeutil import now

_s3 = None


def client():
    global _s3
    if _s3 is None:
        _s3 = boto3.client("s3", config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))
    return _s3


def bucket() -> str:
    return env("IMAGES_BUCKET")


def ttl_seconds() -> int:
    return int(env("PRESIGN_TTL_SECONDS", "600"))


def new_object_key(sensor_id: str, moment: datetime) -> str:
    return f"camera/{sensor_id}/{moment:%Y/%m/%d}/{moment:%H%M%S}-{uuid.uuid4().hex[:12]}.png"


def upload_url(object_key: str) -> tuple[str, datetime]:
    ttl = ttl_seconds()
    url = client().generate_presigned_url(
        "put_object",
        Params={"Bucket": bucket(), "Key": object_key, "ContentType": "image/png"},
        ExpiresIn=ttl,
        HttpMethod="PUT",
    )
    return url, now() + timedelta(seconds=ttl)


def read_url(object_key: str) -> tuple[str, datetime]:
    ttl = ttl_seconds()
    url = client().generate_presigned_url(
        "get_object",
        Params={"Bucket": bucket(), "Key": object_key},
        ExpiresIn=ttl,
    )
    return url, now() + timedelta(seconds=ttl)


def object_size(object_key: str) -> int | None:
    try:
        head = client().head_object(Bucket=bucket(), Key=object_key)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
            return None
        raise
    return int(head["ContentLength"])
