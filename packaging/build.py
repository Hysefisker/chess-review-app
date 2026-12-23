"""Builds everything a release consists of, on any system (Python 3.13):

    python packaging/build.py [--out dist] [--cache DIR] [--no-windows]

    ChessReview-app.zip      the app and the Python packages it needs, for every system (updates, install.sh)
    ChessReview-windows.zip  ready to run on Windows: Python + the app + Stockfish
    ChessReview-source.zip   the source (update.bat)
    install.ps1, install.sh  the installers
    release.json             version, notes and checksums, read by chessreview/update.py and update.bat
    SHA256SUMS               read by the installers

Nothing is compiled or installed: every download is pinned by checksum in pins.json (Stockfish: chessreview/getengine.py)
and only unpacked. Windows gets Python from the PSF's own package on nuget.org, laid out like their "embeddable" zip.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import py_compile
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from chessreview.download import download                    # noqa: E402
PINS = json.loads((ROOT / "packaging" / "pins.json").read_text(encoding="utf-8"))
REPO = re.search(r'REPO = "(.+?)"', (ROOT / "chessreview/__init__.py").read_text(encoding="utf-8"))[1]
VERSION = re.search(r'__version__ = "(.+?)"', (ROOT / "chessreview/__init__.py").read_text(encoding="utf-8"))[1]
STAMP = (2026, 1, 1, 0, 0, 0)            # the same input gives the same zip
STDLIB_SKIP = {"test", "idlelib", "ensurepip", "tkinter", "turtledemo", "venv", "pydoc_data", "site-packages", "__pycache__"}
PRIVATE = [":!HANDOFF.md", ":!.claude"]  # working notes, not part of the program
README = """Chess Review

1. If you see this inside the zip file: choose "Extract all" first.
2. In the extracted folder, double-click "Chess Review".

The app opens in your browser. Everything stays on this computer.
Your games are in the folder .chess-review in your user folder. To remove the app, delete this folder.

An easier way that also gives you a shortcut on the desktop:
https://github.com/{repo}

"Chess Review.exe" is Python's own pythonw.exe with another name, so its signature says Python Software Foundation.
Stockfish (folder engine) is free software under the GPL version 3, see engine/Copying.txt.
Its source: https://github.com/official-stockfish/Stockfish/tree/{sf}
"""


def cached(url: str, sha: str, cache: Path) -> Path:
    target = cache / url.rsplit("/", 1)[-1]
    if not target.is_file() or sha256(target) != sha:
        print("  download", url)
        download(url, target, sha)
    return target


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compiled(folder: Path) -> None:
    """Bytecode for the Python that the installers use, so that the first start is quick (others ignore it)."""
    for f in sorted(folder.rglob("*.py")):
        py_compile.compile(str(f), dfile=f.relative_to(folder).as_posix(), doraise=True,
                           invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)


def pack(folder: Path, target: Path) -> None:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(p for p in folder.rglob("*") if p.is_file()):
            info = zipfile.ZipInfo(f.relative_to(folder).as_posix(), STAMP)
            info.external_attr = (0o755 if f.suffix == ".sh" else 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, f.read_bytes())


def packages(lib: Path, cache: Path) -> None:
    """The pure-Python packages, each with its licence. MarkupSafe has an optional C part that we leave out: it would be an
    unsigned .pyd, which Smart App Control blocks, and it falls back to Python by itself."""
    for p in PINS["packages"]:
        archive = cached(p["url"], p["sha256"], cache)
        if archive.suffix == ".whl":
            with zipfile.ZipFile(archive) as z:
                z.extractall(lib)
            continue
        with tarfile.open(archive) as t:        # a source archive: take the package folder and the licence, run nothing
            top = archive.name.removesuffix(".tar.gz")
            for m in t:
                name = m.name.removeprefix(top + "/").removeprefix("src/")
                if m.isfile() and name.startswith(p["name"] + "/") and not name.endswith((".c", ".pyi")):
                    target = lib / name
                elif m.isfile() and name in ("LICENSE.txt", "PKG-INFO"):
                    target = lib / f"{top}.dist-info" / name.replace("PKG-INFO", "METADATA")
                else:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(t.extractfile(m).read())
    odd = [f for f in lib.rglob("*") if f.suffix.lower() in (".pyd", ".dll", ".exe", ".so")]
    assert not odd, f"compiled files in the packages: {odd}"


def icns(png: Path, target: Path) -> None:
    """A Mac icon file is a list of PNGs; ours has the one of 256 x 256."""
    data = png.read_bytes()
    target.write_bytes(b"icns" + struct.pack(">I", len(data) + 16) + b"ic08" + struct.pack(">I", len(data) + 8) + data)


def tracked(*paths: str) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "--", *paths], cwd=ROOT, check=True, capture_output=True, text=True)
    return [f for f in out.stdout.split("\0") if f and (ROOT / f).is_file()]


def build_app(work: Path, cache: Path) -> Path:
    app = work / "app"
    for f in tracked("chessreview", "LICENSE", "THIRD_PARTY.md"):
        (app / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / f, app / f)
    packages(app / "lib", cache)
    compiled(app)
    for f in ("launch.py", "uninstall.sh"):
        shutil.copy(ROOT / "packaging" / f, app / f)
    icns(ROOT / "chessreview/static/icon.png", app / "icon.icns")
    (app / "VERSION").write_text(VERSION, encoding="utf-8")
    return app


def build_windows(work: Path, cache: Path, app: Path) -> Path:
    sys.path.insert(0, str(app / "lib"))    # flask, which getengine imports
    from chessreview import getengine
    win, pin = work / "windows", PINS["python_windows"]
    with zipfile.ZipFile(cached(pin["url"], pin["sha256"], cache)) as z:
        z.extractall(work / "nuget")
    tools, dll = work / "nuget" / "tools", "python" + "".join(pin["version"].split(".")[:2])
    (win / "python").mkdir(parents=True)
    for f in tools.glob("*.*"):
        if f.suffix in (".dll", ".exe"):
            shutil.copy(f, win / f.name.replace("pythonw.exe", "Chess Review.exe"))
    for f in (tools / "DLLs").iterdir():
        if f.suffix in (".dll", ".pyd"):
            shutil.copy(f, win / "python" / f.name)
    shutil.copy(tools / "LICENSE.txt", win / "python" / "LICENSE.txt")
    with zipfile.ZipFile(win / "python" / f"{dll}.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((tools / "Lib").rglob("*.py")):
            name = f.relative_to(tools / "Lib")
            if name.parts[0] not in STDLIB_SKIP:
                py_compile.compile(str(f), str(work / "x.pyc"), name.as_posix(), doraise=True,
                                   invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
                z.writestr(zipfile.ZipInfo(name.with_suffix(".pyc").as_posix(), STAMP), (work / "x.pyc").read_bytes(),
                           zipfile.ZIP_DEFLATED)
    # Only these folders: a Python that is already on the computer can't get in the way
    (win / f"{dll}._pth").write_text(f"python\\{dll}.zip\npython\nimport site\n", encoding="utf-8")
    shutil.copy(ROOT / "packaging" / "sitecustomize.py", win / "python")
    # Stockfish
    name, sha = getengine.FILES["windows", "x86-64"]
    getengine.unpack(cached(f"{getengine.RELEASE}/{name}", sha, cache), win / "engine")
    # the app
    shutil.copytree(app, win / f"app-{VERSION}")
    shutil.copy(app / "launch.py", win)
    (win / "current.txt").write_text(f"app-{VERSION}", encoding="utf-8")
    (win / "installed.json").write_text(json.dumps({"kind": "windows"}), encoding="utf-8")
    shutil.copy(ROOT / "packaging" / "uninstall.ps1", win)
    shutil.copy(ROOT / "chessreview/static/icon.ico", win)
    (win / "READ ME - extract this zip first.txt").write_text(README.format(repo=REPO, sf=getengine.VERSION),
                                                              encoding="utf-8", newline="\r\n")
    return win


def unsigned(folder: Path) -> list[str]:
    """Programs and libraries without a signature (whether a signature is valid is checked on Windows, in ci.yml)."""
    out = []
    for f in sorted(folder.rglob("*")):
        if f.suffix.lower() in (".exe", ".dll", ".pyd", ".sys", ".ocx"):
            data = f.read_bytes()[:4096]
            pe = struct.unpack_from("<I", data, 60)[0]
            directories = pe + 24 + (112 if struct.unpack_from("<H", data, pe + 24)[0] == 0x20B else 96)
            if not struct.unpack_from("<II", data, directories + 8 * 4)[1]:
                out.append(f.relative_to(folder).as_posix())
    return out


def source_zip(target: Path) -> None:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in tracked(".", *PRIVATE):
            info = zipfile.ZipInfo(f"chess-review-{VERSION}/{f}", STAMP)
            info.external_attr, info.compress_type = (0o755 if f.endswith(".sh") else 0o644) << 16, zipfile.ZIP_DEFLATED
            z.writestr(info, (ROOT / f).read_bytes())


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--out", default=str(ROOT / "dist"), type=Path)
    p.add_argument("--cache", type=Path, help="Keep the downloads here")
    p.add_argument("--no-windows", action="store_true", help="Skip the Windows bundle (quick, for testing install.sh)")
    args = p.parse_args()
    if sys.version_info[:2] != (3, 13):
        sys.exit("Build with Python 3.13: the bytecode has to match the Python in the bundle.")
    out, work = args.out.resolve(), args.out.resolve() / "work"
    cache = (args.cache or out / "cache").resolve()
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    cache.mkdir(parents=True, exist_ok=True)

    app = build_app(work, cache)
    files = [out / "ChessReview-app.zip", out / "ChessReview-source.zip"]
    pack(app, files[0])
    source_zip(files[1])
    if not args.no_windows:
        win = build_windows(work, cache, app)
        left = unsigned(win)
        print("Unsigned programs in the Windows bundle:", ", ".join(left) or "none")
        assert all(f.startswith("engine/stockfish") for f in left), "only Stockfish may be unsigned"
        files.append(out / "ChessReview-windows.zip")
        pack(win, files[-1])
    for name in ("install.ps1", "install.sh"):
        files.append(out / name)
        files[-1].write_bytes((ROOT / name).read_bytes().replace(b"\r\n", b"\n").replace(b"@REPO@", REPO.encode()))

    notes = ROOT / "packaging" / "NOTES.md"
    release = {"version": VERSION, "notes": notes.read_text(encoding="utf-8").strip() if notes.is_file() else "",
               **{key: {"name": f.name, "sha256": sha256(f), "size": f.stat().st_size}
                  for key, f in (("app", files[0]), ("source", files[1]))}}
    files.append(out / "release.json")
    files[-1].write_text(json.dumps(release, indent=1), encoding="utf-8")
    (out / "SHA256SUMS").write_text("".join(f"{sha256(f)}  {f.name}\n" for f in files), encoding="utf-8", newline="\n")
    shutil.rmtree(work)
    for f in files:
        print(f"{f.stat().st_size / 1e6:7.1f} MB  {f.name}")


if __name__ == "__main__":
    main()
