"""Exercise the installed CLI against local Jupyter HTTP and WebSocket fixtures."""

import asyncio
import ast
import hashlib
import shutil
import re
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import uuid

import nbformat
from tornado import netutil, web, websocket
from tornado.httpserver import HTTPServer
from colab_cli import remote_ops


class Kernel(web.RequestHandler):
    def get(self):
        assert self.request.headers["X-Colab-Runtime-Proxy-Token"] == "fixture"
        self.write({"id": "kernel", "name": "python3", "execution_state": "idle"})

    post = get

    def delete(self):
        self.set_status(204)


class SSHBanner(websocket.WebSocketHandler):
    """Check an actual OpenSSH client and proxy without accepting a login."""

    def open(self):
        assert self.get_argument("colab-runtime-proxy-token") == "fixture"
        assert self.request.headers["X-Colab-Ssh-Pubkey"] == "ssh-ed25519 fixture"
        self.write_message(b"SSH-2.0-colab_fixture\r\n", binary=True)

    def on_message(self, message):
        if message.startswith(b"SSH-2.0-OpenSSH"):
            self.application.settings["sent"].append("ssh-banner")
        self.close()


class Channels(websocket.WebSocketHandler):
    def on_message(self, message):
        request = json.loads(message)
        parent = request["header"]

        def send(channel, kind, **content):
            msg_id = uuid.uuid4().hex
            self.write_message(
                {
                    "header": {**parent, "msg_type": kind, "msg_id": msg_id},
                    "msg_id": msg_id,
                    "parent_header": parent,
                    "channel": channel,
                    "msg_type": kind,
                    "content": content,
                    "metadata": {},
                }
            )

        assert parent["msg_type"] == "execute_request"
        source = request["content"]["code"]
        self.application.settings["sent"].append(source)
        # Echo the actual source. Never execute network-provided code.
        if source.startswith("exec(") and "__colab_win_result__" in source:
            # Parse only literal parameters, dispatch only to local test helpers.
            expr = ast.parse(source, mode="eval").body
            params = ast.literal_eval(expr.args[1])["params"]
            path = params.pop("path")
            if params["op"] == "metrics":
                value = {
                    "cpu": 30,
                    "total": 4096,
                    "used": 1024,
                    "gpu": [["T4", "42", "1", "2"]],
                }
            else:
                assert re.fullmatch("/content/fixture(/[a-z0-9]+)?", path)
                local = self.application.settings["workspace"] / path.removeprefix(
                    "/content/"
                )
                value = remote_ops.operate(path=str(local), **params)
            send(
                "iopub",
                "stream",
                name="stdout",
                text="__colab_win_result__" + json.dumps(value) + "\n",
            )
        elif "os.chdir('/content')" not in source:
            send("iopub", "stream", name="stdout", text=source + "\n")
        send("shell", "execute_reply", status="ok", execution_count=1)
        send("iopub", "status", execution_state="idle")


class Contents(web.RequestHandler):
    def put(self, name):
        data = json.loads(self.request.body)
        assert data["name"] == Path(name).name
        assert data["path"] == name
        self.application.settings["files"][name] = data
        self.write({"name": name})

    def get(self, name):
        self.write(self.application.settings["files"][name])


def exercise(exe, home, port, sent):
    profile = home / ".config" / "colab-cli-win"
    profile.mkdir(parents=True)
    session = {
        "name": "CON",
        "endpoint": "test",
        "token": "fixture",
        "url": f"http://127.0.0.1:{port}",
        "token_expires_at": "2099-01-01T00:00:00Z",
    }
    config = home / "会话 文件.json"
    config.write_text(json.dumps({"CON": session}), encoding="utf-8-sig")
    env = dict(
        os.environ,
        USERPROFILE=str(home),
        LOCALAPPDATA=str(home / "local"),
        HOME=str(home),
        NO_PROXY="127.0.0.1",
        PYTHON_KEYRING_BACKEND="keyring.backends.null.Keyring",
    )
    for name in (
        "PYTHONPATH",
        "PYTHONIOENCODING",
        "PYTHONUTF8",
        "COLAB_WIN_ACCOUNT",
        "COLAB_WIN_LANG",
        "COLAB_WIN_UPDATE_URL",
    ):
        env.pop(name, None)

    def cli(command, *args, stdin=b""):
        return call(command, "-s", "CON", *args, stdin=stdin)

    def call(*args, stdin=b""):
        result = subprocess.run(
            [exe, "--config", config.name, *args],
            cwd=home,
            env=env,
            input=stdin,
            capture_output=True,
            timeout=30,
        )
        assert result.returncode == 0, result.stderr.decode(
            "utf-8", errors="replace"
        ) + repr(result.stdout)
        return result.stdout.decode("utf-8")

    source = "print('你好，Colab 🐍')"
    script = home / "脚本 1.py"
    script.write_text(source, encoding="utf-8-sig")
    assert source in cli("exec", "-f", script)
    assert sent[-1] == source
    assert source in cli("exec", stdin=source.encode("utf-8"))
    assert source in cli("repl", stdin=source.encode("utf-8-sig"))
    notebook = nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell(source)])
    (home / "实验.IPYNB").write_text(nbformat.writes(notebook), encoding="utf-16")
    cli("exec", "-f", "实验.IPYNB")
    output = nbformat.read(home / "实验_output.ipynb", as_version=4)
    assert source in output.cells[0].outputs[0].text
    assert (
        json.loads(config.read_text(encoding="utf-8"))["CON"]["kernel_id"] == "kernel"
    )
    assert source in cli("log")
    blob = bytes(range(256))
    (home / "本地.bin").write_bytes(blob)
    cli("upload", "本地.bin", "content\\文件 1.bin")
    cli("download", "content/文件 1.bin", "下载.bin")
    assert (home / "下载.bin").read_bytes() == blob
    assert "增量" in call("--lang", "zh", "sync", "--help")
    assert json.loads(cli("monitor", "--once", "--json"))["gpu"][0][0] == "T4"
    tree = home / "上传目录"
    tree.mkdir()
    (tree / "blob").write_bytes(blob * 2500)
    assert "2 changes" in cli("sync", tree, "/content/fixture")
    assert "0 changes" in cli("sync", tree, "/content/fixture")
    cli("download", "/content/fixture/blob", "chunked", "--resume")
    assert (home / "chunked").read_bytes() == blob * 2500
    cli("upload", "chunked", "/content/fixture/blob2", "--resume")
    cli("sync", home / "pull", "/content/fixture", "--pull")
    assert (home / "pull" / "blob2").read_bytes() == blob * 2500
    job = call(
        "jobs", "start", "--no-notify", "exec", "-s", "CON", "-f", script
    ).strip()
    assert source in call("jobs", "logs", job, "--follow")
    assert "completed" in call("jobs", "list")
    call("terminal")
    (fragment,) = home.glob("local/**/profile.json")
    terminal = json.loads(fragment.read_text(encoding="utf-8"))["profiles"][0]
    if powershell := shutil.which("powershell.exe"):
        encoded = terminal["commandline"].split(" -EncodedCommand ")[1]
        result = subprocess.run(
            [powershell, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            env=env,
            cwd=home,
            capture_output=True,
            timeout=30,
        )
        assert result.returncode == 0 and b"sync" in result.stdout, result.stderr
    call("terminal", "--remove")
    assert not fragment.exists()
    call("antigravity", "plugin")
    assert (home / "plugin" / ".antigravity-plugin" / "plugin.json").is_file()
    cli("vscode", "--alias", "testhost")
    if ssh := shutil.which("ssh"):
        (home / ".ssh/id_ed25519.pub").write_text("ssh-ed25519 fixture\n")
        resolved = subprocess.check_output(
            [ssh, "-G", "-F", str(home / ".ssh" / "config"), "testhost"], env=env
        )
        assert b"--proxy-mode" in resolved
        result = subprocess.run(
            [
                ssh,
                "-F",
                home / ".ssh/config",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=10",
                "-T",
                "testhost",
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            env=env,
            timeout=20,
        )
        # The fixture intentionally ends before key exchange or authentication.
        assert sent[-1] == "ssh-banner", result.stderr
    cli("vscode", "--alias", "testhost", "--remove")
    call("account", "use", "team")
    assert "* team" in call("account", "list")
    call("proxy", "set", "http://localhost:7890")
    assert "7890" in call("proxy", "show")
    assert "7890" not in call("--account", "default", "proxy", "show")
    import platform

    arch = platform.machine().lower()
    feed = dict(
        url=f"colab-win-{arch}.msi",
        arch=arch,
        version="0.1",
        sha256=hashlib.sha256(b"test").hexdigest(),
    )
    (home / "channel.json").write_text(json.dumps(feed))
    assert "up to date" in call("update", "--source", "channel.json", "--install")
    print(
        "Passed: pipes, scripts, notebooks, history, binary and chunked transfers, sync, jobs, monitoring, profiles, SSH config, Terminal, Antigravity, updates"
    )


async def run(exe):
    sent = []
    app = web.Application(
        [
            (r"/api/kernels(?:/kernel)?", Kernel),
            (r"/api/kernels/kernel/channels", Channels),
            (r"/api/contents/(.+)", Contents),
            (r"/colab/ssh", SSHBanner),
        ],
        sent=sent,
        files={},
    )
    server = HTTPServer(app)
    sockets = netutil.bind_sockets(0, address="127.0.0.1")
    server.add_sockets(sockets)
    try:
        with TemporaryDirectory(prefix="Colab 测试 ") as folder:
            app.settings["workspace"] = Path(folder) / "runtime"
            await asyncio.to_thread(
                exercise, exe, Path(folder), sockets[0].getsockname()[1], sent
            )
    finally:
        server.stop()
        await server.close_all_connections()


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1]).resolve()))
