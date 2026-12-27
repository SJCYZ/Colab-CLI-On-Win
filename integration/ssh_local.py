# /// script
# requires-python = ">=3.12"
# dependencies = ["asyncssh==2.25.0", "tornado>=6.4,<7"]
# ///
"""Run with uv run integration/ssh_local.py dist/colab/colab.exe.

Use an isolated SSH server which only echoes a test payload. No shell, Google
credentials or Colab allocation are needed. All sockets bind to loopback.
"""

import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import asyncssh
from tornado import netutil, web, websocket
from tornado.httpserver import HTTPServer


class LocalSSH(asyncssh.SSHServer):
    def __init__(self, public):
        self.public = public

    def public_key_auth_supported(self):
        return True

    def validate_public_key(self, username, key):
        return username == "root" and key == self.public


class Bridge(websocket.WebSocketHandler):
    async def open(self):
        settings = self.application.settings
        if (
            self.request.headers.get("X-Colab-Ssh-Pubkey") != settings["public"]
            or self.get_argument("colab-runtime-proxy-token") != "fixture"
        ):
            self.close()
            return
        reader, self.writer = await asyncio.open_connection(
            "127.0.0.1", settings["ssh_port"]
        )
        self.response = asyncio.create_task(self.stream(reader))

    async def stream(self, reader):
        try:
            while block := await reader.read(65536):
                await self.write_message(block, binary=True)
        finally:
            self.close()

    async def on_message(self, message):
        self.writer.write(message)
        await self.writer.drain()

    def on_close(self):
        if hasattr(self, "writer"):
            self.writer.close()
            self.response.cancel()


async def echo(process):
    if process.command != "colab-echo":
        process.exit(1)
        return
    process.stdout.write(await process.stdin.read())
    process.exit(0)


def exercise(home, exe, port, identity, host):
    env = dict(
        os.environ,
        USERPROFILE=str(home),
        HOME=str(home),
        NO_PROXY="127.0.0.1",
        COLAB_WIN_ACCOUNT="default",
    )
    config = home / "sessions.json"
    config.write_text(
        json.dumps(
            {
                "test": dict(
                    name="test",
                    endpoint="local",
                    token="fixture",
                    token_expires_at="2099-01-01T00:00:00Z",
                    url=f"http://127.0.0.1:{port}",
                )
            }
        )
    )
    args = [
        exe,
        "--config",
        config,
        "vscode",
        "-s",
        "test",
        "--alias",
        "colab-test",
        "-i",
        identity,
    ]
    hosts = home / "known_hosts"
    hosts.write_bytes(b"colab-test " + host.export_public_key())
    subprocess.run(args, env=env, check=True, timeout=30)
    try:
        payload = bytes(range(256)) * 1024
        proc = subprocess.run(
            [
                shutil.which("ssh"),
                "-T",
                "-F",
                home / ".ssh/config",
                "-o",
                "IdentitiesOnly=yes",
                "-o",
                "BatchMode=yes",
                "-o",
                "StrictHostKeyChecking=yes",
                "-o",
                f'UserKnownHostsFile="{hosts.as_posix()}"',
                "-o",
                "ConnectTimeout=12",
                "colab-test",
                "colab-echo",
            ],
            env=env,
            cwd=home,
            input=payload,
            capture_output=True,
            timeout=30,
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout == payload, (
            f"Expected {len(payload)}, got {len(proc.stdout)}"
        )
        print(
            "Passed: authenticated SSH through the VS Code proxy, 256 KiB binary round trip"
        )
    finally:
        subprocess.run([*args, "--remove"], env=env, check=True, timeout=30)
        assert not (home / ".ssh/config").read_bytes()


async def run(home, exe):
    identity = home / "temporary key"
    # Let the native key generator set the owner-only ACL expected by OpenSSH.
    subprocess.run(
        [
            shutil.which("ssh-keygen"),
            "-q",
            "-t",
            "ed25519",
            "-N",
            "",
            "-f",
            identity,
            "-C",
            "test",
        ],
        check=True,
        timeout=15,
    )
    public = identity.with_suffix(".pub").read_bytes()
    client = asyncssh.import_public_key(public)
    host = asyncssh.generate_private_key("ssh-ed25519")
    async with asyncssh.listen(
        "127.0.0.1",
        0,
        server_factory=lambda: LocalSSH(client),
        server_host_keys=[host],
        process_factory=echo,
        encoding=None,
    ) as ssh:
        app = web.Application(
            [(r"/colab/ssh", Bridge)],
            ssh_port=ssh.get_port(),
            public=public.decode().strip(),
        )
        server = HTTPServer(app)
        sockets = netutil.bind_sockets(0, address="127.0.0.1")
        server.add_sockets(sockets)
        try:
            await asyncio.to_thread(
                exercise, home, exe, sockets[0].getsockname()[1], identity, host
            )
        finally:
            server.stop()
            await server.close_all_connections()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="Colab SSH 测试 ") as folder:
        asyncio.run(run(Path(folder), Path(sys.argv[1]).resolve()))
