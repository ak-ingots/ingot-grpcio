"""The policy of an operation refused to its caller."""

__all__ = ("PermissionsGrpcErrorPolicy",)

import typing as t

import grpc
from ingots.defaults.operations import OperationPermissionsError

from .static import BaseStaticGrpcErrorPolicy


class PermissionsGrpcErrorPolicy(BaseStaticGrpcErrorPolicy):
    """
    The ``OperationPermissionsError`` of ingots: ``PERMISSION_DENIED``, with a
    message that names neither the caller nor the permissions it lacks.
    """

    EXCEPTION = OperationPermissionsError
    CODE = grpc.StatusCode.PERMISSION_DENIED
    DOMAIN = "ingot_grpcio"
    REASON = "PERMISSION_DENIED"

    @t.override
    def _get_message(self, error: Exception) -> str:
        return "permission denied"
