import logging
import os
import time
from collections.abc import Sequence
from typing import Any, NamedTuple

import grpc
from flask import request as flask_request

from . import auth_pb2, auth_pb2_grpc
from .metrics import grpc_auth_checks_counter, grpc_auth_duration_histogram

logger = logging.getLogger(__name__)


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
    start_time = time.perf_counter()
    status = "success"

    try:
        logger.info("Calling user_service via gRPC ValidateUser for user_id=%s", user_id)
        with grpc.insecure_channel(host) as base_channel:
            channel = grpc.intercept_channel(base_channel, AuthClientInterceptor())
            stub = auth_pb2_grpc.AuthServiceStub(channel)
            response = stub.ValidateUser(
                auth_pb2.ValidateUserRequest(user_id=user_id),
                timeout=5.0,
            )
            return response.is_valid, response.exists, list(response.roles)
    except grpc.RpcError as err:
        status = f"error_{err.code().name.lower()}"
        logger.error("gRPC ValidateUser failed for user_id=%s: %s", user_id, err.details())
        raise
    finally:
        duration = time.perf_counter() - start_time
        grpc_auth_checks_counter.add(1, {"status": status})
        grpc_auth_duration_histogram.record(duration, {"status": status})