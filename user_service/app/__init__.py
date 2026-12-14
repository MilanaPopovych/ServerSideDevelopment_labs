import logging
import os

from dotenv import load_dotenv
from flask import Flask
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.instrumentation.grpc import GrpcInstrumentorServer
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

from app import models  # noqa: F401
from app.extensions import db, jwt, migrate
from app.telemetry import init_telemetry
from app.views import api_bp

_telemetry_initialized = False


def create_app():
    global _telemetry_initialized
    load_dotenv()

    service_name = os.getenv("OTEL_SERVICE_NAME", "user-service")
    if not _telemetry_initialized:
        init_telemetry(service_name)
        GrpcInstrumentorServer().instrument()
        _telemetry_initialized = True

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
        "DATABASE_URL", "postgresql://postgres:postgres@db:5432/expenses_db"
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["JWT_SECRET_KEY"] = os.getenv("JWT_SECRET_KEY", "dev-fallback-secret-key")

    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)

    # Інструментування HTTP-запитів Flask та SQL-запитів SQLAlchemy
    FlaskInstrumentor().instrument_app(app)
    with app.app_context():
        SQLAlchemyInstrumentor().instrument(engine=db.engine)

    @jwt.unauthorized_loader
    def missing_token_callback(error_string):
        logging.warning("Unauthorized access attempt: %s", error_string)  # noqa: LOG015
        return {"error": "unauthorized", "message": error_string}, 401

    @jwt.invalid_token_loader
    def invalid_token_callback(error_string):
        logging.warning("Invalid JWT token: %s", error_string)  # noqa: LOG015
        return {"error": "unauthorized", "message": error_string}, 401

    @jwt.expired_token_loader
    def expired_token_callback(jwt_header, jwt_payload):
        logging.warning("Expired JWT token")  # noqa: LOG015
        return {"error": "token_expired", "message": "Token has expired"}, 401

    app.register_blueprint(api_bp)
    return app