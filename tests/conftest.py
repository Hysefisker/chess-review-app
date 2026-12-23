"""The app refuses changes without the header its own pages send (security.py), so the test client sends it too."""
import flask
from flask.testing import FlaskClient


class PageClient(FlaskClient):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.environ_base["HTTP_X_CHESS_REVIEW"] = "1"


flask.Flask.test_client_class = PageClient
