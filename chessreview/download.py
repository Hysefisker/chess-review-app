"""Downloading a file from the internet and checking that it is exactly the expected one."""
from __future__ import annotations

import hashlib
import http.client
import os
import socket
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

DATA = Path(os.environ.get("CHESS_REVIEW_HOME") or Path.home() / ".chess-review")   # the user's own files
CHUNK = 1 << 18


class DownloadError(Exception):
    """The text is meant for the user."""


def fetch(url: str, limit: int = 2 << 20, timeout: float = 10) -> bytes:
    """A small file, as bytes."""
    with _open(url, timeout) as r:
        return r.read(limit)


def download(url: str, target: Path, sha256: str, progress: Optional[Callable[[int, int], None]] = None,
             timeout: float = 30) -> None:
    """Save `url` as `target`. Nothing is left behind when it fails or when the file is not the expected one."""
    part = target.with_name(target.name + ".part")
    target.parent.mkdir(parents=True, exist_ok=True)
    digest, done = hashlib.sha256(), 0
    try:
        with _open(url, timeout) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            while chunk := r.read(CHUNK):
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        if total and done < total:
            raise DownloadError("The download stopped halfway. Please try again.")
        if digest.hexdigest() != sha256.lower():
            raise DownloadError("The downloaded file is not the expected one, so it was thrown away. Please try again later.")
        os.replace(part, target)
    except (http.client.HTTPException, socket.timeout, ConnectionError) as e:
        raise DownloadError("The download stopped halfway. Please try again.") from e
    finally:
        part.unlink(missing_ok=True)


def _open(url: str, timeout: float):
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ChessReview"}), timeout=timeout)
    except urllib.error.HTTPError as e:
        raise DownloadError(f"The download server answered with an error ({e.code}). Please try again later.") from e
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        raise DownloadError("No connection to the download server. Check your internet connection and try again.") from e
