"""Make a clean copy of the project that can be published: the files of the last commit, without the history.

    python tools/make_public.py ../chess-review-public [--name NAME] [--email EMAIL] [--message TEXT]
    python tools/make_public.py --check            (only look for private things)

The copy is a new git repository with one commit. Nothing is pushed.
First every file is searched for things that should stay private: email addresses, home folders with a user name,
links to Claude sessions, keys and passwords, and your own list of words in .private-words (one per line, for example
your name and your Chess.com name; git ignores that file). If anything is found, it is listed and no copy is made.
"""
from __future__ import annotations

import argparse
import io
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ("HANDOFF.md", ".claude/", ".private-words")   # never part of the copy (a folder ends with /)
NAME, EMAIL = "Chess Review", "noreply@chess-review.invalid"   # .invalid can never belong to anyone

OK_EMAIL = re.compile(r"^(no-?reply|git)@|@(.+\.)?(example\.(com|org|net)|users\.noreply\.github\.com)$|\.(invalid|test|example)$", re.I)
OK_USER = {"user", "username", "you", "yourname", "your-name", "name", "me", "public", "default", "runner", "alice", "bob"}

CHECKS = [
    ("email address", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")),
    ("home folder", re.compile(r"(?:\b[A-Za-z]:[\\/]+Users[\\/]+|(?:(?<![\w./-])|(?<=file://))/(?:home|Users)/)([\w.-]+)", re.I)),
    ("Claude session", re.compile(r"claude\.ai/(?:code/|chat/|share/)[\w/-]+|\bsession_\w{16,}|/tmp/claude-\d+")),
    ("key or token", re.compile(
        r"\b(?:gh[pousr]_\w{20,}|github_pat_\w{20,}|glpat-[\w-]{16,}|sk-[\w-]{20,}|AKIA[A-Z0-9]{16}|AIza[\w-]{30,}|"
        r"xox[abprs]-[\w-]{10,}|npm_\w{30,}|lip_\w{16,})|-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("password", re.compile(r"\b\w*(?:password|passwd|secret|api_?key|token)\w*[\"']?\s*[:=]\s*[\"']([^\"'\s]{12,})[\"']", re.I)),
]
TEXT_ONLY = {"email address", "password"}   # in pictures and fonts, chance bytes look like these


def read_words(path: Path) -> list[str]:
    if not path.is_file():
        return []
    lines = (ln.strip() for ln in path.read_text(encoding="utf-8-sig").splitlines())
    return [w for w in lines if w and not w.startswith("#")]


def _word_check(words: list[str], binary: bool) -> re.Pattern | None:
    """Long words are found inside other words too (a name in a file name); short ones only on their own."""
    words = [w for w in words if len(w) >= 5 or not binary]
    parts = [re.escape(w) if len(w) >= 4 else rf"(?<!\w){re.escape(w)}(?!\w)" for w in words]
    return re.compile("|".join(parts), re.I) if parts else None


def scan(name: str, data: bytes, words: list[str] = ()) -> list[str]:
    """Private things in one file, as 'file:line: kind: what'."""
    binary = b"\0" in data[:8000]
    checks = [(kind, rx) for kind, rx in CHECKS if not (binary and kind in TEXT_ONLY)]
    if rx := _word_check(list(words), binary):
        checks.append(("private word", rx))
    in_name = _word_check(list(words), False)
    found = [f"{name}: private word in the file name"] if in_name and in_name.search(name) else []
    for number, line in enumerate(data.decode("utf-8", errors="replace").split("\n"), 1):
        for kind, rx in checks:
            for m in rx.finditer(line):
                if kind == "email address" and OK_EMAIL.search(m[0]) or kind == "home folder" and m[1].lower() in OK_USER:
                    continue
                found.append(f"{name}:{number}: {kind}: {m[0][:60]!r}")
    return found


def git(*args: str, cwd: Path | None = None, env: dict | None = None) -> bytes:
    p = subprocess.run(["git", *args], cwd=cwd or ROOT, env=env, capture_output=True)
    if p.returncode:
        raise SystemExit(f"git {args[0]} failed: {p.stderr.decode(errors='replace').strip()}")
    return p.stdout


def committed_files() -> dict[str, tuple[bytes, bool]]:
    """path -> (content, executable) of every file in the last commit that may be published."""
    out = {}
    with tarfile.open(fileobj=io.BytesIO(git("-c", "core.autocrlf=false", "archive", "--format=tar", "HEAD"))) as tar:
        for m in tar:
            if any(m.name == p or p.endswith("/") and (m.name + "/").startswith(p) for p in PRIVATE):
                continue
            if m.isfile():
                out[m.name] = (tar.extractfile(m).read(), bool(m.mode & 0o100))
            elif not m.isdir():
                raise SystemExit(f"{m.name} is a link: replace it with a normal file first.")
    return out


def write_copy(files: dict[str, tuple[bytes, bool]], target: Path, name: str, email: str, message: str) -> None:
    for path, (data, executable) in files.items():
        (target / path).parent.mkdir(parents=True, exist_ok=True)
        (target / path).write_bytes(data)
        if executable:
            (target / path).chmod(0o755)
    # no settings from this computer: they could add a name, a time zone, a signature or a hook
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, TZ="UTC",
               GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=email)
    git("init", "-q", "--template=", cwd=target, env=env)
    git("symbolic-ref", "HEAD", "refs/heads/main", cwd=target, env=env)
    for key, value in (("user.name", name), ("user.email", email), ("core.autocrlf", "false")):
        git("config", key, value, cwd=target, env=env)     # later commits in the copy stay neutral too
    git("add", "--all", "--force", cwd=target, env=env)
    # Windows has no such mark on its files
    if programs := [path for path, (_, executable) in files.items() if executable]:
        git("update-index", "--chmod=+x", "--", *programs, cwd=target, env=env)
    git("commit", "-q", "-m", message, cwd=target, env=env)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Make a clean copy of the last commit that can be published.")
    ap.add_argument("target", nargs="?", help="a new or empty folder outside this project")
    ap.add_argument("--check", action="store_true", help="only search for private things")
    ap.add_argument("--name", default=NAME)
    ap.add_argument("--email", default=EMAIL)
    ap.add_argument("--message", default="Chess Review")
    ap.add_argument("--words", type=Path, default=ROOT / ".private-words", help="your list of private words")
    args = ap.parse_args(argv)
    if not args.check and not args.target:
        ap.error("give a target folder, or --check")
    if args.target:
        target = Path(args.target).resolve()
        if target == ROOT or ROOT in target.parents:
            sys.exit("The target must be outside this project.")
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            sys.exit(f"{target} is not an empty folder.")

    words = read_words(args.words)
    if not words:
        print(f"Note: no words in {args.words.name}, so names are not checked. Put your own name and user names there, one per line.")
    if git("status", "--porcelain").strip():
        print("Note: there are changes that are not committed. The copy has only what is committed.")
    files = committed_files()
    found = [hit for path in sorted(files) for hit in scan(path, files[path][0], words)]
    if found:
        print("\n".join(found))
        sys.exit(f"{len(found)} private thing(s) found in {len(files)} files. No copy was made.")
    print(f"{len(files)} files checked, nothing private found.")
    if not args.check:
        write_copy(files, target, args.name, args.email, args.message)
        print(f"The copy is in {target}: one commit by {args.name} <{args.email}>. Look through it before you publish it.")


if __name__ == "__main__":
    main()
