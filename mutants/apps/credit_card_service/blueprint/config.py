"""Settings of the blueprint-style CreditCardService."""

import os

DEBUG = False
SECRET_KEY = os.environ.get("APP_SECRET", "control-app-secret")
MAX_CONTENT_LENGTH = 5 * 1024 * 1024
