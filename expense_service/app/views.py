import logging
from datetime import UTC, datetime
from typing import Any, cast

import grpc
from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required
from marshmallow import ValidationError
from sqlalchemy import or_, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from .auth import get_current_auth, roles_required
from .extensions import db
from .grpc_client import validate_user_via_grpc
from .metrics import expense_amount_histogram, expenses_created_counter
from .models import CategoryModel, RecordModel
from .schemas import (
    CategoryQuerySchema,
    CategorySchema,
    RecordFilterQuerySchema,
    RecordSchema,
)

logger = logging.getLogger(__name__)

api_bp = Blueprint("api", __name__)

category_schema = CategorySchema()
categories_schema = CategorySchema(many=True)
category_query_schema = CategoryQuerySchema()
record_schema = RecordSchema()
records_schema = RecordSchema(many=True)
record_query_schema = RecordFilterQuerySchema()


def error_response(error_code: str, message: Any, status_code: int):
    return jsonify({"error": error_code, "message": message}), status_code


def _check_user_via_grpc(user_id: int):
    try:
        is_valid, exists, _ = validate_user_via_grpc(user_id)
    except grpc.RpcError as err:
        if err.code() in (grpc.StatusCode.UNAUTHENTICATED, grpc.StatusCode.PERMISSION_DENIED):
            return error_response("forbidden", err.details(), 403)
        return error_response("service_unavailable", f"User service error: {err.details()}", 503)

    if not is_valid or not exists:
        return error_response("not_found", f"User with id '{user_id}' not found", 404)
    return None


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


# Category Endpoints
@api_bp.route("/category", methods=["GET"])
@jwt_required()
def get_categories():
    try:
        query_params = cast(dict[str, Any], category_query_schema.load(request.args))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    current_user_id, roles = get_current_auth()
    requested_user_id: int | None = query_params.get("user_id")
    is_privileged = "admin" in roles or "auditor" in roles

    if not is_privileged:
        if requested_user_id is not None and requested_user_id != current_user_id:
            return error_response("forbidden", "Access denied to another user's categories", 403)
        target_user_id: int | None = current_user_id
    elif requested_user_id is not None:
        grpc_error = _check_user_via_grpc(int(requested_user_id))
        if grpc_error is not None:
            return grpc_error
        target_user_id = int(requested_user_id)
    else:
        target_user_id = None

    if target_user_id is not None:
        categories = CategoryModel.query.filter(
            or_(
                CategoryModel.user_id.is_(None),
                CategoryModel.user_id == target_user_id,
            )
        ).all()
    else:
        categories = CategoryModel.query.all()

    return jsonify(categories_schema.dump(categories)), 200


@api_bp.route("/category", methods=["POST"])
@jwt_required()
def create_personal_category():
    payload = request.get_json(silent=True) or {}
    if payload.get("is_global"):
        return error_response(
            "forbidden",
            "Use POST /category/global with admin role to create global categories",
            403,
        )

    try:
        data = cast(dict[str, Any], category_schema.load(payload))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    current_user_id, roles = get_current_auth()
    is_admin = "admin" in roles
    raw_target_user_id = data.get("user_id") if data.get("user_id") is not None else current_user_id

    if raw_target_user_id is None:
        return error_response("validation_error", {"user_id": ["Field may not be null."]}, 400)

    target_user_id = int(raw_target_user_id)

    if not is_admin and target_user_id != current_user_id:
        return error_response("forbidden", "You can only create personal categories for yourself", 403)

    grpc_error = _check_user_via_grpc(target_user_id)
    if grpc_error is not None:
        return grpc_error

    category_name = data["name"].strip()
    existing = CategoryModel.query.filter(
        CategoryModel.name == category_name,
        or_(CategoryModel.user_id.is_(None), CategoryModel.user_id == target_user_id),
    ).first()
    if existing:
        return error_response("conflict", f"Category '{category_name}' already exists", 409)

    new_category = CategoryModel(
        name=category_name,
        user_id=target_user_id,
    )
    try:
        db.session.add(new_category)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error_response("conflict", f"Category '{category_name}' already exists", 409)

    return jsonify(category_schema.dump(new_category)), 201


@api_bp.route("/category/global", methods=["POST"])
@roles_required("admin")
def create_global_category():
    payload = request.get_json(silent=True) or {}
    payload["user_id"] = None

    try:
        data = cast(dict[str, Any], category_schema.load(payload))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    category_name = data["name"].strip()
    existing = CategoryModel.query.filter(
        CategoryModel.name == category_name,
        CategoryModel.user_id.is_(None),
    ).first()
    if existing:
        return error_response("conflict", f"Global category '{category_name}' already exists", 409)

    new_category = CategoryModel(
        name=category_name,
        user_id=None,
    )
    try:
        db.session.add(new_category)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error_response("conflict", f"Global category '{category_name}' already exists", 409)

    return jsonify(category_schema.dump(new_category)), 201


@api_bp.route("/category/<int:category_id>", methods=["DELETE"])
@jwt_required()
def delete_category(category_id: int):
    category = db.session.get(CategoryModel, category_id)
    if not category:
        return error_response("not_found", f"Category with id '{category_id}' not found", 404)

    current_user_id, roles = get_current_auth()
    is_admin = "admin" in roles

    if category.user_id is None:
        if not is_admin:
            return error_response("forbidden", "Only admin can delete global categories", 403)
    else:
        if not is_admin and category.user_id != current_user_id:
            return error_response("forbidden", "You can only delete your own categories", 403)

    db.session.delete(category)
    db.session.commit()
    return "", 204


# Record Endpoints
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
@jwt_required()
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


@api_bp.route("/record", methods=["POST"])
@jwt_required()
def create_record():
    payload = request.get_json(silent=True) or {}
    try:
        data = cast(dict[str, Any], record_schema.load(payload))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    current_user_id, roles = get_current_auth()
    target_user_id = int(data["user_id"])

    if "admin" not in roles and target_user_id != current_user_id:
        return error_response("forbidden", "You can only create records for yourself", 403)

    grpc_error = _check_user_via_grpc(target_user_id)
    if grpc_error is not None:
        return grpc_error

    category = db.session.get(CategoryModel, data["category_id"])
    if not category:
        return error_response(
            "not_found",
            f"Category with id '{data['category_id']}' not found",
            404,
        )

    if category.user_id is not None and category.user_id != target_user_id:
        return error_response(
            "forbidden",
            "Cannot use a personal category belonging to another user",
            403,
        )

    new_record = RecordModel(
        user_id=target_user_id,
        category_id=data["category_id"],
        amount=data["amount"],
    )
    db.session.add(new_record)
    db.session.commit()
    db.session.add(new_record)
    db.session.commit()

    expenses_created_counter.add(1, {"category_name": category.name})
    expense_amount_histogram.record(float(new_record.amount), {"category_name": category.name})
    logger.info(
        "Created expense record id=%s for user_id=%s category=%s amount=%s",
        new_record.id,
        target_user_id,
        category.name,
        new_record.amount,
    )

    return jsonify(record_schema.dump(new_record)), 201

    # Фіксуємо бізнес-метрики та структурований лог
    expenses_created_counter.add(1, {"category_name": category.name})
    expense_amount_histogram.record(float(new_record.amount), {"category_name": category.name})
    logger.info(
        "Created expense record id=%s for user_id=%s category=%s amount=%s",
        new_record.id,
        target_user_id,
        category.name,
        new_record.amount,
    )

    return jsonify(record_schema.dump(new_record)), 201


@api_bp.route("/record", methods=["GET"])
@jwt_required()
def get_records():
    try:
        query_params = cast(dict[str, Any], record_query_schema.load(request.args))
    except ValidationError as err:
        return error_response("validation_error", err.messages, 400)

    current_user_id, roles = get_current_auth()
    is_privileged = "admin" in roles or "auditor" in roles

    user_id_filter: int | None = query_params.get("user_id")
    category_id_filter: int | None = query_params.get("category_id")

    if not is_privileged:
        if user_id_filter is not None and user_id_filter != current_user_id:
            return error_response("forbidden", "Access denied to another user's records", 403)
        user_id_filter = current_user_id

    query = RecordModel.query
    if user_id_filter is not None:
        query = query.filter_by(user_id=user_id_filter)
    if category_id_filter is not None:
        query = query.filter_by(category_id=category_id_filter)

    records = query.all()
    return jsonify(records_schema.dump(records)), 200