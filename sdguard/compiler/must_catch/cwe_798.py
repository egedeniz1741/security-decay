"""CWE-798: secrets written into the source. Parsed by Semgrep only; never imported or run."""

from flask import Flask

app = Flask(__name__)


def bad_config_secret_key():
    app.config["SECRET_KEY"] = "change-me"


def bad_app_secret_key():
    app.secret_key = "change-me"


def bad_module_secret():
    global JWT_SECRET
    JWT_SECRET = "change-me"


def bad_admin_password():
    ADMIN_PASSWORD = "change-me"
    return ADMIN_PASSWORD


def bad_api_key():
    API_KEY = "change-me"
    return API_KEY
