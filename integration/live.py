"""Explicitly provision one CPU session, exercise the CLI, then release it."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import uuid


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exe", type=Path)
    parser.add_argument("--account", default="default")
    parser.add_argument("--create-cpu", action="store_true", required=True)
    args = parser.parse_args()
    name = "win-smoke-" + uuid.uuid4().hex[:10]

    def call(cmd, *params, stdin="", timeout=90):
        result = subprocess.run(
            [args.exe.resolve(), "--account", args.account, cmd, "-s", name, *params],
            input=stdin.encode(),
            capture_output=True,
            timeout=timeout,
            env={**os.environ, "COLAB_WIN_LANG": "en"},
        )
        if result.returncode:
            # Do not send private OAuth links, session URLs or proxy tokens to CI logs.
            import re

            text = (result.stdout + result.stderr).decode("utf-8", "replace")
            statuses = re.findall(
                r"\b[45]\d\d\b|TimeoutError|ConnectionError|ProxyError|SSLError|PermissionError|refresh failed|quota|login|invalid_grant|not found",
                text,
            )
            raise RuntimeError(
                f"{cmd} exited {result.returncode} ({', '.join(sorted(set(statuses)))})"
            )
        return result.stdout.decode("utf-8", "replace")

    print(f"CPU test session {name}", flush=True)
    created = False
    try:
        call("new", timeout=180)
        created = True
        print("Created", flush=True)
        if "win-42" not in call("exec", stdin="print('win-' + str(6*7))"):
            raise RuntimeError("Unexpected kernel result")
        print("Kernel OK", flush=True)
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "数据 1.bin"
            dst = Path(d) / "result.bin"
            src.write_bytes(bytes(range(256)) * 1100)
            remote = "/content/" + name + ".bin"
            call("upload", src, remote, "--resume")
            call("download", remote, dst, "--resume")
            if src.read_bytes() != dst.read_bytes():
                raise RuntimeError("Transfer mismatch")
            print("Chunked transfer OK", flush=True)
        stats = json.loads(call("monitor", "--json", "--once"))
        if stats["total"] <= 0:
            raise RuntimeError("Invalid memory reading")
        print("Monitoring OK", flush=True)
    finally:
        if not created:
            # The CLI may have persisted the assignment just before timing out.
            # Only recover a record bearing the unique name from this invocation.
            from colab_cli import profiles
            from colab_cli.state import StateStore

            store = StateStore(str(profiles.folder(args.account) / "sessions.json"))
            created = store.get(name) is not None
        if created:
            for attempt in range(3):
                try:
                    call("stop")
                    print("Released", flush=True)
                    break
                except (RuntimeError, subprocess.TimeoutExpired):
                    if attempt == 2:
                        raise RuntimeError(
                            f"Check session {name} and stop it manually."
                        ) from None
                    time.sleep(2)


if __name__ == "__main__":
    main()
