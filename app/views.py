from datetime import UTC, datetime
from typing import Any, cast

from flask import Blueprint, jsonify, request
from flask_jwt_extended import create_access_token, jwt_required
from marshmallow import ValidationError
from sqlalchemy import or_, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.auth import (
    get_current_auth,
    hash_password,
    roles_required,
    verify_password,
)
from app.extensions import db
from app.models import CategoryModel, RecordModel, UserModel
from app.schemas import (
    CategoryQuerySchema,
    CategorySchema,
    LoginSchema,
    RecordFilterQuerySchema,
    RecordSchema,
    UserRoleUpdateSchema,
    UserSchema,
)

api_bp = Blueprint("api", __name__)

user_schema = UserSchema()
users_schema = UserSchema(many=True)
login_schema = LoginSchema()
user_role_schema = UserRoleUpdateSchema()
category_schema = CategorySchema()
categories_schema = CategorySchema(many=True)
category_query_schema = CategoryQuerySchema()
record_schema = RecordSchema()
records_schema = RecordSchema(many=True)
record_filter_schema = RecordFilterQuerySchema()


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


# Category Endpoints
@api_bp.route("/category", methods=["GET"])
@jwt_required()
def get_categories():
    try:
        query_params = cast(dict[str, Any], category_query_schema.load(request.args))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    current_user_id, roles = get_current_auth()
    requested_user_id = query_params.get("user_id")

    if "admin" not in roles and "auditor" not in roles:
        if requested_user_id is not None and requested_user_id != current_user_id:
            return error_response(
                "not_found", f"User with id '{requested_user_id}' not found", 404
            )
        categories = CategoryModel.query.filter(
            or_(CategoryModel.user_id.is_(None), CategoryModel.user_id == current_user_id)
        ).all()
    elif requested_user_id is not None:
        if not db.session.get(UserModel, requested_user_id):
            return error_response(
                "not_found", f"User with id '{requested_user_id}' not found", 404
            )
        categories = CategoryModel.query.filter(
            or_(CategoryModel.user_id.is_(None), CategoryModel.user_id == requested_user_id)
        ).all()
    else:
        categories = CategoryModel.query.filter(CategoryModel.user_id.is_(None)).all()

    return jsonify(categories_schema.dump(categories)), 200


@api_bp.route("/category/global", methods=["POST"])
@roles_required("admin")
def create_global_category():
    payload = request.get_json(silent=True) or {}
    try:
        data = cast(dict[str, Any], category_schema.load(payload))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    new_category = CategoryModel(name=data["name"].strip(), user_id=None)
    db.session.add(new_category)
    db.session.commit()
    return jsonify(category_schema.dump(new_category)), 201


@api_bp.route("/category", methods=["POST"])
@roles_required("user", "admin")
def create_personal_category():
    payload = request.get_json(silent=True) or {}
    try:
        data = cast(dict[str, Any], category_schema.load(payload))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    current_user_id, roles = get_current_auth()
    target_user_id = data.get("user_id") if data.get("user_id") is not None else current_user_id

    if "admin" not in roles and target_user_id != current_user_id:
        return error_response(
            "not_found", f"User with id '{target_user_id}' not found", 404
        )

    if not db.session.get(UserModel, target_user_id):
        return error_response("not_found", f"User with id '{target_user_id}' not found", 404)

    new_category = CategoryModel(name=data["name"].strip(), user_id=target_user_id)
    db.session.add(new_category)
    db.session.commit()
    return jsonify(category_schema.dump(new_category)), 201


@api_bp.route("/category/<int:category_id>", methods=["DELETE"])
@roles_required("user", "admin")
def delete_category(category_id: int):
    category = db.session.get(CategoryModel, category_id)
    if not category:
        return error_response("not_found", f"Category with id '{category_id}' not found", 404)

    current_user_id, roles = get_current_auth()
    if "admin" not in roles:
        if category.user_id is None:
            return error_response(
                "forbidden", "Access denied: insufficient privileges", 403
            )
        if category.user_id != current_user_id:
            return error_response(
                "not_found", f"Category with id '{category_id}' not found", 404
            )

    db.session.delete(category)
    db.session.commit()
    return "", 204


# Record Endpoints
@api_bp.route("/record", methods=["POST"])
@roles_required("user", "admin")
def create_record():
    payload = request.get_json(silent=True) or {}
    try:
        data = cast(dict[str, Any], record_schema.load(payload))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    current_user_id, roles = get_current_auth()
    if "admin" not in roles and data["user_id"] != current_user_id:
        return error_response(
            "not_found", f"User with id '{data['user_id']}' not found", 404
        )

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
@jwt_required()
def get_record(record_id: int):
    record = db.session.get(RecordModel, record_id)
    if not record:
        return error_response("not_found", f"Record with id '{record_id}' not found", 404)

    current_user_id, roles = get_current_auth()
    if "admin" not in roles and "auditor" not in roles and record.user_id != current_user_id:
        return error_response("not_found", f"Record with id '{record_id}' not found", 404)

    return jsonify(record_schema.dump(record)), 200


@api_bp.route("/record/<int:record_id>", methods=["DELETE"])
@roles_required("user", "admin")
def delete_record(record_id: int):
    record = db.session.get(RecordModel, record_id)
    if not record:
        return error_response("not_found", f"Record with id '{record_id}' not found", 404)

    current_user_id, roles = get_current_auth()
    if "admin" not in roles and record.user_id != current_user_id:
        return error_response("not_found", f"Record with id '{record_id}' not found", 404)

    db.session.delete(record)
    db.session.commit()
    return "", 204


@api_bp.route("/record", methods=["GET"])
@jwt_required()
def get_records_filtered():
    try:
        filters = cast(dict[str, Any], record_filter_schema.load(request.args))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    current_user_id, roles = get_current_auth()
    query = RecordModel.query

    if "admin" not in roles and "auditor" not in roles:
        if filters.get("user_id") is not None and filters["user_id"] != current_user_id:
            return error_response(
                "not_found", f"User with id '{filters['user_id']}' not found", 404
            )
        query = query.filter(RecordModel.user_id == current_user_id)
    elif filters.get("user_id") is not None:
        query = query.filter(RecordModel.user_id == filters["user_id"])

    if filters.get("category_id") is not None:
        query = query.filter(RecordModel.category_id == filters["category_id"])

    return jsonify(records_schema.dump(query.all())), 200