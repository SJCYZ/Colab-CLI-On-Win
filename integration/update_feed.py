"""Run uv run --locked --with trustme integration/update_feed.py after building the MSI.

Use a process-local test CA. Only the final Windows Installer launch is mocked.
"""

import json
import ssl
import tempfile
import threading
import os
import platform
from packaging.version import Version
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from colab_cli import profiles, win_update
import trustme


class Feed(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.observed.append(self.path)
        if self.path not in self.server.files:
            self.send_error(404)
            return
        body = self.server.files[self.path]
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def run():
    folder = Path(__file__).resolve().parents[1] / "dist"
    manifest = folder / f"colab-win-{platform.machine().lower()}.json"
    installer = manifest.with_suffix(".msi")
    info = json.loads(manifest.read_bytes())
    assert info["url"] == installer.name and Version(info["version"]) > Version("0")
    payload = installer.read_bytes()
    msi_path = "/release/" + installer.name
    with (
        tempfile.TemporaryDirectory() as d,
        ThreadingHTTPServer(("127.0.0.1", 0), Feed) as srv,
    ):
        root = Path(d)
        srv.observed = []
        srv.files = {
            "/release/" + manifest.name: manifest.read_bytes(),
            msi_path: payload,
        }
        ca = trustme.CA()
        ca.cert_pem.write_to_path(root / "ca.pem")
        cert = ca.issue_cert("127.0.0.1")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cert.configure_cert(context)
        srv.socket = context.wrap_socket(srv.socket, server_side=True)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            with (
                patch.dict(
                    os.environ,
                    {
                        "REQUESTS_CA_BUNDLE": str(root / "ca.pem"),
                        "NO_PROXY": "127.0.0.1",
                    },
                ),
                patch.object(profiles, "base", return_value=root),
                patch.object(win_update, "launch") as launch,
            ):
                source = (
                    "https://127.0.0.1:"
                    + str(srv.server_port)
                    + "/release/"
                    + manifest.name
                )
                win_update.download(source, False, True, "0", True)
                win_update.automatic_check("0")
                win_update.automatic_check("0")
                launch.assert_called_once()
                assert launch.call_args.args[0].read_bytes() == payload
                assert len(srv.observed) == 3, srv.observed
                print("HTTPS feed, correct MSI download, daily check suppression OK")
                srv.files[msi_path] = payload[:-1] + bytes([payload[-1] ^ 1])
                try:
                    win_update.download(source, True, False, "0")
                except ValueError as exc:
                    assert "SHA-256" in str(exc)
                else:
                    raise AssertionError("unexpected launch")
                launch.assert_called_once()
                print("Corrupted MSI rejected without installer invocation")
        finally:
            srv.shutdown()


if __name__ == "__main__":
    run()
