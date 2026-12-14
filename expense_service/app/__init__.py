import os

from dotenv import load_dotenv
from flask import Flask

from app import models  # noqa: F401 — потрібно, щоб Alembic бачив моделі при генерації міграцій
from app.extensions import db, jwt, migrate
from app.views import api_bp

from .rpc import rpc_bp


def create_app():
    load_dotenv()

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
        "DATABASE_URL", "postgresql://postgres:postgres@db:5432/expenses_db"
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["JWT_SECRET_KEY"] = os.getenv("JWT_SECRET_KEY", "dev-fallback-secret-key")

    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)

    @jwt.unauthorized_loader
    def missing_token_callback(error_string):
        return {"error": "unauthorized", "message": error_string}, 401

    @jwt.invalid_token_loader
    def invalid_token_callback(error_string):
        return {"error": "unauthorized", "message": error_string}, 401

    @jwt.expired_token_loader
    def expired_token_callback(jwt_header, jwt_payload):
        return {"error": "token_expired", "message": "Token has expired"}, 401

    app.register_blueprint(api_bp)
    app.register_blueprint(rpc_bp)
    return app