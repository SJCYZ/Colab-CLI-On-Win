import base64
import hashlib
import json
from pathlib import Path
import platform
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from typer.testing import CliRunner
from colab_cli import profiles, remote_ops, transfer, win_update, jobs
from colab_cli.runtime import ColabRuntime
from colab_cli.cli import app

runner = CliRunner()


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(profiles, "current", "default")
    monkeypatch.setattr(profiles, "retries", 2)
    monkeypatch.delenv("COLAB_WIN_ACCOUNT", raising=False)
    return tmp_path


def test_isolation(isolated):
    profiles.activate(None, None, None)
    original = profiles.folder(), profiles.service()
    profiles.use("lab")
    profiles.activate(None, None, None)
    assert profiles.folder() != original[0] and profiles.service() != original[1]
    profiles.activate("default", None, None)
    assert (profiles.folder(), profiles.service()) == original
    assert "lab" in runner.invoke(app, ["account", "list"]).output


def test_proxy(isolated, monkeypatch):
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "NO_PROXY"):
        monkeypatch.setenv(key, "")
    profiles.set_network("http://127.0.0.1:7890", 3)
    profiles.activate(None, None, None)
    assert profiles.retries == 3
    assert profiles.os.environ["HTTPS_PROXY"] == "http://127.0.0.1:7890"
    assert (
        runner.invoke(app, ["proxy", "set", "http://secret@example.org"]).exit_code == 2
    )


def test_incremental_copy_and_no_delete(tmp_path):
    local = tmp_path / "source"
    root = tmp_path / "remote"
    (local / "空").mkdir(parents=True)
    (local / "file").write_bytes(bytes(range(256)) * 2500)
    (local / "empty").touch()

    def remote(op, path, **args):
        return remote_ops.operate(
            op, str(root / Path(path).relative_to("/content")), **args
        )

    assert transfer.sync_tree(remote, local, "/content", dry_run=True) == 4
    assert not root.exists()
    assert transfer.sync_tree(remote, local, "/content") == 4
    assert transfer.sync_tree(remote, local, "/content") == 0
    (root / "keep").write_bytes(b"keep")
    (local / "file").write_bytes(b"new")
    assert transfer.sync_tree(remote, local, "/content") == 1
    assert (root / "keep").read_bytes() == b"keep"
    assert transfer.sync_tree(remote, local, "/content", pull=True) == 1
    assert remote_ops.manifest(local) == remote_ops.manifest(root)


def test_chunk_resume_both_directions(tmp_path):
    data = b"abc" * 300000
    local = tmp_path / "in"
    target = tmp_path / "out"
    local.write_bytes(data)
    offsets = []

    def unreliable(op, path, **args):
        if op in ("write", "read"):
            offsets.append(args["offset"])
            if len(offsets) == 2:
                raise TimeoutError()
        return remote_ops.operate(op, path, **args)

    with pytest.raises(TimeoutError):
        transfer.upload(unreliable, local, str(target))
    assert not target.exists()
    transfer.upload(unreliable, local, str(target))
    assert offsets[:3] == [0, transfer.CHUNK, transfer.CHUNK]
    assert target.read_bytes() == data
    local.write_bytes(b"old")
    offsets.clear()
    with pytest.raises(TimeoutError):
        transfer.download(unreliable, str(target), local)
    assert local.read_bytes() == b"old"
    transfer.download(unreliable, str(target), local)
    assert offsets[:3] == [0, transfer.CHUNK, transfer.CHUNK]
    assert local.read_bytes() == data


@pytest.mark.parametrize(
    "invalid",
    [["../x"], ["x", "X"], ["CON"], ["folder/D:evil"], ["bad\\name"], ["/root"]],
)
def test_invalid_tree(invalid):
    with pytest.raises(ValueError):
        transfer.validate_tree(invalid)


def test_remote_metrics(mocker):
    mocker.patch("subprocess.check_output", return_value="T4, 72, 100, 15000\n")
    stats = remote_ops.metrics()
    assert stats["gpu"] == [["T4", "72", "100", "15000"]]
    assert stats["total"] > 0


def test_reconnect_never_replays_code(mocker):
    runtime = ColabRuntime("http://test", "fake", kernel_id="k")
    old = MagicMock()
    runtime._kernel_client = old
    channel = old._manager.client
    channel.connection_ready.is_set.return_value = False
    channel.session.session = "original"
    channel.execute.return_value = "msg1"
    replacement = mocker.patch("jupyter_kernel_client.KernelClient").return_value
    fresh = replacement._manager.client

    def message(kind, **content):
        return {
            "header": {"msg_type": kind},
            "parent_header": {"msg_id": "msg1"},
            "content": content,
        }

    fresh.get_iopub_msg.return_value = message("status", execution_state="idle")
    fresh.get_shell_msg.return_value = message("execute_reply", status="ok")
    assert runtime.execute_code("work()", timeout=3) == []
    channel.execute.assert_called_once()
    fresh.execute.assert_not_called()
    assert fresh.session.session == "original"


def test_remote_retry(mocker):
    mocker.patch("colab_cli.transfer.time.sleep")
    cls = mocker.patch("colab_cli.transfer.ColabRuntime")
    cls.return_value.execute_code.side_effect = [
        RuntimeError("Connection was lost."),
        [{"text": transfer.MARKER + "12\n"}],
    ]
    with transfer.Remote(SimpleNamespace(kernel_id="k", url="u", token="t")) as remote:
        assert remote("stat", "/data") == 12
    assert cls.call_count == 2


def test_config_and_profiles(isolated, mocker):
    config = isolated / ".ssh" / "config"
    config.parent.mkdir()
    config.write_bytes(b"Host other\r\n  User other\r\n")
    args = ["vscode", "-s", "train", "--alias", "demo"]
    for _ in range(2):
        result = runner.invoke(app, args)
        assert result.exit_code == 0, result.exception
    assert config.read_text().count("Host demo") == 1
    assert "--account default ssh --proxy-mode" in config.read_text()
    assert runner.invoke(app, [*args, "--remove"]).exit_code == 0
    assert config.read_bytes() == b"Host other\r\n  User other\r\n"
    assert runner.invoke(app, ["terminal"]).exit_code == 0
    profile = next(isolated.rglob("profile.json"))
    command = json.loads(profile.read_text())["profiles"][0]["commandline"]
    assert "COLAB_WIN_LANG" in base64.b64decode(command.split()[-1]).decode("utf-16-le")
    assert runner.invoke(app, ["terminal", "--remove"]).exit_code == 0
    assert not profile.exists()


def test_plugin_export(isolated):
    result = runner.invoke(app, ["antigravity", str(isolated / "plugin")])
    assert result.exit_code == 0, result.exception
    assert (isolated / "plugin/skills/colab-operator/SKILL.md").is_file()
    assert (
        json.loads((isolated / "plugin/mcp_config.json").read_text())["mcpServers"][
            "colab-mcp"
        ]["command"]
        == "uvx"
    )


def test_update_checks_hash_arch_and_version(isolated, mocker):
    msi = isolated / f"colab-win-{platform.machine().lower()}.msi"
    msi.write_bytes(b"fixture")
    channel = msi.with_suffix(".json")
    data = dict(
        url=msi.name,
        version="1.0.1",
        arch=platform.machine().lower(),
        sha256=hashlib.sha256(msi.read_bytes()).hexdigest(),
    )
    profiles.write(channel, data)
    installer = mocker.patch.object(win_update, "launch")
    win_update.download(str(channel), True, True, "1.0.2")
    installer.assert_not_called()
    win_update.download(str(channel), True, True, "1.0.0", True)
    assert installer.call_args.args[0].read_bytes() == b"fixture"
    installer.reset_mock()
    win_update.automatic_check("1.0.0")
    win_update.automatic_check("1.0.0")
    installer.assert_called_once()
    msi.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="SHA-256"):
        win_update.download(str(channel), True, False, "1.0.0")
    profiles.write(channel, {**data, "arch": "other"})
    with pytest.raises(ValueError, match="architecture"):
        win_update.download(str(channel), True, False, "1.0.0")


def test_cancel_before_submission(isolated, monkeypatch):
    job = "cd" * 6
    d = profiles.folder() / "jobs" / job
    d.mkdir(parents=True)
    profiles.write(d / "status.json", {"status": "queued", "started": jobs.time.time()})
    jobs.cancel(job)
    monkeypatch.setenv("COLAB_WIN_ACCOUNT", "default")
    invoke = MagicMock()
    with pytest.raises(KeyboardInterrupt):
        jobs.worker(job, invoke)
    invoke.assert_not_called()
    assert jobs.status(d)["status"] == "cancelled"


@pytest.mark.parametrize("failed", [False, True])
def test_fetch_before_teardown(tmp_path, mocker, mock_common_state, failed):
    from colab_cli.client import PostAssignmentResponse, RuntimeProxyInfo

    response = MagicMock(spec=PostAssignmentResponse)
    response.endpoint = "endpoint"
    response.runtime_proxy_info = RuntimeProxyInfo(
        token="t", url="http://fixture", tokenExpiresInSeconds=3600
    )
    mock_common_state.client.assign.return_value = response
    src = tmp_path / "train.py"
    src.write_text("print(1)")

    def fetch(*args, **kwargs):
        mock_common_state.client.unassign.assert_not_called()
        if failed:
            raise TimeoutError()

    download = mocker.patch.object(transfer, "sync_tree", side_effect=fetch)
    result = runner.invoke(
        app,
        [
            "run",
            "--fetch",
            "/content/report.txt",
            "--output-dir",
            str(tmp_path),
            str(src),
        ],
    )
    assert result.exit_code == int(failed), result.exception
    assert download.call_args.args[1] == tmp_path / "report.txt"
    assert mock_common_state.client.unassign.called != failed
