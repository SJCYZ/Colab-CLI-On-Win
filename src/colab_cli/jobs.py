"""Detached CLI jobs. The worker owns state transitions and VM cleanup."""

import os
import re
import subprocess
import sys
import time
import uuid

import psutil
import typer

from colab_cli import profiles

app = typer.Typer(
    help="Start, inspect or cancel local background workers.", no_args_is_help=True
)
active = None


def directory(job):
    if not re.fullmatch("[0-9a-f]{12}", job):
        raise typer.BadParameter("Expected a job ID from jobs list.")
    folder = profiles.folder() / "jobs" / job
    if not folder.is_dir():
        raise typer.BadParameter("Job not found.")
    return folder


def check_cancelled():
    if active and (active / "cancel").exists():
        raise KeyboardInterrupt


def notify(job, status):
    if sys.platform != "win32":
        return
    script = r"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$icon=New-Object System.Windows.Forms.NotifyIcon
$icon.Icon=[System.Drawing.SystemIcons]::Information
$icon.Visible=$true
$icon.ShowBalloonTip(5000, 'Colab CLI', $env:COLAB_JOB_NOTICE, [System.Windows.Forms.ToolTipIcon]::Info)
Start-Sleep -Seconds 6
$icon.Dispose()
"""
    try:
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
            env={**os.environ, "COLAB_JOB_NOTICE": f"{job}  {status}"},
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        print("Desktop notification unavailable.", file=sys.stderr)


def worker(job, invoke):
    global active
    profiles.current = profiles.validate(os.environ["COLAB_WIN_ACCOUNT"])
    active = directory(job)
    meta = active / "status.json"
    info = profiles.read(meta, {})
    process = psutil.Process()
    info.update(status="running", pid=process.pid, created=process.create_time())
    profiles.write(meta, info)
    code = 1
    try:
        check_cancelled()
        invoke()
        code = 0
    except SystemExit as exc:
        code = exc.code or 0
        raise
    except KeyboardInterrupt:
        code = 130
        raise
    finally:
        status = (
            "completed"
            if code == 0
            else "cancelled"
            if (active / "cancel").exists()
            else "failed"
        )
        info.update(status=status, exit_code=code, finished=time.time())
        profiles.write(meta, info)
        active = None
        if info.get("notify"):
            notify(job, status)


@app.command(
    "start",
    context_settings={
        "allow_extra_args": True,
        "ignore_unknown_options": True,
        "allow_interspersed_args": False,
    },
)
def start(
    ctx: typer.Context,
    command: str,
    notify_user: bool = typer.Option(True, "--notify/--no-notify"),
):
    """Start run, exec -f, upload, download or sync. Sign in first."""
    from colab_cli.common import state

    if command not in ("run", "exec", "upload", "download", "sync"):
        raise typer.BadParameter("Expected run, exec, upload, download or sync.")
    if command == "exec" and not any(x in ctx.args for x in ("-f", "--file")):
        raise typer.BadParameter("Background exec requires -f FILE.")
    job = uuid.uuid4().hex[:12]
    folder = profiles.folder() / "jobs" / job
    folder.mkdir(parents=True)
    meta = folder / "status.json"
    info = dict(
        command=command, status="queued", started=time.time(), notify=notify_user
    )
    profiles.write(meta, info)
    argv = [
        sys.executable,
        "-B",
        "-u",
        "-m",
        "colab_cli",
        "--auth",
        state.auth_provider.value,
        "-c",
        state.client_oauth_config,
        "--retries",
        str(profiles.retries),
    ]
    if state.config_path:
        argv += ["--config", state.config_path]
    if state.use_public_api is not None:
        argv += ["--public-api" if state.use_public_api else "--no-public-api"]
    env = dict(
        os.environ,
        COLAB_WIN_JOB_ID=job,
        COLAB_WIN_ACCOUNT=profiles.current,
        PYTHONIOENCODING="utf-8",
    )
    try:
        with (folder / "output.log").open("wb") as f:
            subprocess.Popen(
                [*argv, command, *ctx.args],
                stdin=subprocess.DEVNULL,
                stdout=f,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
    except OSError:
        profiles.write(meta, {**info, "status": "failed"})
        raise
    typer.echo(job)


def status(folder):
    info = profiles.read(folder / "status.json", {})
    if info.get("status") == "running":
        try:
            if psutil.Process(info["pid"]).create_time() != info["created"]:
                info["status"] = "interrupted"
        except psutil.NoSuchProcess:
            info["status"] = "interrupted"
    if info.get("status") == "queued" and time.time() - info["started"] > 60:
        info["status"] = "interrupted"
    return info


@app.command("list")
def list_jobs():
    """List jobs for this account."""
    for path in sorted(
        (profiles.folder() / "jobs").glob("*/status.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    ):
        info = status(path.parent)
        typer.echo(
            f"{path.parent.name}  {info['status']:12}  {info['command']}  {info.get('exit_code', '')}"
        )


@app.command()
def logs(job: str, follow: bool = typer.Option(False, "-f", "--follow")):
    """Print captured output and optionally follow until completion."""
    folder = directory(job)
    with (folder / "output.log").open(encoding="utf-8", errors="replace") as f:
        while True:
            typer.echo(f.read(), nl=False)
            if not follow or status(folder)["status"] not in ("queued", "running"):
                typer.echo(f.read(), nl=False)
                return
            time.sleep(0.5)


@app.command()
def cancel(job: str):
    """Request cooperative cancellation at the next operation or wait."""
    folder = directory(job)
    if status(folder)["status"] in ("queued", "running"):
        (folder / "cancel").touch()
        typer.echo("Cancellation requested. Check jobs list and sessions for cleanup.")
    else:
        typer.echo("Job already finished.")
