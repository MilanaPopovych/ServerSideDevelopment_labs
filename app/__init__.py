import os

from dotenv import load_dotenv
from flask import Flask

from app import models  # noqa: F401 — потрібно, щоб Alembic бачив моделі при генерації міграцій
from app.extensions import db, migrate
from app.views import api_bp


def create_app():
    load_dotenv()

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
        "DATABASE_URL", "postgresql://postgres:postgres@db:5432/expenses_db"
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    db.init_app(app)
    migrate.init_app(app, db)

    app.register_blueprint(api_bp)
    return app