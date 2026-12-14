from typing import Any, cast

import grpc
from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required
from marshmallow import ValidationError
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from .auth import get_current_auth
from .extensions import db
from .grpc_client import validate_user_via_grpc
from .models import CategoryModel, RecordModel
from .schemas import CategorySchema, RecordSchema

rpc_bp = Blueprint("rpc", __name__)

category_schema = CategorySchema()
categories_schema = CategorySchema(many=True)
record_schema = RecordSchema()
records_schema = RecordSchema(many=True)

# Стандартні коди помилок JSON-RPC 2.0
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
# Кастомні помилки бізнес-логіки / авторизації (-32000..-32099)
FORBIDDEN_ERROR = -32003
NOT_FOUND_ERROR = -32004
CONFLICT_ERROR = -32009


class RpcAppError(Exception):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def _jsonrpc_error(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "error": err, "id": req_id}


def _jsonrpc_result(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "result": result, "id": req_id}


def _verify_user_grpc(user_id: int) -> None:
    try:
        is_valid, exists, _ = validate_user_via_grpc(user_id)
    except grpc.RpcError as err:
        if err.code() in (grpc.StatusCode.UNAUTHENTICATED, grpc.StatusCode.PERMISSION_DENIED):
            raise RpcAppError(FORBIDDEN_ERROR, err.details() or "Access denied")
        raise RpcAppError(INTERNAL_ERROR, f"User service unavailable: {err.details()}")

    if not is_valid or not exists:
        raise RpcAppError(NOT_FOUND_ERROR, f"User with id '{user_id}' not found")


# RPC-методи

def _rpc_get_records(params: dict[str, Any]) -> list[dict[str, Any]]:
    current_user_id, roles = get_current_auth()
    is_privileged = "admin" in roles or "auditor" in roles

    user_id_filter = params.get("user_id")
    category_id_filter = params.get("category_id")

    if user_id_filter is not None and not isinstance(user_id_filter, int):
        raise RpcAppError(INVALID_PARAMS, "Parameter 'user_id' must be an integer")
    if category_id_filter is not None and not isinstance(category_id_filter, int):
        raise RpcAppError(INVALID_PARAMS, "Parameter 'category_id' must be an integer")

    if not is_privileged:
        if user_id_filter is not None and user_id_filter != current_user_id:
            raise RpcAppError(FORBIDDEN_ERROR, "Access denied to another user's records")
        user_id_filter = current_user_id

    query = RecordModel.query
    if user_id_filter is not None:
        query = query.filter_by(user_id=user_id_filter)
    if category_id_filter is not None:
        query = query.filter_by(category_id=category_id_filter)

    return cast(list[dict[str, Any]], records_schema.dump(query.all()))


def _rpc_create_record(params: dict[str, Any]) -> dict[str, Any]:
    current_user_id, roles = get_current_auth()
    payload = dict(params)
    payload.setdefault("user_id", current_user_id)

    try:
        data = cast(dict[str, Any], record_schema.load(payload))
    except ValidationError as err:
        raise RpcAppError(INVALID_PARAMS, "Validation error", err.messages)

    target_user_id = int(data["user_id"])
    if "admin" not in roles and target_user_id != current_user_id:
        raise RpcAppError(FORBIDDEN_ERROR, "You can only create records for yourself")

    _verify_user_grpc(target_user_id)

    category = db.session.get(CategoryModel, data["category_id"])
    if not category:
        raise RpcAppError(NOT_FOUND_ERROR, f"Category with id '{data['category_id']}' not found")

    if category.user_id is not None and category.user_id != target_user_id:
        raise RpcAppError(FORBIDDEN_ERROR, "Cannot use another user's personal category")

    new_record = RecordModel(
        user_id=target_user_id,
        category_id=data["category_id"],
        amount=data["amount"],
    )
    db.session.add(new_record)
    db.session.commit()
    return cast(dict[str, Any], record_schema.dump(new_record))


def _rpc_delete_record(params: dict[str, Any]) -> dict[str, Any]:
    record_id = params.get("record_id")
    if not isinstance(record_id, int):
        raise RpcAppError(INVALID_PARAMS, "Parameter 'record_id' (integer) is required")

    record = db.session.get(RecordModel, record_id)
    if not record:
        raise RpcAppError(NOT_FOUND_ERROR, f"Record with id '{record_id}' not found")

    current_user_id, roles = get_current_auth()
    if "admin" not in roles and record.user_id != current_user_id:
        raise RpcAppError(NOT_FOUND_ERROR, f"Record with id '{record_id}' not found")

    db.session.delete(record)
    db.session.commit()
    return {"deleted": True, "id": record_id}


def _rpc_get_categories(params: dict[str, Any]) -> list[dict[str, Any]]:
    current_user_id, roles = get_current_auth()
    is_privileged = "admin" in roles or "auditor" in roles
    requested_user_id = params.get("user_id")

    if requested_user_id is not None and not isinstance(requested_user_id, int):
        raise RpcAppError(INVALID_PARAMS, "Parameter 'user_id' must be an integer")

    if not is_privileged:
        if requested_user_id is not None and requested_user_id != current_user_id:
            raise RpcAppError(FORBIDDEN_ERROR, "Access denied to another user's categories")
        target_user_id: int | None = current_user_id
    elif requested_user_id is not None:
        _verify_user_grpc(requested_user_id)
        target_user_id = requested_user_id
    else:
        target_user_id = None

    if target_user_id is not None:
        categories = CategoryModel.query.filter(
            or_(CategoryModel.user_id.is_(None), CategoryModel.user_id == target_user_id)
        ).all()
    else:
        categories = CategoryModel.query.all()

    return cast(list[dict[str, Any]], categories_schema.dump(categories))


def _rpc_create_category(params: dict[str, Any]) -> dict[str, Any]:
    try:
        data = cast(dict[str, Any], category_schema.load(params))
    except ValidationError as err:
        raise RpcAppError(INVALID_PARAMS, "Validation error", err.messages)

    current_user_id, roles = get_current_auth()
    is_admin = "admin" in roles

    # Якщо передано user_id=None явно — це запит на глобальну категорію (тільки для admin)
    if "user_id" in params and params["user_id"] is None:
        if not is_admin:
            raise RpcAppError(FORBIDDEN_ERROR, "Only admin can create global categories")
        target_user_id: int | None = None
    else:
        raw_target = data.get("user_id") if data.get("user_id") is not None else current_user_id
        if raw_target is None:
            raise RpcAppError(INVALID_PARAMS, "Parameter 'user_id' is required")
        target_user_id = int(raw_target)
        if not is_admin and target_user_id != current_user_id:
            raise RpcAppError(FORBIDDEN_ERROR, "You can only create personal categories for yourself")
        _verify_user_grpc(target_user_id)
        target_user_id = int(raw_target)
        if not is_admin and target_user_id != current_user_id:
            raise RpcAppError(FORBIDDEN_ERROR, "You can only create personal categories for yourself")
        _verify_user_grpc(target_user_id)

    category_name = data["name"].strip()
    existing = CategoryModel.query.filter(
        CategoryModel.name == category_name,
        or_(CategoryModel.user_id.is_(None), CategoryModel.user_id == target_user_id)
        if target_user_id is not None
        else CategoryModel.user_id.is_(None),
    ).first()
    if existing:
        raise RpcAppError(CONFLICT_ERROR, f"Category '{category_name}' already exists")

    new_category = CategoryModel(name=category_name, user_id=target_user_id)
    try:
        db.session.add(new_category)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise RpcAppError(CONFLICT_ERROR, f"Category '{category_name}' already exists")

    return cast(dict[str, Any], category_schema.dump(new_category))


RPC_METHODS = {
    "get_records": _rpc_get_records,
    "create_record": _rpc_create_record,
    "delete_record": _rpc_delete_record,
    "get_categories": _rpc_get_categories,
    "create_category": _rpc_create_category,
}


def _process_single_rpc(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return _jsonrpc_error(None, INVALID_REQUEST, "Invalid Request: expected JSON object")

    req_id = item.get("id")
    is_notification = "id" not in item

    if item.get("jsonrpc") != "2.0":
        return _jsonrpc_error(req_id, INVALID_REQUEST, "Invalid Request: 'jsonrpc' must be '2.0'")

    method = item.get("method")
    if not isinstance(method, str) or not method:
        return _jsonrpc_error(req_id, INVALID_REQUEST, "Invalid Request: 'method' must be a string")

    params = item.get("params", {})
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _jsonrpc_error(req_id, INVALID_PARAMS, "Invalid params: expected named object")

    handler = RPC_METHODS.get(method)
    if not handler:
        return None if is_notification else _jsonrpc_error(req_id, METHOD_NOT_FOUND, f"Method '{method}' not found")

    try:
        result = handler(params)
        return None if is_notification else _jsonrpc_result(req_id, result)
    except RpcAppError as err:
        return None if is_notification else _jsonrpc_error(req_id, err.code, err.message, err.data)
    except Exception as exc:  # noqa: BLE001
        db.session.rollback()
        return None if is_notification else _jsonrpc_error(req_id, INTERNAL_ERROR, f"Internal error: {exc}")


@rpc_bp.route("/rpc", methods=["POST"])
@jwt_required()
def handle_rpc():
    payload = request.get_json(silent=True)
    if payload is None:
        return jsonify(_jsonrpc_error(None, PARSE_ERROR, "Parse error: invalid JSON")), 200

    # Batch-запит (масив викликів)
    if isinstance(payload, list):
        if not payload:
            return jsonify(_jsonrpc_error(None, INVALID_REQUEST, "Invalid Request: empty batch")), 200

        responses = []
        for item in payload:
            res = _process_single_rpc(item)
            if res is not None:
                responses.append(res)

        if not responses:
            return "", 204
        return jsonify(responses), 200

    # Single-запит
    response = _process_single_rpc(payload)
    if response is None:
        return "", 204
    return jsonify(response), 200