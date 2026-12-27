"""Build relocatable x64 and ARM64 Windows clients and per-user MSI packages."""

import argparse
import hashlib
from importlib import metadata
import io
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
import zipfile

import distlib
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
CACHE = ROOT / ".tools" / "build-cache"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
    "project"
]["version"]
PYTHON = "3.13.17"
PY_HASH = {
    "amd64": "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38",
    "arm64": "7b58787a047b400edbfcb539aa3cdb4e2ed77bf0f22cae42b7c01cedd7dd6614",
}
WIX_HASH = "f30ef0c74e2a986126539c5780be93ac24e8136eaf723b1937b26272703ae173"


def sha(file):
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch(name, url, digest):
    path = CACHE / name
    if not path.exists() or sha(path) != digest:
        urllib.request.urlretrieve(url, path)
    if sha(path) != digest:
        raise ValueError(f"Checksum mismatch for {name}")
    return path


def run(*args, **kw):
    subprocess.run(args, cwd=ROOT, check=True, **kw)


def verify_arch(root, arch):
    machine = {"amd64": 0x8664, "arm64": 0xAA64}[arch]
    for file in root.rglob("*"):
        if file.suffix.lower() not in (".exe", ".dll", ".pyd"):
            continue
        with file.open("rb") as f:
            f.seek(60)
            f.seek(struct.unpack("<I", f.read(4))[0])
            if f.read(6) != b"PE\0\0" + struct.pack("<H", machine):
                raise ValueError(f"Unexpected machine type in {file}")


def client(arch, folder, uv):
    python = fetch(
        f"python-{arch}.zip",
        f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-{arch}.zip",
        PY_HASH[arch],
    )
    internal = folder / "_internal"
    with zipfile.ZipFile(python) as z:
        z.extractall(internal)
    requirements = CACHE / "runtime.txt"
    run(
        uv,
        "export",
        "--locked",
        "--no-dev",
        "--no-emit-project",
        "-o",
        requirements,
        stdout=subprocess.DEVNULL,
    )
    run(
        uv,
        "pip",
        "install",
        "--quiet",
        "--target",
        internal / "Lib" / "site-packages",
        "--no-compile",
        "--require-hashes",
        "--only-binary",
        ":all:",
        "--python-version",
        "3.13",
        "--python-platform",
        ("aarch64" if arch == "arm64" else "x86_64") + "-pc-windows-msvc",
        "-r",
        requirements,
    )
    # Do not ship generated command wrappers that reference the build machine.
    for subdir in ("Scripts", "bin"):
        scripts = internal / "Lib/site-packages" / subdir
        if scripts.exists():
            shutil.rmtree(scripts)
    # CPython 3.13.17's ARM64 embed archive includes an unused x64 CRT helper.
    if arch == "arm64":
        (internal / "vcruntime140_1.dll").unlink()
    (internal / "python313._pth").write_text(
        "python313.zip\n.\nLib/site-packages\n", encoding="ascii"
    )
    run(uv, "build", "--wheel", "--out-dir", CACHE)
    wheel = CACHE / f"colab_cli_win-{VERSION}-py3-none-any.whl"
    with zipfile.ZipFile(wheel) as z:
        z.extractall(internal / "Lib/site-packages")
    launcher = Path(distlib.__file__).parent / (
        "t64.exe" if arch == "amd64" else "t64-arm.exe"
    )
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as z:
        z.writestr("__main__.py", "from colab_cli.cli import main\nmain()\n")
    (folder / "colab.exe").write_bytes(
        launcher.read_bytes()
        + b"#!<launcher_dir>\\_internal\\python.exe -B\n"
        + payload.getvalue()
    )
    license = next(f for f in metadata.files("distlib") if f.name == "LICENSE.txt")
    shutil.copyfile(license.locate(), folder / "distlib-LICENSE.txt")
    for filename in ("LICENSE", "NOTICE", "README.md"):
        shutil.copy2(ROOT / filename, folder)
    if os.environ.get("GITHUB_REPOSITORY"):
        (folder / "update-source.txt").write_text(
            "https://github.com/"
            + os.environ["GITHUB_REPOSITORY"]
            + "/releases/latest/download/colab-win-"
            + arch
            + ".json",
            encoding="utf-8",
        )
    verify_arch(folder, arch)
    if arch == platform.machine().lower():
        run(folder / "colab.exe", "doctor")
    else:
        print(f"{arch} PE headers verified. Run smoke tests on matching hardware.")


def msi(arch, folder, tmp):
    wix = fetch(
        "wix.zip",
        "https://api.nuget.org/v3-flatcontainer/wix/5.0.2/wix.5.0.2.nupkg",
        WIX_HASH,
    )
    with zipfile.ZipFile(wix) as z:
        z.extractall(tmp / "wix")
    ver = Version(VERSION)
    build = ver.micro * 100 + int(ver.local.split(".")[-1])
    version = f"{ver.major}.{ver.minor}.{build}"
    target = DIST / f"colab-win-{arch}.msi"
    run(
        tmp / "wix/tools/net6.0/any/wix.exe",
        "build",
        "tools/installer.wxs",
        "-arch",
        "x64" if arch == "amd64" else "arm64",
        "-d",
        f"Source={folder}",
        "-d",
        f"Version={version}",
        "-intermediateFolder",
        tmp / "obj",
        "-pdbtype",
        "none",
        "-o",
        target,
        env={**os.environ, "DOTNET_ROLL_FORWARD": "Major"},
    )
    manifest = {
        "version": VERSION,
        "arch": arch,
        "url": target.name,
        "sha256": sha(target),
    }
    target.with_suffix(".json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--arch", choices=["amd64", "arm64", "all"], default=platform.machine().lower()
    )
    parser.add_argument("--no-msi", action="store_true")
    args = parser.parse_args()
    if sys.platform != "win32":
        raise SystemExit("Run on Windows")
    DIST.mkdir(exist_ok=True)
    CACHE.mkdir(exist_ok=True, parents=True)
    uv = os.getenv("UV") or shutil.which("uv")
    if not uv:
        raise SystemExit("Set UV to the path of uv.exe")
    for arch in ("amd64", "arm64") if args.arch == "all" else [args.arch]:
        with tempfile.TemporaryDirectory(dir=ROOT / ".tools") as tmp:
            folder = Path(tmp) / "colab"
            client(arch, folder, uv)
            if not args.no_msi:
                msi(arch, folder, Path(tmp))
            print(
                shutil.make_archive(
                    str(DIST / f"colab-win-{arch}"), "zip", tmp, "colab"
                )
            )
            target = DIST / ("colab" if arch == "amd64" else "colab-arm64")
            if target.exists():
                if (
                    not (target / "colab.exe").is_file()
                    or target.is_symlink()
                    or target.is_junction()
                ):
                    raise RuntimeError(f"Unexpected directory {target}")
                target.rename(Path(tmp) / "previous")
            folder.rename(target)


if __name__ == "__main__":
    main()
