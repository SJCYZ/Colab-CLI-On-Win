"""Self-contained helpers executed in an isolated namespace in the Colab kernel."""

import base64
import hashlib
import os
from pathlib import Path
import subprocess


def digest(path, size=None):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        while size is None or size > 0:
            block = stream.read(1048576 if size is None else min(size, 1048576))
            if not block:
                break
            h.update(block)
            if size is not None:
                size -= len(block)
    return h.hexdigest()


def manifest(root):
    if root.is_symlink() or getattr(root, "is_junction", lambda: False)():
        raise ValueError("Link not supported: " + str(root))
    if root.is_file():
        return {"": digest(root)}
    if not root.exists():
        return {}
    if not root.is_dir():
        raise ValueError("Expected a file or folder")
    result = {"": None}

    def fail(error):
        raise error

    for parent, dirs, files in os.walk(root, onerror=fail):
        for name in dirs + files:
            path = Path(parent) / name
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise ValueError("Link not supported: " + str(path))
            if path.is_file() and name.endswith(".colab-part"):
                continue
            result[path.relative_to(root).as_posix()] = (
                digest(path) if path.is_file() else None
            )
    return result


def metrics():
    import psutil

    mem = psutil.virtual_memory()
    stats = dict(
        cpu=psutil.cpu_percent(interval=0.2), used=mem.used, total=mem.total, gpu=[]
    )
    try:
        rows = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=5,
        )
        stats["gpu"] = [row.rsplit(", ", 3) for row in rows.splitlines()]
    except (OSError, subprocess.SubprocessError):
        pass
    return stats


def operate(op, path="", offset=0, length=0, data="", sha=""):
    if op == "metrics":
        return metrics()
    file = Path(path)
    if op == "tree":
        return manifest(file)
    if op == "mkdir":
        file.mkdir(parents=True, exist_ok=True)
        return
    if op == "stat":
        return [file.stat().st_size, digest(file)]
    if op == "read":
        with file.open("rb") as stream:
            stream.seek(offset)
            return base64.b64encode(stream.read(length)).decode("ascii")
    if op == "prefix":
        return digest(file, length)
    part = file.with_name(file.name + ".colab-part")
    if part.is_symlink():
        raise ValueError("Invalid partial file")
    if op == "partial":
        return [part.stat().st_size, digest(part)] if part.is_file() else [0, None]
    if op == "write":
        file.parent.mkdir(parents=True, exist_ok=True)
        chunk = base64.b64decode(data, validate=True)
        # A repeated request rewrites its own range, never blindly appends.
        with part.open("r+b" if offset else "wb") as stream:
            if stream.seek(0, 2) < offset:
                raise ValueError("Partial file truncated")
            stream.seek(offset)
            stream.write(chunk)
            stream.truncate()
        return offset + len(chunk)
    if op == "finish":
        if not part.exists() and file.is_file() and digest(file) == sha:
            return
        if digest(part) != sha:
            raise ValueError("SHA-256 mismatch. Re-run to resume.")
        part.replace(file)
        return
    raise ValueError("Unknown operation")
