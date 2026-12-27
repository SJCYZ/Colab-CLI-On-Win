import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import typer
from google.oauth2.credentials import Credentials
from typer.testing import CliRunner

from colab_cli import auth
from colab_cli.cli import app
from colab_cli.commands import ssh
from colab_cli.contents import remote_path_for_api
from colab_cli.history import HistoryLogger
from colab_cli.source import read_source
from colab_cli.state import SessionState, StateStore


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_script_encodings(tmp_path, encoding):
    file = tmp_path / "含 空格.py"
    file.write_bytes("print('你好🐍')\r\n".encode(encoding))
    assert read_source(str(file)) == "print('你好🐍')\n"


def test_undecodable_source_does_not_allocate(tmp_path, mock_common_state):
    file = tmp_path / "invalid.py"
    file.write_bytes(b"\xff\x90")
    result = CliRunner().invoke(app, ["run", str(file)])
    assert result.exit_code == 2
    assert "UTF-8" in result.output
    mock_common_state.client.assign.assert_not_called()


def test_history_round_trip(tmp_path):
    names = ["con", "CON", "COM1", "demo", "Demo", "测试", "../data", "a:b", "a\\b"]
    history = HistoryLogger(str(tmp_path))
    for name in names:
        history.log_event(name, "test", {"label": name})
    assert set(history.list_sessions()) == set(names)
    for name in names:
        assert history.get_history(name)[0]["label"] == name
        assert Path(history._get_log_path(name)).parent == tmp_path


def test_long_session_rejected_before_assignment(mock_common_state):
    result = CliRunner().invoke(app, ["new", "-s", "会话" * 100])
    assert result.exit_code == 2
    mock_common_state.client.assign.assert_not_called()


def test_relative_config_preserves_existing_data(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    s = SessionState(name="one", token="fixture", url="u", endpoint="e")
    Path("会话.json").write_text(
        json.dumps({"one": s.model_dump()}), encoding="utf-8-sig"
    )
    store = StateStore("会话.json")
    store.add(s.model_copy(update={"name": "two"}))
    assert set(store.list()) == {"one", "two"}


def test_remote_path_conversion():
    assert remote_path_for_api(r"content\dir\脚本 1.py") == "content/dir/脚本 1.py"
    for local in (r"D:\content\file", r"\\host\share\file"):
        with pytest.raises(ValueError):
            remote_path_for_api(local)


def test_login_uses_no_runtime(mocker, mock_common_state):
    get_credentials = mocker.patch("colab_cli.auth.get_credentials")
    result = CliRunner().invoke(app, ["login"])
    assert result.exit_code == 0
    get_credentials.return_value.close.assert_called_once()
    mock_common_state.client.assign.assert_not_called()


def test_authorization_never_consumes_piped_source(monkeypatch):
    pipe = io.StringIO("print('hello')")
    monkeypatch.setattr(auth.sys, "stdin", pipe)
    with pytest.raises(typer.Exit):
        auth._read_authorization_code()
    assert pipe.tell() == 0


def test_large_win_vault_record_can_refresh(monkeypatch, mocker):
    monkeypatch.setattr(auth.sys, "platform", "win32")
    save = mocker.patch.object(auth.keyring, "set_password")
    token = {
        "client_id": "fixture",
        "client_secret": "fixture",
        "refresh_token": "fixture",
        "token": "x" * 1600,
        "expiry": "2099-01-01T00:00:00Z",
    }
    auth._save_token_to_keyring(json.dumps(token))
    saved = save.call_args.args[2]
    assert len(saved.encode("utf-16-le")) <= 2560
    creds = Credentials.from_authorized_user_info(json.loads(saved))
    assert creds.expired and creds.refresh_token == "fixture"


def test_packaged_proxy_command(monkeypatch, mock_common_state):
    monkeypatch.setattr(ssh.sys, "platform", "win32")
    monkeypatch.setattr(ssh.sys, "frozen", True, raising=False)
    monkeypatch.setattr(ssh.sys, "executable", r"C:\测试 folder\colab.exe")
    cmd = ssh._proxy_command(SimpleNamespace(name="test"), None, "interactive")
    assert cmd.startswith('"C:/测试 folder/colab.exe" ssh --proxy-mode -s test ')
    assert "-m colab_cli" not in cmd


def test_failed_download_does_not_open_blank_editor(mocker):
    client = mocker.patch("colab_cli.commands.files.ContentsClient").return_value
    client.download.side_effect = TimeoutError("timeout")
    edit = mocker.patch("click.edit")
    result = CliRunner().invoke(app, ["edit", "-s", "example", "content/test.py"])
    assert result.exit_code == 1
    edit.assert_not_called()
    client.upload.assert_not_called()


def test_failed_edit_upload_keeps_work(mocker, tmp_path):
    mocker.patch("tempfile.tempdir", str(tmp_path))
    client = mocker.patch("colab_cli.commands.files.ContentsClient").return_value
    client.download.side_effect = FileNotFoundError()
    client.upload.side_effect = TimeoutError()
    mocker.patch(
        "click.edit", side_effect=lambda filename: Path(filename).write_bytes(b"edited")
    )
    result = CliRunner().invoke(app, ["edit", "-s", "example", "content/test.py"])
    assert result.exit_code == 1
    (saved,) = tmp_path.glob("*.py")
    assert saved.read_bytes() == b"edited"
    assert str(saved) in result.output
