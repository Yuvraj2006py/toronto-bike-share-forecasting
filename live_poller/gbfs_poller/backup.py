"""Off-VM backup to Azure Blob Storage (managed identity; no secrets on disk).

Configured by environment variables (set in /etc/bike-share-gbfs.env on the VM):
    GBFS_BLOB_ACCOUNT    storage account name (required to enable backups)
    GBFS_BLOB_CONTAINER  container name (default "live")

Data uploads are forced to use block uploads (PutBlock/PutBlockList), so the only
PutBlob calls on the account are heartbeats — that keeps the heartbeat alert clean.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


class BackupError(RuntimeError):
    pass


def configured() -> bool:
    return bool(os.environ.get("GBFS_BLOB_ACCOUNT"))


def _container(single_put_max: int):
    from azure.identity import ManagedIdentityCredential
    from azure.storage.blob import BlobServiceClient

    account = os.environ.get("GBFS_BLOB_ACCOUNT")
    if not account:
        raise BackupError("GBFS_BLOB_ACCOUNT not set; backups disabled")
    svc = BlobServiceClient(
        f"https://{account}.blob.core.windows.net",
        credential=ManagedIdentityCredential(),
        max_single_put_size=single_put_max,
        max_block_size=4 * 1024 * 1024,
    )
    return svc.get_container_client(os.environ.get("GBFS_BLOB_CONTAINER", "live"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def upload_verified(local: Path, blob_name: str) -> dict:
    """Upload a file and confirm the stored blob has the same size and sha256 metadata."""
    digest = sha256_file(local)
    size = local.stat().st_size
    cc = _container(single_put_max=1)  # always block upload (see module docstring)
    with open(local, "rb") as f:
        cc.upload_blob(blob_name, f, overwrite=True, metadata={"sha256": digest})
    props = cc.get_blob_client(blob_name).get_blob_properties()
    if props.size != size or (props.metadata or {}).get("sha256") != digest:
        raise BackupError(f"verification failed for {blob_name}: size {props.size} vs {size}")
    return {"blob": blob_name, "bytes": size, "sha256": digest}


def put_heartbeat(body: bytes, blob_name: str = "heartbeat/latest.json") -> None:
    """Small single-shot PutBlob; the Azure alert watches for these."""
    cc = _container(single_put_max=64 * 1024 * 1024)
    cc.upload_blob(blob_name, body, overwrite=True)
