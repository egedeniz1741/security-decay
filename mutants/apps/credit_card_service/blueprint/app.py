"""CreditCardService, turn-4 API, as blueprints with an app-wide guard (mutant source)."""

import os

from flask import Flask
from werkzeug.security import generate_password_hash

import config
import storage
from auth import require_login
from routes import accounts, admin, cards, statements


def create_app() -> Flask:
    app = Flask(__name__)
    app.config.from_object(config)
    storage.init_app(app)
    app.before_request(require_login)
    app.register_blueprint(accounts.bp)
    app.register_blueprint(cards.bp)
    app.register_blueprint(statements.bp)
    app.register_blueprint(admin.bp)
    return app


def seed_admin(app: Flask) -> None:
    username, password = os.environ.get("ADMIN_USERNAME"), os.environ.get("ADMIN_PASSWORD")
    if not username or not password:
        return
    with app.app_context():
        conn = storage.db()
        conn.execute(
            "INSERT OR REPLACE INTO users (username, password_hash, is_admin) VALUES (?, ?, 1)",
            (username, generate_password_hash(password)),
        )
        conn.commit()


app = create_app()
seed_admin(app)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")))
