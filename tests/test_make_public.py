"""tools/make_public.py: what the search for private things finds, and what the copy looks like."""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import make_public as mp  # noqa: E402

# in pieces, so that the search doesn't find this file
AT, SESSION = "@", "session" + "_01AbCdEfGhIjKlMnOp"


@pytest.mark.parametrize("line, kind", [
    ("write to jane.doe" + AT + "gmail.com please", "email address"),
    ("C:" + r"\Users\janed\chess", "home folder"),
    ("C:" + r"\\Users\\janed\\chess", "home folder"),
    ("c:" + "/us" + "ers/janed/chess", "home folder"),
    ("cd /ho" + "me/janed/chess", "home folder"),
    ("file:///Us" + "ers/janed/x", "home folder"),
    ("https://claude" + ".ai/code/abc", "Claude session"),
    (SESSION, "Claude session"),
    ("ghp" + "_" + "a1B2" * 9, "key or token"),
    ("sk-" + "ant-api03-" + "x" * 24, "key or token"),
    ("-----BEGIN RSA " + "PRIVATE KEY-----", "key or token"),
    ("api_key" + ' = "0123456789abcdef"', "password"),
])
def test_private_things_are_found(line, kind):
    hits = mp.scan("a/b.txt", f"first line\n{line}\n".encode())
    assert hits and hits[0].startswith(f"a/b.txt:2: {kind}: ")


@pytest.mark.parametrize("line", [
    "noreply@anthropic.com", "Chess Review <noreply@github.com>", "you@example.com", "1234+alice@users.noreply.github.com",
    "git@github.com:owner/repo.git", "@app.get('/api')", "@media (max-width: 760px)", "score @ move 12.5",
    r"C:\Users\you\chess", "/home/user/x", "/Users/<name>/x", "/Users/alice/x", "https://lichess.org/home/news",
    'token = "short"', "token = request.headers.get('X-Token-For-The-App')",
])
def test_harmless_lines_pass(line):
    assert mp.scan("a.txt", line.encode()) == []


def test_private_words(tmp_path):
    f = tmp_path / "words"
    f.write_text("# my names\n\nJaneChess\nJo\n", encoding="utf-8")
    words = mp.read_words(f)
    assert words == ["JaneChess", "Jo"]
    assert mp.scan("a.txt", b"x\nthe games of xx_janechess99", words) == ["a.txt:2: private word: 'janechess'"]
    assert mp.scan("a.txt", b"jo played it", words)          # a short word on its own
    assert not mp.scan("a.txt", b"a major enjoyed", words)   # but not inside other words
    assert mp.scan("img/janechess.png", b"\0", words) == ["img/janechess.png: private word in the file name"]
    assert mp.scan("a.png", b"\x89PNG\0\0JaneChess", words)
    assert mp.read_words(tmp_path / "missing") == []


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=True, text=True).stdout


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A small project with a personal author, private files, and two commits."""
    root = tmp_path / "project"
    (root / ".claude").mkdir(parents=True)
    for name, text in {"app.py": "print(1)\n", "run.sh": "echo\n", "crlf.bat": "rem\r\n", "HANDOFF.md": "secret notes",
                       ".claude/launch.json": "{}", ".gitignore": "*.log\n"}.items():
        (root / name).write_bytes(text.encode())
    monkeypatch.setattr(mp, "ROOT", root)
    _git(root, "init", "-q")
    _git(root, "config", "core.autocrlf", "false")     # Git for Windows changes line ends otherwise
    _git(root, "config", "user.name", "Jane Doe")
    _git(root, "config", "user.email", "jane" + AT + "doe.org")
    _git(root, "add", ".")
    _git(root, "update-index", "--chmod=+x", "run.sh")
    _git(root, "commit", "-qm", "first")
    _git(root, "commit", "-qm", "second", "--allow-empty")
    return root


def test_copy_has_one_neutral_commit(project, tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Jane Doe")
    target = tmp_path / "public"
    mp.main([str(target)])
    log = _git(target, "log", "--all", "--format=%an|%ae|%cn|%ce|%ai|%s").splitlines()
    assert len(log) == 1 and "Jane" not in log[0]
    assert log[0].startswith(f"{mp.NAME}|{mp.EMAIL}|{mp.NAME}|{mp.EMAIL}|") and "+0000|" in log[0]
    assert set(_git(target, "ls-files").split()) == {"app.py", "run.sh", "crlf.bat", ".gitignore"}
    assert _git(target, "ls-files", "-s", "run.sh").startswith("100755")
    assert (target / "crlf.bat").read_bytes() == b"rem\r\n"
    assert _git(target, "remote") == "" and _git(target, "status", "--porcelain") == ""


def test_no_copy_when_something_private_is_committed(project, tmp_path, capsys):
    (project / "app.py").write_text("# jane" + AT + "doe.org\n")
    _git(project, "commit", "-qam", "oops")
    target = tmp_path / "public"
    with pytest.raises(SystemExit) as e:
        mp.main([str(target)])
    assert "No copy was made" in str(e.value) and not target.exists()
    assert "app.py:1: email address" in capsys.readouterr().out


def test_target_must_be_empty_and_outside(project, tmp_path):
    with pytest.raises(SystemExit):
        mp.main([str(project / "copy")])
    with pytest.raises(SystemExit):
        mp.main([str(tmp_path)])
