import os

import pytest
from flask_jwt_extended import create_access_token

# Задаємо дефолтні змінні для локального запуску pytest, якщо вони не передані ззовні
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-for-pytest")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg2://postgres:mysecretpassword@localhost:5432/expenses_db",
)

from app import create_app
from app.auth import hash_password
from app.extensions import db
from app.models import UserModel


@pytest.fixture()
def app():
    app = create_app()
    app.config.update({"TESTING": True})

    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def users(app):
    """Створює трьох тестових користувачів: user, auditor, admin."""
    with app.app_context():
        regular_user = UserModel(
            name="regular_user",
            password_hash=hash_password("password123"),
            role="user",
        )
        other_user = UserModel(
            name="other_user",
            password_hash=hash_password("password123"),
            role="user",
        )
        auditor_user = UserModel(
            name="auditor_user",
            password_hash=hash_password("password123"),
            role="auditor",
        )
        admin_user = UserModel(
            name="admin_user",
            password_hash=hash_password("password123"),
            role="admin",
        )
        db.session.add_all([regular_user, other_user, auditor_user, admin_user])
        db.session.commit()

        return {
            "user": {"id": regular_user.id, "name": regular_user.name},
            "other_user": {"id": other_user.id, "name": other_user.name},
            "auditor": {"id": auditor_user.id, "name": auditor_user.name},
            "admin": {"id": admin_user.id, "name": admin_user.name},
        }


def _make_auth_header(app, user_id: int, role: str) -> dict[str, str]:
    with app.app_context():
        token = create_access_token(
            identity=str(user_id),
            additional_claims={"roles": [role]},
        )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def user_jwt_header(app, users):
    return _make_auth_header(app, users["user"]["id"], "user")


@pytest.fixture()
def other_user_jwt_header(app, users):
    return _make_auth_header(app, users["other_user"]["id"], "user")


@pytest.fixture()
def auditor_jwt_header(app, users):
    return _make_auth_header(app, users["auditor"]["id"], "auditor")


@pytest.fixture()
def admin_jwt_header(app, users):
    return _make_auth_header(app, users["admin"]["id"], "admin")