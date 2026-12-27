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

from typing import Optional

import typer
from colab_cli.i18n import echo
from typing_extensions import Annotated

from colab_cli import auto_update
from colab_cli.auto_update import get_app_version
from colab_cli.common import state


def pay():
    """Open the Colab signup page to manage compute units"""
    import webbrowser

    url = "https://colab.research.google.com/signup"
    echo(f"[colab] Opening {url}...")
    webbrowser.open(url)


def url(
    session: Annotated[
        Optional[str], typer.Option("-s", "--session", help="Session name")
    ] = None,
    host: Annotated[
        str,
        typer.Option(
            "--host",
            help=(
                "Colab frontend host (origin) to use for the URL. The Colab "
                "frontend resolves `dbu` against `window.location.origin`, "
                "so this only changes the page origin, not the embedded "
                "backend path."
            ),
        ),
    ] = "https://colab.research.google.com",
    open_browser: Annotated[
        bool,
        typer.Option(
            "--open",
            help=(
                "After printing the URL, also open it in the system browser. "
                "Off by default so the command remains pipeable "
                "(e.g. `colab url -s s1 | xclip`)."
            ),
        ),
    ] = False,
):
    """Print a browser URL that connects to an existing session.

    Format: ``https://<host>/notebooks/empty.ipynb?dbu=<urlencoded path>#datalabBackendUrl=<host>/tun/m/<endpoint>``,
    where the path is ``/tun/m/<endpoint>``. When opened, the Colab frontend
    skips ``/tun/m/assign`` and attaches the kernel to our existing VM.

    Two backend-URL signals are embedded:

    - ``?dbu=<urlencoded path>`` — the ``datalab_backend_url`` development
      query flag. The frontend resolves the value against
      ``window.location.origin``.

    - ``#datalabBackendUrl=<full URL>`` — the hash-fragment form. Some
      frontend code paths consult this first and ignore ``dbu``, so we
      emit both for robustness. The fragment value is a FULL URL (with
      scheme + host) and is intentionally NOT URL-encoded — browsers do
      not decode the fragment before passing ``location.hash`` to page
      JS, and Colab's hash parser expects the raw string.

    The fragment's host always matches ``--host`` (the page origin), so
    Colab's same-origin enforcement on the embedded backend URL doesn't
    block the connection, and sandbox/dev users get a sandbox fragment
    automatically.
    """
    # Imported here (not at module top) to mirror the lazy-state pattern used
    # elsewhere in this module and avoid a circular import via colab_cli.common.
    from urllib.parse import quote

    from colab_cli.common import state

    name = state.resolve_session(session)
    s = state.store.get(name)
    if not s:
        echo(f"[colab] Session '{name}' not found.", err=True)
        raise typer.Exit(code=1)

    # Strip a trailing slash so we don't produce `https://host//notebooks/...`
    # or `https://host//tun/m/...` in the fragment URL.
    host_clean = host.rstrip("/")
    backend_path = f"/tun/m/{s.endpoint}"
    # `dbu` value is the backend path. URL-encode it (incl. the slashes via
    # `safe=""`) so the value survives any downstream non-strict query-string
    # re-parsing — this is also the form shown in real Colab connect URLs.
    dbu_value = quote(backend_path, safe="")
    # `#datalabBackendUrl=` value is the FULL backend URL, raw (un-encoded):
    # the browser does not decode the fragment before passing it to page JS,
    # and Colab's hash parser calls `new URL(rawString)` directly. Pinning
    # the host to `host_clean` (not hardcoding research.google.com) keeps
    # this aligned with the page origin so same-origin enforcement passes
    # for sandbox / dev hosts too.
    fragment_value = f"{host_clean}{backend_path}"
    connect_url = (
        f"{host_clean}/notebooks/empty.ipynb"
        f"?dbu={dbu_value}"
        f"#datalabBackendUrl={fragment_value}"
    )

    # Print the URL on its own line with no `[colab]` prefix so the output
    # is pipeable (`colab url -s s1 | xclip`, etc.).
    echo(connect_url)

    if open_browser:
        import webbrowser

        webbrowser.open(connect_url)


def log(
    session: Annotated[
        Optional[str],
        typer.Option(
            "-s",
            "--session",
            help="Session name (if omitted, lists all sessions with logs)",
        ),
    ] = None,
    lines: Annotated[
        Optional[int],
        typer.Option(
            "-n", "--lines", help="Number of lines to show/export (default: all)"
        ),
    ] = None,
    type: Annotated[
        Optional[str],
        typer.Option(
            "-t",
            "--type",
            help="Filter by event type (e.g., execution, file_operation)",
        ),
    ] = None,
    output: Annotated[
        Optional[str],
        typer.Option(
            "-o",
            "--output",
            help="Output file path (suffix determines format: .ipynb, .md, .txt, .jsonl)",
        ),
    ] = None,
):
    """Manage and view session history logs"""
    if not session:
        sessions_with_logs = state.history.list_sessions()
        if not sessions_with_logs:
            echo("[colab] No session history found.")
        else:
            echo("[colab] Sessions with history logs:")
            for n in sorted(sessions_with_logs):
                echo(f"  {n}")
        return

    events = state.history.get_history(session)
    if not events:
        echo(f"[colab] No history found for session '{session}'.")
        return

    if type:
        events = [e for e in events if e.get("event_type") == type]

    if lines:
        events = events[-lines:]

    if output:
        from colab_cli.converter import export_history

        export_history(events, session, output)
    else:
        for event in events:
            ts = event.get("timestamp", "").split(".")[0].replace("T", " ")
            etype = event.get("event_type", "unknown")

            if etype == "execution":
                preview = event.get("code", "").strip().split("\n")[0][:60]
                echo(f"[{ts}] EXEC: {preview}...")
            elif etype == "file_operation":
                echo(
                    f"[{ts}] FILE: {event.get('op')} {event.get('path', event.get('remote', ''))}"
                )
            elif etype == "automation":
                echo(f"[{ts}] AUTO: {event.get('op')}")
            elif etype == "stdin_request":
                echo(f"[{ts}] INPT: {event.get('prompt', '').strip()}")
            elif etype == "input_reply":
                echo(f"[{ts}] RPLY: {event.get('value', '').strip()}")
            else:
                echo(f"[{ts}] EVENT: {etype}")


def whoami():
    """[debug] Print the active credentials' identity, scopes, and expiry.

    Mints an access token using the same path the rest of the CLI uses
    (`auth.get_credentials(...)` honoring the global `--auth=...` flag),
    then queries Google's tokeninfo endpoint and prints a human-readable
    summary. Useful when debugging "why is my call to
    colab.pa.googleapis.com 403-ing" — the answer is almost always a
    missing scope or a token whose `email` doesn't match what you
    expected.

    Hidden from `colab --help` because end users shouldn't need it; reach
    it via `colab whoami --help` or by knowing the name.
    """
    import json
    import urllib.error
    import urllib.parse
    import urllib.request

    from colab_cli.auth import get_credentials

    provider = state.auth_provider

    # Mint a fresh token. Some credential types (service-account, GCE, some
    # impersonated creds) don't populate `.token` until refresh() is called,
    # so we always refresh — cheap, ~1 RPC, and avoids a confusing
    # `creds.token is None` failure mode for valid credentials.
    sess = get_credentials(state.client_oauth_config, provider=provider)
    creds = sess.credentials
    try:
        from google.auth.transport.requests import Request as _GoogleAuthRequest

        creds.refresh(_GoogleAuthRequest())
    except Exception as e:
        echo(f"[colab] whoami: failed to refresh credentials: {e}", err=True)
        raise typer.Exit(code=1)

    token = creds.token
    if not token:
        echo(
            "[colab] whoami: credentials have no access token after refresh; "
            "the auth provider may have failed silently.",
            err=True,
        )
        raise typer.Exit(code=1)

    # Hit Google's tokeninfo endpoint. We use stdlib urllib (rather than the
    # already-authorized `sess`) deliberately: tokeninfo accepts the token as
    # a query parameter and does NOT want a Bearer header alongside it.
    qs = urllib.parse.urlencode({"access_token": token})
    url = f"https://oauth2.googleapis.com/tokeninfo?{qs}"
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            body = resp.read().decode("utf-8")
            info = json.loads(body)
    except urllib.error.HTTPError as e:
        # tokeninfo returns 400 for invalid/expired/revoked tokens with a
        # JSON body like {"error":"invalid_token","error_description":"..."}.
        # Surface that body so the developer can see *why* it was rejected.
        try:
            err_body = e.read().decode("utf-8")
        except Exception:
            err_body = ""
        echo(
            f"[colab] whoami: tokeninfo returned HTTP {e.code}: {err_body or e.reason}",
            err=True,
        )
        raise typer.Exit(code=1)
    except Exception as e:
        echo(f"[colab] whoami: tokeninfo request failed: {e}", err=True)
        raise typer.Exit(code=1)

    # Format. Provider name from the AuthProvider enum (e.g. "adc"); email
    # may be missing for tokens scoped without `userinfo.email`, in which
    # case we say so explicitly rather than printing "Email: None".
    email = info.get("email") or "<unavailable: token has no userinfo.email scope>"
    expires_in = info.get("expires_in")
    try:
        expires_min = int(expires_in) // 60
        expires_str = f"{expires_min}m"
    except (TypeError, ValueError):
        expires_str = str(expires_in) if expires_in else "<unknown>"

    audience = info.get("audience") or info.get("aud") or "<none>"
    scopes = (info.get("scope") or "").split()

    echo(f"Auth provider: {provider.value}")
    echo(f"Email:         {email}")
    echo(f"Audience:      {audience}")
    echo(f"Expires in:    {expires_str}")
    if scopes:
        echo("Scopes:")
        for s in sorted(scopes):
            echo(f"  - {s}")
    else:
        echo("Scopes:        <none>")


def version_command():
    """Show the version of the Colab CLI"""
    echo(f"Version: {get_app_version()} (unofficial Windows port)")


def login(
    open_browser: bool = typer.Option(
        False,
        "--open",
        help="Open the Google authorization page in the default browser.",
    ),
):
    """Sign in without creating a runtime."""
    import os
    from colab_cli.auth import get_credentials

    if open_browser:
        os.environ["COLAB_WIN_OPEN_LOGIN"] = "1"
    try:
        session = get_credentials(
            state.client_oauth_config, provider=state.auth_provider
        )
    finally:
        if open_browser:
            os.environ.pop("COLAB_WIN_OPEN_LOGIN", None)
    session.close()
    echo(f"[colab] Credentials ready ({state.auth_provider.value}).")


def doctor():
    """Check the local installation without signing in or calling Google."""
    import json
    import platform
    import shutil
    import sys
    from importlib.resources import files
    from pathlib import Path
    from tempfile import TemporaryDirectory

    import keyring
    import nbformat
    import requests

    from colab_cli.state import Settings, SettingsStore

    version_command()
    echo(
        f"System: {platform.system()} {platform.machine()}, Python {platform.python_version()}"
    )
    echo(f"Streams: stdin={sys.stdin.encoding}, stdout={sys.stdout.encoding}")
    echo(f"OpenSSH (optional): {shutil.which('ssh') or 'missing'}")
    try:
        backend = keyring.get_keyring()
        echo(f"Keyring: {type(backend).__module__}.{type(backend).__name__}")
        if not backend.priority:
            echo("Warning: sign-in may not persist.", err=True)
        config = Path(state.client_oauth_config)
        if not config.is_file():
            config = files("colab_cli").joinpath("oauth_config.json")
        client = json.loads(config.read_text(encoding="utf-8-sig"))["installed"]
        if not client.get("client_id") or not client.get("auth_uri"):
            raise ValueError("Invalid OAuth client configuration")
        if not Path(requests.certs.where()).is_file():
            raise FileNotFoundError("Missing CA certificate bundle")
        nbformat.validate(nbformat.v4.new_notebook())
        folder = Path(state.store.path).parent
        with TemporaryDirectory(dir=folder) as tmp:
            probe = SettingsStore(str(Path(tmp) / "test.json"))
            probe.save(Settings(latest_version="check"))
            if probe.load().latest_version != "check":
                raise OSError("Failed to read back test settings")
        echo(f"Session directory: {folder}")
    except Exception as error:
        echo(f"[colab] Local check failed: {error}", err=True)
        raise typer.Exit(1)
    echo("[colab] Local checks passed. Google connectivity was not tested.")


def update_command(
    auto: Annotated[
        Optional[bool],
        typer.Option(
            "--auto/--no-auto",
            help="Opt in or out of daily Windows upgrades on interactive use.",
        ),
    ] = None,
    source: Annotated[
        Optional[str],
        typer.Option(
            "--source", help="Trusted HTTPS or local Windows release manifest."
        ),
    ] = None,
    remember: Annotated[
        bool, typer.Option("--remember", help="Save this Windows update channel.")
    ] = False,
    install: Annotated[
        bool,
        typer.Option(
            "--install",
            help="Verify and install the latest Windows MSI from the selected channel.",
        ),
    ] = False,
):
    """Check a Windows release channel or the upstream version."""
    from colab_cli import win_update
    from colab_cli import profiles

    if auto is False and not source and not install and not remember:
        path = profiles.base() / "updates.json"
        profiles.write(path, {**profiles.read(path, {}), "auto": False})
        echo("Automatic Windows upgrades disabled.")
        return
    channel = source or win_update.default_source()
    if channel:
        try:
            win_update.download(channel, install, remember, get_app_version(), auto)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            echo(f"[colab] Windows update failed: {exc}", err=True)
            raise typer.Exit(1)
        return
    if auto or remember or (install and not auto_update.is_self_install_supported()):
        echo(
            "[colab] Configure a Windows release manifest with --source URL_OR_PATH --remember.",
            err=True,
        )
        raise typer.Exit(1)
    latest = auto_update.check_for_updates(quiet=False)
    if not install:
        return

    if not auto_update.is_self_install_supported():
        echo(
            "[colab] '--install' self-install is only supported on Linux and macOS.",
            err=True,
        )
        raise typer.Exit(code=1)

    if not auto_update._is_newer(latest, auto_update.get_app_version()):
        return

    auto_update.self_install()


def _print_resource(filename: str) -> None:
    import importlib.resources
    import os

    content = None
    try:
        # Try reading from package resources
        ref = importlib.resources.files("colab_cli").joinpath(filename)
        if ref.is_file():
            content = ref.read_text(encoding="utf-8")
    except Exception:
        pass

    if not content:
        # Fallback to local file for development
        local_path = os.path.abspath(
            os.path.join(
                os.path.dirname(__file__),
                "../../../skills/colab-operator/SKILL.md"
                if filename == "SKILL.md"
                else f"../../../{filename}",
            )
        )
        if os.path.exists(local_path):
            try:
                with open(local_path, "r", encoding="utf-8") as f:
                    content = f.read()
            except Exception:
                pass

    if content:
        echo(content)
    else:
        echo(f"[colab] {filename} content not available.", err=True)
        raise typer.Exit(code=1)


def readme():
    """Print the bundled README.md file"""
    _print_resource("README.md")


def skill():
    """Print the bundled SKILL.md file"""
    _print_resource("SKILL.md")


def test_public_api():
    """Probe and cache whether active credentials can access the Public and Tunnel APIs."""
    from colab_cli.common import state

    pub_ok, tun_ok = state.client.check_api_access()
    echo(f"Public API (colaboratory.googleapis.com): {'OK' if pub_ok else 'FAILED'}")
    echo(f"Tunnel API (colab.research.google.com):   {'OK' if tun_ok else 'FAILED'}")


def logout():
    """Sign out by clearing the local OAuth2 token

    Removes cached OAuth2 credentials and local runtime proxy tokens without
    revoking the shared Google Cloud SDK OAuth grant or stopping running VMs.
    """
    import logging

    from colab_cli.auth import AuthProvider, clear_oauth_token
    from colab_cli.common import state

    if state.auth_provider == AuthProvider.ADC:
        echo(
            "[colab] Using --auth=adc. Run 'gcloud auth application-default "
            "revoke' to sign out."
        )
        return

    try:
        removed = clear_oauth_token()
    except Exception as e:
        logging.getLogger(__name__).warning("Failed to clear OAuth token: %s", e)
        echo(
            f"[colab] Failed to clear OAuth token ({e}).",
            err=True,
        )
        raise typer.Exit(code=1)

    echo("[colab] Logged out." if removed else "[colab] Already logged out.")

    try:
        settings = state.settings_store.load()
        if (
            settings.public_api_supported is not None
            or settings.tunnel_api_supported is not None
        ):
            settings.public_api_supported = None
            settings.tunnel_api_supported = None
            state.settings_store.save(settings)
    except Exception:
        pass

    try:
        active = state.store.list()
        for s in active.values():
            if s.token or s.token_expires_at is not None:
                s.token = ""
                s.token_expires_at = None
                state.store.add(s)
    except Exception as e:
        echo(
            f"[colab] Warning: Could not update local session cache ({e}).",
            err=True,
        )
        return

    if active:
        echo(
            f"[colab] Warning: {len(active)} local session(s) may still be "
            "running on the previous account.",
            err=True,
        )


def register(app: typer.Typer):
    app.command()(doctor)
    app.command()(login)
    app.command()(pay)
    app.command()(log)
    app.command()(logout)
    app.command(name="url")(url)
    app.command(name="version")(version_command)
    app.command(name="update")(update_command)
    # Developer-only debugging aid; hidden from `colab --help` but still
    # reachable via `colab whoami` / `colab whoami --help`.
    app.command(name="whoami", hidden=True)(whoami)
    app.command(name="test-public-api", hidden=True)(test_public_api)
    app.command(name="readme")(readme)
    app.command(name="README", hidden=True)(readme)
    app.command(name="skill")(skill)
    app.command(name="SKILL", hidden=True)(skill)
