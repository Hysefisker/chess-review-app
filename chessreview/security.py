"""Only the app's own pages may use the app.

It listens on 127.0.0.1, but a web page you visit can still send requests there. Such a page could start an analysis,
or point its own domain at 127.0.0.1 and read your games (DNS rebinding). So: only our own address as Host, no requests
that come from another site, and a header on everything that changes something, which another site cannot send.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from flask import Flask, jsonify, request

HEADER = "X-Chess-Review"
MAX_BYTES = 64 * 1024 * 1024
OWN_HOST = re.compile(r"(127\.0\.0\.1|localhost|\[::1\])(:\d+)?", re.IGNORECASE)
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    # the pages set widths and colours with style="..."; scripts only come from files
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                               "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
}


def _refuse(why: str, code: int = 403):
    return jsonify({"error": why}), code


def protect(app: Flask) -> None:
    """Refuse requests that another website makes to this app."""
    app.config["MAX_CONTENT_LENGTH"] = MAX_BYTES

    @app.before_request
    def only_our_own_pages():
        if not OWN_HOST.fullmatch(request.headers.get("Host", "")):
            return _refuse("Chess Review only answers on 127.0.0.1.")
        reading = request.method in ("GET", "HEAD")
        site = request.headers.get("Sec-Fetch-Site")
        if site in ("cross-site", "same-site"):
            # a link on another page may open the app, and nothing else
            if not (request.method == "GET" and request.headers.get("Sec-Fetch-Mode") == "navigate"
                    and request.headers.get("Sec-Fetch-Dest") == "document"):
                return _refuse("Another website asked for this.")
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc.lower() != request.headers["Host"].lower():
            return _refuse("Another website asked for this.")
        if not reading and request.headers.get(HEADER) != "1":
            return _refuse("This request did not come from the app. Reload the page and try again.")
        if (request.content_length or 0) > MAX_BYTES:
            # read it to the end, or the browser shows a broken connection and not this text
            left = min(request.content_length, 8 * MAX_BYTES)
            while left > 0 and (chunk := request.environ["wsgi.input"].read(min(left, 1 << 20))):
                left -= len(chunk)
            return _refuse(f"That file is too big (the limit is {MAX_BYTES >> 20} MB). Import it in smaller parts.", 413)

    @app.after_request
    def headers(response):
        for name, value in HEADERS.items():
            response.headers.setdefault(name, value)
        return response
