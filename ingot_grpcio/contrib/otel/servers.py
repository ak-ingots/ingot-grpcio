"""The servers telling the duration of each call."""

__all__ = ("BaseGrpcOTelServer", "GrpcOTelServer", "GrpcOTelServersUnit")

import typing as t

from ingot_otel import OTelHistogramSlot
from ingots.puer import Slot
from opentelemetry.semconv.metrics.rpc_metrics import RPC_SERVER_CALL_DURATION

from ingot_grpcio.grpc.servers import (
    BaseGrpcServer,
    DefaultGrpcServer,
    GrpcServersUnit,
)

from .attrs import GrpcCallOTelAttrs
from .interceptor import ServerGrpcDurationInterceptor
from .settings import GrpcOTelConfigs

if t.TYPE_CHECKING:
    from collections.abc import Iterator

    from grpc import aio


class BaseGrpcOTelServer(BaseGrpcServer):
    """
    A server of :class:`GrpcOTelServersUnit` telling it the duration of each
    call of its services, one of a method it does not have left out: before
    the server it extends, ``class AppAdminServer(BaseGrpcOTelServer,
    AdminServer)``.
    """

    parent: "GrpcOTelServersUnit"

    @t.override
    def _iter_interceptors(self) -> "Iterator[aio.ServerInterceptor]":
        # outside the interceptor of the errors: the code is known after it
        yield ServerGrpcDurationInterceptor(self.parent.mt_call_duration)
        yield from super()._iter_interceptors()


class GrpcOTelServer(BaseGrpcOTelServer, DefaultGrpcServer):
    """
    The default server telling the duration of each call:
    ``class AppGrpcServer(AppGrpcBinding, GrpcOTelServer)``.
    """


class GrpcOTelServersUnit(GrpcServersUnit):
    """
    The servers with the duration of their calls, one metric for them all.
    The project joins ``OTelProject``, its configs :class:`GrpcOTelConfigs`.
    """

    mt_call_duration = OTelHistogramSlot(
        RPC_SERVER_CALL_DURATION,
        GrpcCallOTelAttrs,
        buckets=GrpcOTelConfigs.GRPC_OTEL_DURATION_BUCKETS,
        unit="s",
        description="Duration of server calls.",
    )

    default = Slot(GrpcOTelServer)
