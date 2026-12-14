import grpc
from flask_jwt_extended import decode_token
from jwt import PyJWTError


class RBACServerInterceptor(grpc.ServerInterceptor):
    def __init__(self, flask_app, method_roles_map: dict[str, list[str]]):
        self.flask_app = flask_app
        self.method_roles_map = method_roles_map

    def _validate_and_check_roles(self, auth_header: str, required_roles: list[str]) -> bool:
        if not auth_header.startswith("Bearer "):
            return False
        token = auth_header.split(" ", 1)[1].strip()
        try:
            with self.flask_app.app_context():
                decoded = decode_token(token)
            user_roles = decoded.get("roles", [])
            return any(role in user_roles for role in required_roles)
        except (PyJWTError, ValueError):
            return False

    def intercept_service(self, continuation, handler_call_details):
        method = handler_call_details.method
        required_roles = self.method_roles_map.get(method, [])

        if required_roles:
            metadata = dict(handler_call_details.invocation_metadata)
            raw_token = metadata.get("authorization", "")
            token = raw_token.decode("utf-8") if isinstance(raw_token, bytes) else raw_token

            if not token or not self._validate_and_check_roles(token, required_roles):
                def abort_handler(request, context):
                    context.abort(
                        grpc.StatusCode.PERMISSION_DENIED,
                        "Access denied by gRPC RBAC Interceptor",
                    )

                return grpc.unary_unary_rpc_method_handler(abort_handler)

        return continuation(handler_call_details)