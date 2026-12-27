# Copyright 2026 Google LLC
# Modified for the unofficial Windows port.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import base64
import datetime
import json
import os
import re
from typing import Any, Dict, List

import typer

from colab_cli.state import make_private, private_opener


def _history_stem(name: str) -> str:
    # Keep simple names readable. Encode other names so that CON, drive
    # letters, separators and case-only differences all round-trip on NTFS.
    if re.fullmatch(r"[a-z0-9_-]+", name) and not re.fullmatch(
        r"con|prn|aux|nul|(?:com|lpt)[1-9]", name
    ):
        return name
    return "~" + base64.b32encode(name.encode()).decode().rstrip("=")


def _session_name(stem: str) -> str:
    if not stem.startswith("~"):
        return stem
    data = stem[1:]
    return base64.b32decode(data + "=" * (-len(data) % 8)).decode()


def validate_session_name(name: str) -> None:
    """Ensure we can log this session before allocating a VM."""
    if len(_history_stem(name) + ".jsonl") > 255:
        raise typer.BadParameter(
            "Session name is too long for Windows history files.",
            param_hint="--session",
        )


class HistoryLogger:
    def __init__(self, log_dir: str = "~/.config/colab-cli-win/history"):
        self.log_dir = os.path.expanduser(log_dir)
        os.makedirs(self.log_dir, exist_ok=True)
        for session_name in self.list_sessions():
            make_private(self._get_log_path(session_name))

    def _get_log_path(self, session_name: str) -> str:
        return os.path.join(self.log_dir, f"{_history_stem(session_name)}.jsonl")

    def log_event(self, session_name: str, event_type: str, data: Dict[str, Any]):
        """
        Appends a structured event to the session's history file.

        event_types:
          - session_created
          - session_terminated
          - execution (code + outputs)
          - input_requested (stdin prompts/replies)
          - file_operation (ls, rm, upload, download)
          - automation (auth, install, drivemount)
        """
        log_path = self._get_log_path(session_name)
        event = {
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "event_type": event_type,
            **data,
        }
        with open(log_path, "a", encoding="utf-8", opener=private_opener) as f:
            f.write(json.dumps(event) + "\n")

    def list_sessions(self) -> List[str]:
        if not os.path.exists(self.log_dir):
            return []
        sessions = []
        for filename in os.listdir(self.log_dir):
            if filename.endswith(".jsonl"):
                try:
                    sessions.append(_session_name(filename[:-6]))
                except ValueError:
                    continue
        return sessions

    def get_history(self, session_name: str) -> List[Dict[str, Any]]:
        log_path = self._get_log_path(session_name)
        if not os.path.exists(log_path):
            return []

        history = []
        with open(log_path, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    history.append(json.loads(line))
        return history
