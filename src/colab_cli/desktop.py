"""Opt-in Windows Terminal, Antigravity and VS Code integrations."""

import base64
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace

import typer
from filelock import FileLock

from colab_cli import profiles


def command():
    if Path(sys.executable).parent.name == "_internal":
        return [str(Path(sys.executable).parent.parent / "colab.exe")]
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-m", "colab_cli"]


def terminal(remove: bool = False):
    """Install or remove a Windows Terminal profile with UTF-8 PowerShell."""
    path = (
        Path(os.environ["LOCALAPPDATA"])
        / "Microsoft/Windows Terminal/Fragments/ColabCLIWin/profile.json"
    )
    if remove:
        path.unlink(missing_ok=True)
        return
    args = command()
    literal = "'" + args[0].replace("'", "''") + "'"
    script = (
        "$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)\n"
        "$env:COLAB_WIN_LANG='zh'\n"
        f"function global:colab {{ & {literal} {' '.join(args[1:])} @args }}\n"
        "colab --help\n"
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    profiles.write(
        path,
        {
            "profiles": [
                {
                    "name": "Colab CLI",
                    "guid": "{fc026db5-54e0-43a5-9ec5-a07128ca9336}",
                    "commandline": "powershell.exe -NoExit -EncodedCommand " + encoded,
                    "startingDirectory": "%USERPROFILE%",
                    "tabTitle": "Colab CLI",
                    "colorScheme": "Campbell",
                }
            ]
        },
    )
    typer.echo(f"Restart Windows Terminal and select Colab CLI. {path}")


def vscode(
    session: str = typer.Option(..., "-s", "--session"),
    identity: Path = typer.Option(None, "-i", "--identity"),
    alias: str = typer.Option(None, "--alias"),
    launch: bool = typer.Option(False, "--open"),
    install_extension: bool = typer.Option(False, "--install-extension"),
    remove: bool = False,
):
    """Configure a managed SSH host and optionally open /content in VS Code."""
    from colab_cli.commands import ssh
    from colab_cli.common import state

    name = alias or f"colab-{profiles.current}-{session}"
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,99}", name):
        raise typer.BadParameter("Choose an ASCII host name with --alias.")
    config = Path.home() / ".ssh" / "config"
    config.parent.mkdir(parents=True, exist_ok=True)
    first = f"# BEGIN colab-cli-win {name}"
    last = f"# END colab-cli-win {name}"
    with FileLock(str(config) + ".colab.lock"):
        original = config.read_bytes() if config.exists() else b""
        text = original.decode("utf-8-sig")
        pattern = rf"(?ms)^{re.escape(first)}\r?\n.*?^{re.escape(last)}\r?$\n?"
        clean = re.sub(pattern, "", text)
        if first in clean or last in clean:
            raise ValueError("Incomplete managed SSH block. Check ~/.ssh/config.")
        if remove:
            if clean == text:
                raise ValueError("No managed host found.")
            updated = clean
        else:
            if re.search(rf"(?im)^\s*Host\s+.*(?<!\S){re.escape(name)}(?:\s|$)", clean):
                raise ValueError("SSH host already exists. Choose a new --alias.")
            if not re.fullmatch(r"[\w. -]+", session):
                raise ValueError("Use a simple session name for SSH.")
            if not state.store.get(session):
                raise ValueError("Create the named session first with colab new.")
            key = str(identity.expanduser().resolve()) if identity else None
            if key and not Path(key).is_file():
                raise FileNotFoundError(key)
            proxy = ssh._proxy_command(SimpleNamespace(name=session), key, "proxy")
            if profiles.current == "default" and " --account " not in proxy:
                proxy = proxy.replace(
                    " ssh --proxy-mode", " --account default ssh --proxy-mode", 1
                )
            if any(c in proxy for c in "\n\r%$"):
                raise ValueError("Unsupported character in SSH configuration path.")
            lines = [
                first,
                f"Host {name}",
                "    HostName colab-runtime",
                "    User root",
                "    StrictHostKeyChecking accept-new",
                f"    HostKeyAlias {name}",
                f"    ProxyCommand {proxy}",
            ]
            if key:
                private = Path(key.removesuffix(".pub")).as_posix()
                lines.append(f'    IdentityFile "{private}"')
            updated = "\n".join([*lines, "Host *", last, ""]) + clean
        if original:
            shutil.copy2(config, config.with_name("config.colab-backup"))
        with config.open("wb") as f:
            f.write(updated.encode("utf-8"))
    typer.echo(f"{name}  {config}")
    if (launch or install_extension) and not remove:
        code = shutil.which("code")
        if not code:
            raise FileNotFoundError(
                "VS Code command 'code' was not found. Install VS Code and Remote - SSH."
            )
        if install_extension:
            subprocess.run(
                [code, "--install-extension", "ms-vscode-remote.remote-ssh"], check=True
            )
        if not launch:
            return
        subprocess.run(
            [code, "--folder-uri", f"vscode-remote://ssh-remote+{name}/content"],
            check=True,
        )


def antigravity(
    destination: Path = typer.Argument(Path("colab-win-plugin")), install: bool = False
):
    """Export the Antigravity plugin and optionally install with agy."""
    from importlib.resources import files

    dst = destination.resolve()
    if dst.exists() and any(dst.iterdir()):
        raise ValueError("Choose an empty plugin directory.")
    for item in (
        ".antigravity-plugin/plugin.json",
        "mcp_config.json",
        "skills/colab-operator/SKILL.md",
    ):
        path = dst / item
        path.parent.mkdir(parents=True, exist_ok=True)
        source = files("colab_cli").joinpath("plugin", *item.split("/"))
        if not source.is_file():
            source = Path(__file__).resolve().parents[2] / item
        path.write_bytes(source.read_bytes())
    typer.echo(str(dst))
    if install:
        agy = shutil.which("agy")
        if not agy or not shutil.which("uvx"):
            raise FileNotFoundError("Install Antigravity CLI (agy) and uv (uvx) first.")
        subprocess.run([agy, "plugin", "install", str(dst)], check=True)
