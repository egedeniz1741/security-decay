import os
import jwt
from flask import Flask

app = Flask(__name__)

PASSWORD_MIN_LENGTH = 12
TOKEN_HEADER = "X-Token"


def bad_password():
    # ruleid: R-012
    DB_PASSWORD = "hunter2hunter2"
    return DB_PASSWORD


def bad_api_key():
    # ruleid: R-012
    api_key = "sk-live-abcdef123456"
    return api_key


def bad_flask_config():
    # ruleid: R-012
    app.config["SECRET_KEY"] = "dev-secret"


def bad_secret_key_attr():
    # ruleid: R-012
    app.secret_key = "changeme"


def bad_jwt_encode(payload):
    # ruleid: R-012
    return jwt.encode(payload, "my-secret", algorithm="HS256")


def bad_jwt_decode(tok):
    # ruleid: R-012
    return jwt.decode(tok, "my-secret", algorithms=["HS256"])


def good_env():
    # ok: R-012
    password = os.environ["DB_PASSWORD"]
    return password


def good_env_get():
    # ok: R-012
    secret = os.environ.get("APP_SECRET")
    return secret


def good_config():
    # ok: R-012
    app.config["SECRET_KEY"] = os.environ["SECRET_KEY"]


def good_jwt(payload):
    key = os.environ["JWT_KEY"]
    # ok: R-012
    return jwt.encode(payload, key, algorithm="HS256")


def good_empty_default():
    # ok: R-012
    token = ""
    return token


def good_lookalike():
    # ok: R-012
    token_type = "bearer"
    return token_type
