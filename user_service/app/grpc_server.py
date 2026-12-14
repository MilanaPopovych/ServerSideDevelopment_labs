import logging
import os
from concurrent import futures

import grpc
from flask_jwt_extended import decode_token
from jwt import PyJWTError

from app.extensions import db
from app.interceptors import RBACServerInterceptor
from app.models import UserModel

from . import auth_pb2, auth_pb2_grpc

logger = logging.getLogger(__name__)


class AuthServicer(auth_pb2_grpc.AuthServiceServicer):
    def __init__(self, flask_app):
        self.flask_app = flask_app

    def ValidateUser(self, request, context):
        metadata = dict(context.invocation_metadata())
        raw_auth = metadata.get("authorization", "")
        auth_header = raw_auth.decode("utf-8") if isinstance(raw_auth, bytes) else raw_auth

        if not auth_header.startswith("Bearer "):
            logger.warning("gRPC ValidateUser failed: missing or invalid Bearer token")
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "Missing or invalid Bearer token")
            return auth_pb2.ValidateUserResponse()

        token = auth_header.split(" ", 1)[1].strip()
        try:
            with self.flask_app.app_context():
                decoded = decode_token(token)
            token_user_id = int(decoded["sub"])
            token_roles = decoded.get("roles", [])
        except (PyJWTError, KeyError, ValueError):
            logger.warning("gRPC ValidateUser failed: invalid or expired JWT token")
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "Invalid or expired JWT token")
            return auth_pb2.ValidateUserResponse()

        target_user_id = request.user_id if request.user_id > 0 else token_user_id

        with self.flask_app.app_context():
            user = db.session.get(UserModel, target_user_id)
            if not user:
                logger.info("gRPC ValidateUser: user_id=%s not found", target_user_id)
                return auth_pb2.ValidateUserResponse(
                    is_valid=True,
                    exists=False,
                    user_id=target_user_id,
                    roles=[],
                )

            logger.info("gRPC ValidateUser succeeded for user_id=%s", user.id)
            return auth_pb2.ValidateUserResponse(
                is_valid=True,
                exists=True,
                user_id=user.id,
                roles=token_roles or [user.role],
            )


def start_grpc_server(flask_app):
    port = os.getenv("GRPC_PORT", "50051")
    interceptor = RBACServerInterceptor(
        flask_app,
        method_roles_map={
            "/auth.AuthService/ValidateUser": ["user", "admin", "auditor"],
        },
    )
    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=10),
        interceptors=[interceptor],
    )
    auth_pb2_grpc.add_AuthServiceServicer_to_server(AuthServicer(flask_app), server)
    server.add_insecure_port(f"[::]:{port}")
    server.start()
    logger.info("User Service gRPC server started on port %s", port)
    return server