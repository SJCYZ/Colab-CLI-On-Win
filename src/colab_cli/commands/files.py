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

import click
import hashlib
from pathlib import Path
from colab_cli import transfer
import os
import tempfile
import typer
from colab_cli.i18n import echo
from typing import Optional
from typing_extensions import Annotated

from colab_cli.contents import ContentsClient


def ls(
    session: Annotated[
        Optional[str], typer.Option("-s", "--session", help="Session name")
    ] = None,
    path: Annotated[str, typer.Argument(help="Remote path to list")] = "content",
):
    """List files in a session"""
    from colab_cli.common import state

    name = state.resolve_session(session)
    s = state.get_session(name)
    contents = ContentsClient(s)
    try:
        data = contents.list_dir(path)
        state.history.log_event(name, "file_operation", {"op": "ls", "path": path})
        if data.get("type") == "directory":
            items = data.get("content", [])
            for item in sorted(
                items, key=lambda x: (x.get("type") != "directory", x.get("name"))
            ):
                suffix = "/" if item.get("type") == "directory" else ""
                echo(f"{item.get('name')}{suffix}")
        else:
            echo(data.get("name"))
    except Exception as e:
        echo(f"[colab] Error: {e}")
        raise typer.Exit(1)


def rm(
    session: Annotated[
        Optional[str], typer.Option("-s", "--session", help="Session name")
    ] = None,
    path: Annotated[str, typer.Argument(help="Remote path to remove")] = ...,
):
    """Remove a remote file"""
    from colab_cli.common import state

    name = state.resolve_session(session)
    s = state.get_session(name)
    contents = ContentsClient(s)
    try:
        contents.rm(path)
        state.history.log_event(name, "file_operation", {"op": "rm", "path": path})
        echo(f"[colab] Deleted {path}")
    except Exception as e:
        echo(f"[colab] Error: {e}")
        raise typer.Exit(1)


def upload(
    session: Annotated[
        Optional[str], typer.Option("-s", "--session", help="Session name")
    ] = None,
    local_path: Annotated[str, typer.Argument(help="Local file to upload")] = ...,
    remote_path: Annotated[str, typer.Argument(help="Remote path to upload to")] = ...,
    recursive: bool = typer.Option(
        False, "--recursive", "-r", help="Copy a directory recursively."
    ),
    resume: bool = typer.Option(
        False, "--resume", help="Use resumable chunks and verify SHA-256."
    ),
):
    """Upload a file to a session"""
    from colab_cli.common import state

    name = state.resolve_session(session)
    s = state.get_session(name)
    if recursive or resume:
        with transfer.Remote(s) as remote:
            if recursive:
                transfer.sync_tree(remote, local_path, remote_path)
            else:
                transfer.upload(
                    remote, Path(local_path), transfer.remote_path(remote_path)
                )
        echo("[colab] Upload verified.")
        return
    if not os.path.isfile(local_path):
        echo(f"[colab] Local file '{local_path}' not found.")
        raise typer.Exit(1)
    contents = ContentsClient(s)
    try:
        contents.upload(local_path, remote_path)
        state.history.log_event(
            name,
            "file_operation",
            {"op": "upload", "local": local_path, "remote": remote_path},
        )
        echo(f"[colab] Uploaded '{local_path}' to '{remote_path}'")
    except Exception as e:
        echo(f"[colab] Upload failed: {e}")
        raise typer.Exit(1)


def download(
    session: Annotated[
        Optional[str], typer.Option("-s", "--session", help="Session name")
    ] = None,
    remote_path: Annotated[
        str, typer.Argument(help="Remote path to download from")
    ] = ...,
    local_path: Annotated[
        str, typer.Argument(help="Local path to save the file")
    ] = ...,
    recursive: bool = typer.Option(
        False, "--recursive", "-r", help="Copy a directory recursively."
    ),
    resume: bool = typer.Option(
        False, "--resume", help="Use resumable chunks and verify SHA-256."
    ),
):
    """Download a file from a session"""
    from colab_cli.common import state

    name = state.resolve_session(session)
    s = state.get_session(name)
    if recursive or resume:
        with transfer.Remote(s) as remote:
            if recursive:
                transfer.sync_tree(remote, local_path, remote_path, pull=True)
            else:
                transfer.download(
                    remote, transfer.remote_path(remote_path), Path(local_path)
                )
        echo("[colab] Download verified.")
        return
    contents = ContentsClient(s)
    try:
        contents.download(remote_path, local_path)
        state.history.log_event(
            name,
            "file_operation",
            {"op": "download", "remote": remote_path, "local": local_path},
        )
        echo(f"[colab] Downloaded '{remote_path}' to '{local_path}'")
    except Exception as e:
        echo(f"[colab] Download failed: {e}")
        raise typer.Exit(1)


def edit(
    session: Annotated[
        Optional[str], typer.Option("-s", "--session", help="Session name")
    ] = None,
    remote_path: Annotated[str, typer.Argument(help="Remote path to edit")] = ...,
):
    """Edit a file on a running Colab session"""
    from colab_cli.common import state

    name = state.resolve_session(session)
    s = state.get_session(name)

    contents = ContentsClient(s)

    def get_file_hash(path):
        if not os.path.exists(path):
            return None
        with open(path, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()

    _, ext = os.path.splitext(remote_path)

    # Every handle must be closed before an external editor replaces the file.
    with tempfile.TemporaryDirectory(prefix="colab-edit-") as folder:
        local_path = os.path.join(folder, "edit" + ext)

        try:
            contents.download(remote_path, local_path)
        except FileNotFoundError:
            open(local_path, "xb").close()
        except Exception as error:
            echo(f"[colab] Cannot edit '{remote_path}': {error}", err=True)
            raise typer.Exit(1)

        hash_before = get_file_hash(local_path)

        try:
            click.edit(filename=local_path)
        except click.ClickException as error:
            echo(f"[colab] {error}", err=True)
            raise typer.Exit(1)

        hash_after = get_file_hash(local_path)

        if hash_after is not None and hash_after != hash_before:
            try:
                contents.upload(local_path, remote_path)
            except Exception:
                # Keep the user's work if the session expires while editing.
                with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as recovery:
                    with open(local_path, "rb") as edited:
                        recovery.write(edited.read())
                echo(
                    f"[colab] Upload failed. Edits saved to '{recovery.name}'.",
                    err=True,
                )
                raise typer.Exit(1)
            state.history.log_event(
                name,
                "file_operation",
                {"op": "edit", "remote": remote_path},
            )
            echo(f"[colab] Edited and uploaded '{remote_path}'")
        else:
            echo(f"[colab] No changes made to '{remote_path}'")


def register(app: typer.Typer):
    app.command()(ls)
    app.command()(rm)
    app.command()(upload)
    app.command()(download)
    app.command()(edit)
