from datetime import UTC, datetime
from typing import Any, cast

from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy import or_, text
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.models import CategoryModel, RecordModel, UserModel
from app.schemas import (
    CategoryQuerySchema,
    CategorySchema,
    RecordFilterQuerySchema,
    RecordSchema,
    UserSchema,
)

api_bp = Blueprint("api", __name__)

user_schema = UserSchema()
users_schema = UserSchema(many=True)
category_schema = CategorySchema()
categories_schema = CategorySchema(many=True)
category_query_schema = CategoryQuerySchema()
record_schema = RecordSchema()
records_schema = RecordSchema(many=True)
record_filter_schema = RecordFilterQuerySchema()


def error_response(error_code: str, message: Any, status_code: int):
    return jsonify({"error": error_code, "message": message}), status_code


# Healthcheck API
@api_bp.route("/healthz/live", methods=["GET"])
def liveness_check():
    return jsonify({"status": "alive", "timestamp": datetime.now(UTC).isoformat()}), 200


@api_bp.route("/healthz/ready", methods=["GET"])
def readiness_check():
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify({
            "status": "ready",
            "database": "postgresql",
            "timestamp": datetime.now(UTC).isoformat(),
        }), 200
    except SQLAlchemyError as exc:
        return error_response("database_unavailable", str(exc), 503)

# User Endpoints
@api_bp.route("/users", methods=["GET"])
def get_users():
    users = UserModel.query.all()
    return jsonify(users_schema.dump(users)), 200


@api_bp.route("/user/<int:user_id>", methods=["GET"])
def get_user(user_id: int):
    user = db.session.get(UserModel, user_id)
    if not user:
        return error_response("not_found", f"User with id '{user_id}' not found", 404)
    return jsonify(user_schema.dump(user)), 200


@api_bp.route("/user", methods=["POST"])
def create_user():
    payload = request.get_json(silent=True) or {}
    try:
        data = cast(dict[str, Any], user_schema.load(payload))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    new_user = UserModel(name=data["name"].strip())
    db.session.add(new_user)
    db.session.commit()
    return jsonify(user_schema.dump(new_user)), 201


@api_bp.route("/user/<int:user_id>", methods=["DELETE"])
def delete_user(user_id: int):
    user = db.session.get(UserModel, user_id)
    if not user:
        return error_response("not_found", f"User with id '{user_id}' not found", 404)
    db.session.delete(user)
    db.session.commit()
    return "", 204


# Category Endpoints (Варіант 2: Глобальні та персональні категорії)
@api_bp.route("/category", methods=["GET"])
def get_categories():
    try:
        query_params = cast(dict[str, Any], category_query_schema.load(request.args))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    user_id = query_params.get("user_id")
    if user_id is not None:
        if not db.session.get(UserModel, user_id):
            return error_response("not_found", f"User with id '{user_id}' not found", 404)
        categories = CategoryModel.query.filter(
            or_(CategoryModel.user_id.is_(None), CategoryModel.user_id == user_id)
        ).all()
    else:
        categories = CategoryModel.query.filter(CategoryModel.user_id.is_(None)).all()

    return jsonify(categories_schema.dump(categories)), 200


@api_bp.route("/category", methods=["POST"])
def create_category():
    payload = request.get_json(silent=True) or {}
    try:
        data = cast(dict[str, Any], category_schema.load(payload))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    user_id = data.get("user_id")
    if user_id is not None and not db.session.get(UserModel, user_id):
        return error_response("not_found", f"User with id '{user_id}' not found", 404)

    new_category = CategoryModel(name=data["name"].strip(), user_id=user_id)
    db.session.add(new_category)
    db.session.commit()
    return jsonify(category_schema.dump(new_category)), 201


@api_bp.route("/category/<int:category_id>", methods=["DELETE"])
def delete_category(category_id: int):
    category = db.session.get(CategoryModel, category_id)
    if not category:
        return error_response("not_found", f"Category with id '{category_id}' not found", 404)
    db.session.delete(category)
    db.session.commit()
    return "", 204


# Record Endpoints
@api_bp.route("/record", methods=["POST"])
def create_record():
    payload = request.get_json(silent=True) or {}
    try:
        data = cast(dict[str, Any], record_schema.load(payload))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    user = db.session.get(UserModel, data["user_id"])
    if not user:
        return error_response("not_found", f"User with id '{data['user_id']}' not found", 404)

    category = db.session.get(CategoryModel, data["category_id"])
    if not category:
        return error_response(
            "not_found", f"Category with id '{data['category_id']}' not found", 404
        )

    if category.user_id is not None and category.user_id != user.id:
        return error_response(
            "forbidden_category",
            "This personal category belongs to another user",
            403,
        )

    new_record = RecordModel(
        user_id=user.id,
        category_id=category.id,
        amount=round(data["amount"], 2),
    )
    db.session.add(new_record)
    db.session.commit()
    return jsonify(record_schema.dump(new_record)), 201


@api_bp.route("/record/<int:record_id>", methods=["GET"])
def get_record(record_id: int):
    record = db.session.get(RecordModel, record_id)
    if not record:
        return error_response("not_found", f"Record with id '{record_id}' not found", 404)
    return jsonify(record_schema.dump(record)), 200


@api_bp.route("/record/<int:record_id>", methods=["DELETE"])
def delete_record(record_id: int):
    record = db.session.get(RecordModel, record_id)
    if not record:
        return error_response("not_found", f"Record with id '{record_id}' not found", 404)
    db.session.delete(record)
    db.session.commit()
    return "", 204


@api_bp.route("/record", methods=["GET"])
def get_records_filtered():
    try:
        filters = cast(dict[str, Any], record_filter_schema.load(request.args))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    query = RecordModel.query
    if filters.get("user_id") is not None:
        query = query.filter(RecordModel.user_id == filters["user_id"])
    if filters.get("category_id") is not None:
        query = query.filter(RecordModel.category_id == filters["category_id"])

    return jsonify(records_schema.dump(query.all())), 200