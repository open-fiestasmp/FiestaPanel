"""Publish a panel archive only after a successful streaming read-back."""
import gzip
import os
from pathlib import Path
import tarfile
import tempfile
import threading

_writer = threading.Lock()


def verify_archive(path):
    # Consume the entire gzip stream, including its CRC and length trailer.
    count = 0
    with gzip.open(path, "rb") as stream:
        with tarfile.open(fileobj=stream, mode="r|") as archive:
            for member in archive:
                if member.isfile():
                    count += 1
        while stream.read(1024 * 1024):
            pass
    if not count:
        raise ValueError("Backup contains no regular files")


def write_backup(server_dir, target, prepare=None):
    root = Path(server_dir).resolve()
    target = Path(target).resolve()
    if not _writer.acquire(blocking=False):
        raise BlockingIOError("A panel backup is already running")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if prepare:
            prepare()
        with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".partial", delete=False) as tmp:
            pending = Path(tmp.name)
        try:
            def include(member):
                relative = Path(member.name).parts[1:]
                if "backups" in relative or ".fiesta_server.pid" in relative:
                    return None
                source = root.joinpath(*relative)
                if source == pending or (source == target.parent and source != root):
                    return None
                if member.name.endswith((".tar.gz", ".tar.zst", ".tar.bz2", ".tar.xz")):
                    return None
                return member

            with tarfile.open(pending, "w:gz") as archive:
                archive.add(root, arcname=root.name, filter=include)
            verify_archive(pending)
            os.replace(pending, target)
        finally:
            pending.unlink(missing_ok=True)
    finally:
        _writer.release()
