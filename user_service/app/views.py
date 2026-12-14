from datetime import UTC, datetime
from typing import Any, cast

from flask import Blueprint, jsonify, request
from flask_jwt_extended import create_access_token, jwt_required
from marshmallow import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.auth import (
    get_current_auth,
    hash_password,
    roles_required,
    verify_password,
)
from app.extensions import db
from app.models import UserModel
from app.schemas import (
    LoginSchema,
    UserRoleUpdateSchema,
    UserSchema,
)

api_bp = Blueprint("api", __name__)

user_schema = UserSchema()
users_schema = UserSchema(many=True)
login_schema = LoginSchema()
user_role_schema = UserRoleUpdateSchema()


def error_response(error_code: str, message: Any, status_code: int):
    return jsonify({"error": error_code, "message": message}), status_code


# Healthcheck API (Публічні)
@api_bp.route("/healthz/live", methods=["GET"])
def liveness_check():
    return jsonify({"status": "alive", "timestamp": datetime.now(UTC).isoformat()}), 200


@api_bp.route("/healthz/ready", methods=["GET"])
def readiness_check():
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify(
            {
                "status": "ready",
                "database": "postgresql",
                "timestamp": datetime.now(UTC).isoformat(),
            }
        ), 200
    except SQLAlchemyError as exc:
        return error_response("database_unavailable", str(exc), 503)


# Auth Endpoints (Публічні)
@api_bp.route("/register", methods=["POST"])
def register():
    payload = request.get_json(silent=True) or {}
    try:
        data = cast(dict[str, Any], user_schema.load(payload))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    username = data["name"].strip()
    if UserModel.query.filter_by(name=username).first():
        return error_response("conflict", f"User '{username}' already exists", 409)

    new_user = UserModel(
        name=username,
        password_hash=hash_password(data["password"]),
        role="user",
    )
    try:
        db.session.add(new_user)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error_response("conflict", f"User '{username}' already exists", 409)

    return jsonify(user_schema.dump(new_user)), 201


@api_bp.route("/login", methods=["POST"])
def login():
    payload = request.get_json(silent=True) or {}
    try:
        data = cast(dict[str, Any], login_schema.load(payload))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    user = UserModel.query.filter_by(name=data["name"].strip()).first()
    if not user or not verify_password(data["password"], user.password_hash):
        return error_response("unauthorized", "Invalid username or password", 401)

    access_token = create_access_token(
        identity=str(user.id),
        additional_claims={"roles": [user.role]},
    )
    return jsonify({"access_token": access_token}), 200


# User Endpoints
@api_bp.route("/users", methods=["GET"])
@roles_required("auditor", "admin")
def get_users():
    users = UserModel.query.all()
    return jsonify(users_schema.dump(users)), 200


@api_bp.route("/user/<int:user_id>", methods=["GET"])
@jwt_required()
def get_user(user_id: int):
    current_user_id, roles = get_current_auth()
    if "admin" not in roles and "auditor" not in roles and current_user_id != user_id:
        return error_response("not_found", f"User with id '{user_id}' not found", 404)

    user = db.session.get(UserModel, user_id)
    if not user:
        return error_response("not_found", f"User with id '{user_id}' not found", 404)
    return jsonify(user_schema.dump(user)), 200


@api_bp.route("/user/<int:user_id>/role", methods=["PATCH"])
@roles_required("admin")
def update_user_role(user_id: int):
    payload = request.get_json(silent=True) or {}
    try:
        data = cast(dict[str, Any], user_role_schema.load(payload))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    user = db.session.get(UserModel, user_id)
    if not user:
        return error_response("not_found", f"User with id '{user_id}' not found", 404)

    user.role = data["role"]
    db.session.commit()
    return jsonify(user_schema.dump(user)), 200


@api_bp.route("/user/<int:user_id>", methods=["DELETE"])
@roles_required("admin")
def delete_user(user_id: int):
    user = db.session.get(UserModel, user_id)
    if not user:
        return error_response("not_found", f"User with id '{user_id}' not found", 404)
    db.session.delete(user)
    db.session.commit()
    return "", 204