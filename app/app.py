from datetime import UTC, datetime
from uuid import uuid4

from flask import Flask, jsonify, request

app = Flask(__name__)

users: dict[str, dict] = {}
categories: dict[str, dict] = {}
records: dict[str, dict] = {}

def error_response(error_code: str, message: str, status_code: int):
    return jsonify({"error": error_code, "message": message}), status_code

# Healthcheck API (1 ЛР)
@app.route("/healthz/live", methods=["GET"])
def liveness_check():
    """Перевірка життєздатності процесу застосунку (Liveness)"""
    return jsonify({
        "status": "alive",
        "timestamp": datetime.now(UTC).isoformat()
    }), 200

@app.route("/healthz/ready", methods=["GET"])
def readiness_check():
    """Перевірка готовності застосунку до обробки трафіку (Readiness)"""
    return jsonify({
        "status": "ready",
        "database": "in_memory",
        "timestamp": datetime.now(UTC).isoformat()
    }), 200

# User Endpoints
@app.route("/users", methods=["GET"])
def get_users():
    return jsonify(list(users.values())), 200

@app.route("/user/<string:user_id>", methods=["GET"])
def get_user(user_id: str):
    user = users.get(user_id)
    if not user:
        return error_response("not_found", f"User with id '{user_id}' not found", 404)
    return jsonify(user), 200

@app.route("/user", methods=["POST"])
def create_user():
    data = request.get_json(silent=True)
    if not data or not isinstance(data.get("name"), str) or not data["name"].strip():
        return error_response(
            "invalid_request", "Field 'name' is required and must be a non-empty string", 400
        )
    user_id = uuid4().hex
    new_user = {
        "id": user_id,
        "name": data["name"].strip(),
    }
    users[user_id] = new_user
    return jsonify(new_user), 201

@app.route("/user/<string:user_id>", methods=["DELETE"])
def delete_user(user_id: str):
    if user_id not in users:
        return error_response("not_found", f"User with id '{user_id}' not found", 404)
    del users[user_id]
    return "", 204

# Category Endpoints
@app.route("/category", methods=["GET"])
def get_categories():
    return jsonify(list(categories.values())), 200


@app.route("/category", methods=["POST"])
def create_category():
    data = request.get_json(silent=True)
    if not data or not isinstance(data.get("name"), str) or not data["name"].strip():
        return error_response(
            "invalid_request", "Field 'name' is required and must be a non-empty string", 400
        )

    category_id = uuid4().hex
    new_category = {
        "id": category_id,
        "name": data["name"].strip(),
    }
    categories[category_id] = new_category
    return jsonify(new_category), 201


@app.route("/category/<string:category_id>", methods=["DELETE"])
def delete_category(category_id: str):
    if category_id not in categories:
        return error_response("not_found", f"Category with id '{category_id}' not found", 404)
    del categories[category_id]
    return "", 204

# Record Endpoints

@app.route("/record", methods=["POST"])
def create_record():
    data = request.get_json(silent=True)
    if not data:
        return error_response("invalid_request", "Request body must be valid JSON", 400)

    user_id = data.get("user_id")
    category_id = data.get("category_id")
    amount = data.get("amount")

    if not user_id or not category_id or amount is None:
        return error_response(
            "invalid_request",
            "Fields 'user_id', 'category_id', and 'amount' are required",
            400,
        )

    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0:
        return error_response(
            "invalid_request", "Field 'amount' must be a positive number", 400
        )

    if user_id not in users:
        return error_response("not_found", f"User with id '{user_id}' not found", 404)

    if category_id not in categories:
        return error_response("not_found", f"Category with id '{category_id}' not found", 404)

    record_id = uuid4().hex
    new_record = {
        "id": record_id,
        "user_id": user_id,
        "category_id": category_id,
        "created_at": datetime.now(UTC).isoformat(),
        "amount": round(float(amount), 2),
    }
    records[record_id] = new_record
    return jsonify(new_record), 201


@app.route("/record/<string:record_id>", methods=["GET"])
def get_record(record_id: str):
    record = records.get(record_id)
    if not record:
        return error_response("not_found", f"Record with id '{record_id}' not found", 404)
    return jsonify(record), 200


@app.route("/record/<string:record_id>", methods=["DELETE"])
def delete_record(record_id: str):
    if record_id not in records:
        return error_response("not_found", f"Record with id '{record_id}' not found", 404)
    del records[record_id]
    return "", 204


@app.route("/record", methods=["GET"])
def get_records_filtered():
    user_id = request.args.get("user_id")
    category_id = request.args.get("category_id")

    if not user_id and not category_id:
        return error_response(
            "invalid_request",
            "At least one query parameter ('user_id' or 'category_id') is required for filtration",
            400,
        )

    filtered_records = [
        record
        for record in records.values()
        if (not user_id or record["user_id"] == user_id)
        and (not category_id or record["category_id"] == category_id)
    ]
    return jsonify(filtered_records), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)