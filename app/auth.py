from functools import wraps

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from flask import jsonify
from flask_jwt_extended import get_jwt, get_jwt_identity, jwt_required

ph = PasswordHasher()


def hash_password(password: str) -> str:
    """Генерує стійкий Argon2id хеш пароля"""
    return ph.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    """Перевіряє пароль проти Argon2 хешу"""
    try:
        return ph.verify(hashed, password)
    except VerifyMismatchError:
        return False


def roles_required(*required_roles: str):
    """Декоратор перевірки ролей доступу (RBAC)"""

    def decorator(fn):
        @wraps(fn)
        @jwt_required()
        def wrapper(*args, **kwargs):
            claims = get_jwt()
            user_roles = claims.get("roles", [])
            if not any(role in user_roles for role in required_roles):
                return jsonify(
                    {
                        "error": "forbidden",
                        "message": "Access denied: insufficient privileges",
                    }
                ), 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def get_current_auth() -> tuple[int, list[str]]:
    """Повертає (user_id, roles) поточного аутентифікованого користувача з JWT"""
    user_id = int(get_jwt_identity())
    roles = get_jwt().get("roles", [])
    return user_id, roles