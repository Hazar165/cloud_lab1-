from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta, timezone

from azure.core.exceptions import ResourceNotFoundError
from azure.storage.blob import BlobSasPermissions, BlobServiceClient, generate_blob_sas

from .config import env, optional

_service: BlobServiceClient | None = None
_lock = threading.Lock()


def enabled() -> bool:
    return bool(optional("BLOB_ACCOUNT_NAME") and optional("BLOB_ACCOUNT_KEY"))


def _account() -> str:
    return env("BLOB_ACCOUNT_NAME")


def _container() -> str:
    return env("BLOB_CONTAINER", "camera-images")


def _ttl() -> timedelta:
    return timedelta(minutes=int(env("SAS_TTL_MINUTES", "10")))


def service() -> BlobServiceClient:
    global _service
    if _service is None:
        with _lock:
            if _service is None:
                _service = BlobServiceClient(
                    account_url=f"https://{_account()}.blob.core.windows.net",
                    credential={"account_name": _account(), "account_key": env("BLOB_ACCOUNT_KEY")},
                )
    return _service


def new_object_key(sensor_id: str, now: datetime) -> str:
    return f"camera/{sensor_id}/{now:%Y/%m/%d}/{now:%H%M%S}-{uuid.uuid4().hex[:12]}.png"


def _sas_url(object_key: str, permission: BlobSasPermissions, expires: datetime) -> str:
    token = generate_blob_sas(
        account_name=_account(),
        container_name=_container(),
        blob_name=object_key,
        account_key=env("BLOB_ACCOUNT_KEY"),
        permission=permission,
        start=datetime.now(timezone.utc) - timedelta(minutes=2),
        expiry=expires,
        protocol="https",
    )
    return f"https://{_account()}.blob.core.windows.net/{_container()}/{object_key}?{token}"


def upload_url(object_key: str) -> tuple[str, datetime]:
    expires = datetime.now(timezone.utc) + _ttl()
    return _sas_url(object_key, BlobSasPermissions(create=True, write=True), expires), expires


def read_url(object_key: str) -> tuple[str, datetime]:
    expires = datetime.now(timezone.utc) + _ttl()
    return _sas_url(object_key, BlobSasPermissions(read=True), expires), expires


def object_size(object_key: str) -> int | None:
    try:
        props = service().get_blob_client(_container(), object_key).get_blob_properties()
    except ResourceNotFoundError:
        return None
    return props.size
