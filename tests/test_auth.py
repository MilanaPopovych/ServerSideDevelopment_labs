import pytest

from app.auth import hash_password, verify_password


# Модульні тести криптографії 
def test_password_hashing_argon2():
    raw = "SuperSecret123!"
    hashed = hash_password(raw)
    assert hashed != raw
    assert hashed.startswith("$argon2")
    assert verify_password(raw, hashed) is True
    assert verify_password("WrongPassword", hashed) is False


# Healthcheck та freeze_time (згідно з методичними вказівками)
def test_liveness_timestamp(client):
    response = client.get("/healthz/live")
    assert response.status_code == 200
    assert response.json["status"] == "alive"


@pytest.mark.freeze_time("2026-10-05 12:00:00")
def test_frozen_time_check(client):
    response = client.get("/healthz/live")
    assert response.status_code == 200
    assert response.json["timestamp"].startswith("2026-10-05T12:00:00")


# Реєстрація та JWT-аутентифікація
def test_register_and_login_flow(client):
    # 1. Реєстрація
    reg_res = client.post(
        "/register",
        json={"name": "milana", "password": "strongpassword"},
    )
    assert reg_res.status_code == 201
    assert reg_res.json["name"] == "milana"
    assert reg_res.json["role"] == "user"
    assert "password" not in reg_res.json
    assert "password_hash" not in reg_res.json

    # 2. Повторна реєстрація з тим самим ім'ям -> 409 Conflict
    dup_res = client.post(
        "/register",
        json={"name": "milana", "password": "strongpassword"},
    )
    assert dup_res.status_code == 409

    # 3. Успішний логін -> 200 + access_token
    login_res = client.post(
        "/login",
        json={"name": "milana", "password": "strongpassword"},
    )
    assert login_res.status_code == 200
    assert "access_token" in login_res.json

    # 4. Невірний пароль -> 401 Unauthorized
    bad_login = client.post(
        "/login",
        json={"name": "milana", "password": "wrongpassword"},
    )
    assert bad_login.status_code == 401


def test_unauthorized_access_without_token(client):
    response = client.get("/users")
    assert response.status_code == 401
    assert response.json["error"] == "unauthorized"


# Тести рольової моделі (RBAC) 
def test_rbac_forbidden_access(client, user_jwt_header):
    # Звичайний user намагається викликати admin-маршрут
    response = client.post(
        "/category/global",
        headers=user_jwt_header,
        json={"name": "Global"},
    )
    assert response.status_code == 403
    assert response.json["error"] == "forbidden"


def test_users_access_matrix(
    client,
    users,
    user_jwt_header,
    auditor_jwt_header,
    admin_jwt_header,
):
    user_id = users["user"]["id"]
    other_id = users["other_user"]["id"]

    # GET /users: user -> 403, auditor -> 200, admin -> 200
    assert client.get("/users", headers=user_jwt_header).status_code == 403
    assert client.get("/users", headers=auditor_jwt_header).status_code == 200
    assert client.get("/users", headers=admin_jwt_header).status_code == 200

    # GET /user/<id>: свій -> 200, чужий для user -> 404, для auditor -> 200
    assert client.get(f"/user/{user_id}", headers=user_jwt_header).status_code == 200
    assert client.get(f"/user/{other_id}", headers=user_jwt_header).status_code == 404
    assert client.get(f"/user/{other_id}", headers=auditor_jwt_header).status_code == 200

    # PATCH /user/<id>/role: auditor -> 403, admin -> 200
    assert (
        client.patch(
            f"/user/{other_id}/role",
            headers=auditor_jwt_header,
            json={"role": "auditor"},
        ).status_code
        == 403
    )
    role_res = client.patch(
        f"/user/{other_id}/role",
        headers=admin_jwt_header,
        json={"role": "auditor"},
    )
    assert role_res.status_code == 200
    assert role_res.json["role"] == "auditor"

    # DELETE /user/<id>: auditor -> 403, admin -> 204
    assert client.delete(f"/user/{other_id}", headers=auditor_jwt_header).status_code == 403
    assert client.delete(f"/user/{other_id}", headers=admin_jwt_header).status_code == 204


def test_categories_and_records_rbac_e2e(
    client,
    users,
    user_jwt_header,
    other_user_jwt_header,
    auditor_jwt_header,
    admin_jwt_header,
):
    user_id = users["user"]["id"]

    # Admin створює глобальну категорію -> 201
    cat_res = client.post(
        "/category/global",
        headers=admin_jwt_header,
        json={"name": "Food"},
    )
    assert cat_res.status_code == 201
    global_cat_id = cat_res.json["id"]

    # Auditor не може створювати витрати -> 403
    auditor_rec = client.post(
        "/record",
        headers=auditor_jwt_header,
        json={"user_id": user_id, "category_id": global_cat_id, "amount": 150.0},
    )
    assert auditor_rec.status_code == 403

    # User створює власну витрату -> 201
    rec_res = client.post(
        "/record",
        headers=user_jwt_header,
        json={"user_id": user_id, "category_id": global_cat_id, "amount": 250.5},
    )
    assert rec_res.status_code == 201
    record_id = rec_res.json["id"]

    # Інший user отримує 404 при спробі переглянути чи видалити чужу витрату
    assert client.get(f"/record/{record_id}", headers=other_user_jwt_header).status_code == 404
    assert client.delete(f"/record/{record_id}", headers=other_user_jwt_header).status_code == 404

    # Auditor може переглядати чужу витрату (200), але не може видалити (403)
    assert client.get(f"/record/{record_id}", headers=auditor_jwt_header).status_code == 200
    assert client.delete(f"/record/{record_id}", headers=auditor_jwt_header).status_code == 403

    # Admin може видалити витрату (204)
    assert client.delete(f"/record/{record_id}", headers=admin_jwt_header).status_code == 204