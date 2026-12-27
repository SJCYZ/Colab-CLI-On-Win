"""Install the independent Windows build from a trusted MSI release channel."""

import hashlib
import os
import platform
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.parse import urljoin, urlsplit

import requests
import typer
from packaging.version import Version

from colab_cli import profiles
from filelock import FileLock, Timeout


def automatic_check(current):
    """Only a channel explicitly saved with --auto may install unattended."""
    path = profiles.base() / "updates.json"
    if not path.exists():
        return
    try:
        with FileLock(str(path) + ".lock", timeout=0):
            settings = profiles.read(path, {})
            if (
                not settings.get("auto")
                or time.time() - settings.get("last_check", 0) < 86400
            ):
                return
            settings["last_check"] = time.time()
            profiles.write(path, settings)
            download(settings["source"], True, False, current)
    except Timeout:
        return
    except (OSError, ValueError, KeyError, TypeError) as exc:
        typer.echo(f"[colab] Skipping Windows update: {exc}", err=True)


def default_source():
    env = os.environ.get("COLAB_WIN_UPDATE_URL")
    if env:
        return env
    channel = profiles.read(profiles.base() / "updates.json", {}).get("source")
    if channel:
        return channel
    bundled = Path(sys.argv[0]).resolve().with_name("update-source.txt")
    if Path(sys.executable).parent.name == "_internal" and bundled.is_file():
        return bundled.read_text(encoding="utf-8").strip()
    return None


def get(url):
    if urlsplit(url).scheme != "https":
        raise ValueError("Use an HTTPS release feed or a local JSON manifest.")
    response = requests.get(url, timeout=(10, 90), stream=True)
    response.raise_for_status()
    if urlsplit(response.url).scheme != "https":
        raise ValueError("Insecure redirect")
    return response


def download(source, install, remember, current, auto=None):
    arch = platform.machine().lower()
    web = source.lower().startswith("https://")
    if web:
        with get(source) as response:
            info = response.json()
    else:
        if "://" in source:
            raise ValueError("Only HTTPS or a local JSON manifest is supported.")
        source = str(Path(source).resolve(strict=True))
        info = profiles.read(Path(source), {})
    version = Version(info["version"])
    filename = f"colab-win-{arch}.msi"
    if info.get("arch") != arch or info.get("url") != filename:
        raise ValueError("Update architecture or filename mismatch.")
    expected = bytes.fromhex(info["sha256"])
    if len(expected) != 32:
        raise ValueError("Invalid SHA-256 digest.")
    if remember or auto is not None:
        profiles.write(
            profiles.base() / "updates.json", {"source": source, "auto": bool(auto)}
        )
    typer.echo(f"Colab CLI Win {current} -> {version} ({arch})")
    if not install or version <= Version(current):
        if version <= Version(current):
            typer.echo("Windows build is up to date.")
        return
    cache = profiles.base() / "updates"
    cache.mkdir(parents=True, exist_ok=True)
    dest = cache / f"{version}-{filename}"
    with tempfile.NamedTemporaryFile(dir=cache, delete=False) as tmp:
        partial = Path(tmp.name)
    try:
        with partial.open("wb") as out:
            if web:
                with get(urljoin(source, filename)) as response:
                    for block in response.iter_content(1024 * 1024):
                        out.write(block)
            else:
                import shutil

                with Path(source).with_name(filename).open("rb") as inp:
                    shutil.copyfileobj(inp, out)
        with partial.open("rb") as inp:
            if hashlib.file_digest(inp, "sha256").digest() != expected:
                raise ValueError("SHA-256 mismatch. Installation cancelled.")
        partial.replace(dest)
    finally:
        partial.unlink(missing_ok=True)
    launch(dest)


def launch(dest):
    # The MSI must wait for the running interpreter and distlib launcher to exit.
    import psutil

    launcher = psutil.Process().parent()
    pid = (
        launcher.pid
        if launcher and launcher.name().lower() in ("colab.exe", "colab-win.exe")
        else os.getpid()
    )
    script = r"""
Wait-Process -Id ([int]$env:COLAB_WIN_WAIT) -ErrorAction SilentlyContinue
$p = Start-Process -FilePath "$env:SystemRoot\System32\msiexec.exe" -ArgumentList ('/i "' + $env:COLAB_WIN_MSI + '" /passive /norestart') -Wait -PassThru
Set-Content -LiteralPath ($env:COLAB_WIN_MSI + '.exitcode') -Value $p.ExitCode
"""
    subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-WindowStyle",
            "Hidden",
            "-Command",
            script,
        ],
        env={**os.environ, "COLAB_WIN_WAIT": str(pid), "COLAB_WIN_MSI": str(dest)},
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    typer.echo(
        f"Windows Installer scheduled. Check {dest}.exitcode for completion. The portable copy stays unchanged."
    )
