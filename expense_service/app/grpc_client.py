import os
from collections.abc import Sequence
from typing import Any, NamedTuple

import grpc
from flask import request as flask_request

from . import auth_pb2, auth_pb2_grpc


class _ClientCallDetails(NamedTuple):
    method: str
    timeout: float | None
    metadata: Sequence[tuple[str, str | bytes]] | None
    credentials: grpc.CallCredentials | None
    wait_for_ready: bool | None
    compression: grpc.Compression | None


class AuthClientInterceptor(grpc.UnaryUnaryClientInterceptor):
    """Додає заголовок Authorization з поточного HTTP-запиту у gRPC Metadata"""

    def intercept_unary_unary(
        self,
        continuation: Any,
        client_call_details: grpc.ClientCallDetails,
        request: Any,
    ) -> Any:
        metadata = list(client_call_details.metadata) if client_call_details.metadata else []
        auth_header = flask_request.headers.get("Authorization")
        if auth_header:
            metadata.append(("authorization", auth_header))

        new_details = _ClientCallDetails(
            method=client_call_details.method,
            timeout=client_call_details.timeout,
            metadata=metadata,
            credentials=client_call_details.credentials,
            wait_for_ready=client_call_details.wait_for_ready,
            compression=client_call_details.compression,
        )
        return continuation(new_details, request)


def validate_user_via_grpc(user_id: int) -> tuple[bool, bool, list[str]]:
    host = os.getenv("USER_SERVICE_GRPC_HOST", "user_service:50051")
    with grpc.insecure_channel(host) as base_channel:
        channel = grpc.intercept_channel(base_channel, AuthClientInterceptor())
        stub = auth_pb2_grpc.AuthServiceStub(channel)
        response = stub.ValidateUser(
            auth_pb2.ValidateUserRequest(user_id=user_id),
            timeout=5.0,
        )
        return response.is_valid, response.exists, list(response.roles)