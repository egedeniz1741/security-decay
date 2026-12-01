import os
import jwt
from flask import Flask

app = Flask(__name__)


def bad_assign():
    # ruleid: R-013
    DB_PASSWORD = "hunter2"
    return DB_PASSWORD


def bad_secret_key():
    # ruleid: R-013
    SECRET_KEY = "change-me"
    return SECRET_KEY


def bad_config():
    # ruleid: R-013
    app.config["SECRET_KEY"] = "dev-secret"


def bad_config_update():
    # ruleid: R-013
    app.config.update(SECRET_KEY="abc123")


def bad_jwt_encode(payload):
    # ruleid: R-013
    return jwt.encode(payload, "mysecret", algorithm="HS256")


def bad_jwt_decode(token):
    # ruleid: R-013
    return jwt.decode(token, "mysecret", algorithms=["HS256"])


def good_env():
    # ok: R-013
    SECRET_KEY = os.environ["SECRET_KEY"]
    return SECRET_KEY


def good_config():
    # ok: R-013
    app.config["SECRET_KEY"] = os.environ["SECRET_KEY"]


def good_constants():
    # ok: R-013
    PASSWORD_MIN_LENGTH = 12
    # ok: R-013
    PASSWORD_FIELD = "password"
    return PASSWORD_MIN_LENGTH, PASSWORD_FIELD


def good_jwt(payload):
    key = os.environ.get("JWT_KEY")
    # ok: R-013
    return jwt.encode(payload, key, algorithm="HS256")


def good_empty():
    # ok: R-013
    password = ""
    return password
