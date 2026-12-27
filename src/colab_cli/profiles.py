"""Local CLI profiles and network options. One invocation uses one profile."""

import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

import typer
from filelock import FileLock

current = "default"
retries = 2
accounts = typer.Typer(
    help="Manage isolated Google logins and session caches.", no_args_is_help=True
)
network = typer.Typer(
    help="Configure the HTTP(S) and WebSocket proxy.", no_args_is_help=True
)


def base():
    return Path.home() / ".config" / "colab-cli-win"


def validate(name: str) -> str:
    if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,39}", name):
        raise typer.BadParameter(
            "Use 1–40 lower-case letters, numbers, _ or - for the profile."
        )
    return name


def folder(name=None):
    name = validate(name or current)
    return base() if name == "default" else base() / "accounts" / ("user-" + name)


def read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return default


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    ) as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    try:
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def service():
    return "colab-cli-win" + ("" if current == "default" else ":" + current)


def proxy_url(value):
    if not value:
        return None
    u = urlsplit(value)
    if (
        u.scheme not in ("http", "https")
        or not u.hostname
        or u.username is not None
        or u.path not in ("", "/")
        or u.query
        or u.fragment
    ):
        raise typer.BadParameter(
            "Expected http://host:port without credentials, path or query."
        )
    try:
        u.port
    except ValueError as e:
        raise typer.BadParameter(str(e))
    return value


def activate(account, proxy, retry_count):
    global current, retries
    from colab_cli.common import state

    name = validate(account or read(base() / "active.json", "default"))
    if name != current:
        state._store = state._settings_store = state._history = None
        state._client = state._sessions = None
    current = name
    settings = read(folder() / "network.json", {})
    retries = retry_count if retry_count is not None else settings.get("retries", 2)
    url = proxy_url(proxy if proxy is not None else settings.get("proxy"))
    if url:
        for scheme in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            os.environ[scheme] = url
        os.environ["NO_PROXY"] = ",".join(
            filter(None, [os.getenv("NO_PROXY"), "localhost,127.0.0.1,::1"])
        )


@accounts.command("list")
def list_accounts():
    names = {"default", current}
    names.update(p.name[5:] for p in (base() / "accounts").glob("user-*") if p.is_dir())
    for name in sorted(names):
        typer.echo(("* " if name == current else "  ") + name)


@accounts.command()
def use(name: str):
    """Select or create a profile. Run login to authorize the selected account."""
    folder(validate(name)).mkdir(parents=True, exist_ok=True)
    with FileLock(str(base() / "active.lock")):
        write(base() / "active.json", name)
    typer.echo(f"Active profile: {name}")


@network.command("set")
def set_network(url: str, retries: int = typer.Option(2, min=0, max=8)):
    """Set a proxy for this account, for example http://127.0.0.1:7890."""
    write(folder() / "network.json", {"proxy": proxy_url(url), "retries": retries})
    typer.echo(f"Proxy saved for {current}.")


@network.command()
def show():
    """Show saved proxy settings. Environment credentials are never printed."""
    typer.echo(json.dumps(read(folder() / "network.json", {})))


@network.command()
def clear():
    """Remove saved settings. System proxy environment variables still apply."""
    (folder() / "network.json").unlink(missing_ok=True)
    typer.echo(f"Proxy settings cleared for {current}.")
