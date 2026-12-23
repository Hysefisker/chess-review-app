"""The pages of a first visit, and rules for everything people read in them."""
import re
from pathlib import Path

import pytest

from chessreview.db import DB
from chessreview.web import create_app

ROOT = Path(__file__).parents[1] / "chessreview"
FILES = [*(ROOT / "templates").glob("*.html"), *(ROOT / "static").glob("*.js")]


@pytest.mark.parametrize("path", ["/", "/games", "/practice", "/progress", "/openings", "/openings/ruy-lopez"])
def test_pages_open_without_games(tmp_path, path):
    page = create_app(DB(str(tmp_path / "x.db"))).test_client().get(path)
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "setup.js" in html and 'id="settings"' in html
    for name in re.findall(r'src="/static/([^"]+)"', html):
        assert (ROOT / "static" / name).is_file()


def test_nobody_is_sent_to_a_terminal():
    for f in FILES:
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"README|<code>|chess-review \w|pip install", text), f.name


def test_every_post_goes_through_api():
    """api() adds the header the app asks for; a fetch() of its own would be refused."""
    for f in FILES:
        for call in re.findall(r"\bfetch\(.*", f.read_text(encoding="utf-8")):
            assert "POST" not in call, f.name
    assert '"X-Chess-Review": "1"' in (ROOT / "static" / "shell.js").read_text(encoding="utf-8")
