"""Bounded, restartable transfers and resource sampling over Jupyter."""

import base64
import json
from importlib.resources import files
from pathlib import Path, PurePosixPath
import re
import time

import requests
import typer
import websocket

from colab_cli import profiles, remote_ops, jobs
from colab_cli.contents import remote_path_for_api
from colab_cli.runtime import ColabRuntime

CHUNK = 256 * 1024
MARKER = "__colab_win_result__"


def remote_path(path):
    path = remote_path_for_api(path)
    if ".." in PurePosixPath(path).parts or not path:
        raise ValueError("Use an absolute runtime path or a path relative to /content.")
    if not path.startswith("/") and path.split("/")[0] != "content":
        path = "content/" + path
    return str(PurePosixPath("/" + path.lstrip("/")))


class Remote:
    def __init__(self, session, separate=False):
        self.session = session
        self.separate = separate
        self.runtime = None
        self.source = (
            files("colab_cli").joinpath("remote_ops.py").read_text(encoding="utf-8")
        )

    def __enter__(self):
        return self

    def __exit__(self, *args):
        if self.runtime:
            self.runtime.stop(
                shutdown_kernel=self.separate or not self.session.kernel_id
            )

    def __call__(self, op, path="", **options):
        jobs.check_cancelled()
        params = dict(op=op, path=path, **options)
        body = (
            self.source
            + "\nimport json\nprint("
            + repr(MARKER)
            + "+json.dumps(operate(**params)))"
        )
        code = f"exec({body!r}, {{'params': {params!r}}})"
        for attempt in range(profiles.retries + 1):
            if self.runtime is None:
                self.runtime = ColabRuntime(
                    self.session.url,
                    self.session.token,
                    kernel_id=None if self.separate else self.session.kernel_id,
                )
            try:
                outputs = self.runtime.execute_code(code, timeout=180)
                break
            except (
                requests.ConnectionError,
                requests.Timeout,
                websocket.WebSocketException,
                RuntimeError,
                TimeoutError,
            ) as exc:
                if (
                    isinstance(exc, RuntimeError)
                    and not isinstance(exc, requests.RequestException)
                    and "connection" not in str(exc).lower()
                ):
                    raise
                if attempt == profiles.retries:
                    raise
                self.__exit__()
                self.runtime = None
                time.sleep(min(2**attempt, 8))
        for out in outputs:
            if out.get("output_type") == "error":
                raise ValueError(str(out.get("evalue", "Remote operation failed")))
        text = "".join(o.get("text", "") for o in outputs if o.get("name") != "stderr")
        if MARKER not in text:
            raise ValueError("Missing transfer reply. Check the kernel and try again.")
        return json.loads(text.split(MARKER, 1)[1].splitlines()[0])


def upload(remote, local, target, sha=None):
    sha = sha or remote_ops.digest(local)
    offset, prefix = remote("partial", target)
    size = local.stat().st_size
    if offset and (offset > size or remote_ops.digest(local, offset) != prefix):
        raise ValueError(
            f"Unrelated partial file at {target}.colab-part. Move it before retrying."
        )
    with local.open("rb") as stream:
        stream.seek(offset)
        while offset < size or size == 0:
            block = stream.read(CHUNK)
            if not block and size:
                raise ValueError("Source changed during upload.")
            end = remote(
                "write",
                target,
                offset=offset,
                data=base64.b64encode(block).decode("ascii"),
            )
            if end != offset + len(block):
                raise ValueError("Upload offset mismatch.")
            offset = end
            if not size:
                break
    remote("finish", target, sha=sha)


def download(remote, source, local, sha=None):
    local.parent.mkdir(parents=True, exist_ok=True)
    part = local.with_name(local.name + ".colab-part")
    if part.is_symlink():
        raise ValueError("Invalid partial file")
    size, actual = remote("stat", source)
    if sha and actual != sha:
        raise ValueError("Source changed during download.")
    offset = part.stat().st_size if part.exists() else 0
    if offset and (
        offset > size
        or remote("prefix", source, length=offset) != remote_ops.digest(part)
    ):
        raise ValueError(f"Unrelated partial file at {part}. Move it before retrying.")
    with part.open("ab") as stream:
        while offset < size:
            data = base64.b64decode(
                remote("read", source, offset=offset, length=CHUNK), validate=True
            )
            if not data or len(data) > CHUNK or offset + len(data) > size:
                raise ValueError("Unexpected download length.")
            stream.write(data)
            offset += len(data)
    if remote_ops.digest(part) != actual:
        raise ValueError("SHA-256 mismatch. Destination was not replaced.")
    part.replace(local)


def validate_tree(entries):
    seen = set()
    for name in entries:
        if not name:
            continue
        if name.casefold() in seen:
            raise ValueError(f"Windows filename collision: {name}")
        seen.add(name.casefold())
        for part in name.split("/"):
            if (
                not part
                or part.endswith((" ", "."))
                or re.search(r'[<>:"\\|?*\x00-\x1f]', part)
                or re.match(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)", part, re.I)
            ):
                raise ValueError(f"Invalid Windows filename: {name!r}")


def sync_tree(remote, local, target, pull=False, dry_run=False):
    target = remote_path(target)
    local = Path(local)
    here = remote_ops.manifest(local)
    there = remote("tree", target)
    source, dest = (there, here) if pull else (here, there)
    if not source:
        raise FileNotFoundError(target if pull else local)
    validate_tree(set(source) | set(dest))
    for name, sha in source.items():
        if name in dest and (dest[name] is None) != (sha is None):
            raise ValueError(f"File/directory conflict: {name or target}")
    count = 0
    for name, sha in sorted(source.items()):
        if name in dest and dest[name] == sha:
            continue
        path = local / name
        other = str(PurePosixPath(target) / name)
        typer.echo(f"{'GET' if pull else 'PUT'} {other}", err=True)
        count += 1
        if dry_run:
            continue
        if sha is None:
            if pull:
                path.mkdir(exist_ok=True, parents=True)
            else:
                remote("mkdir", other)
        elif pull:
            download(remote, other, path, sha)
        else:
            upload(remote, path, other, sha)
    return count


def sync(
    local: Path,
    remote_path: str,
    session: str = typer.Option(None, "--session", "-s"),
    pull: bool = typer.Option(False, "--pull"),
    dry_run: bool = typer.Option(False, "--dry-run"),
):
    """Incrementally copy a tree to Colab. Use --pull to reverse, never delete."""
    from colab_cli.common import state

    s = state.get_session(state.resolve_session(session))
    with Remote(s) as remote:
        count = sync_tree(remote, local, remote_path, pull, dry_run)
    typer.echo(f"{count} changes" + (" (dry run)" if dry_run else ""))


def monitor(
    session: str = typer.Option(None, "--session", "-s"),
    interval: float = typer.Option(3, min=1),
    once: bool = False,
    as_json: bool = typer.Option(False, "--json"),
):
    """Sample CPU, RAM, GPU utilization and VRAM. Ctrl+C stops monitoring."""
    from colab_cli.common import state

    name = state.resolve_session(session)
    with Remote(state.get_session(name), separate=True) as remote:
        while True:
            info = remote("metrics")
            if as_json:
                typer.echo(json.dumps(info))
            else:
                line = f"{time.strftime('%H:%M:%S')}  CPU {info['cpu']}%  RAM {info['used'] / 2**30:.1f}/{info['total'] / 2**30:.1f} GiB"
                for model, load, used, total in info["gpu"]:
                    line += f"  {model} {load}%  VRAM {used}/{total} MiB"
                typer.echo(line if info["gpu"] else line + "  GPU n/a")
            if once:
                break
            time.sleep(interval)
