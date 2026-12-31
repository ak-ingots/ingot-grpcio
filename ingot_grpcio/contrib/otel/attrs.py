"""The attributes of a call, of the semantic conventions of RPC."""

__all__ = ("GrpcCallOTelAttrs",)

import typing as t

from ingot_otel import OTelBounded

GrpcCallOTelAttrs = t.TypedDict(
    "GrpcCallOTelAttrs",
    {
        "rpc.system.name": t.Literal["grpc"],
        "rpc.method": OTelBounded[str],
        "rpc.response.status_code": OTelBounded[str],
        "error.type": t.NotRequired[OTelBounded[str]],
    },
)
