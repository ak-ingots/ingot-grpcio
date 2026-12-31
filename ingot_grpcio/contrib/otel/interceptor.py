"""The interceptor telling the duration of each call of a server."""

__all__ = ("ServerGrpcDurationInterceptor",)

import asyncio
import inspect
import time
import typing as t

import grpc
from grpc import aio
from opentelemetry.semconv.attributes.error_attributes import ERROR_TYPE
from opentelemetry.semconv.attributes.rpc_attributes import RPC_METHOD, RPC_SYSTEM_NAME

if t.TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

    from ingot_otel.metrics import OTelHistogram

    from .attrs import GrpcCallOTelAttrs

type _Behavior = Callable[..., t.Any]
type _Context = aio.ServicerContext[t.Any, t.Any]

# not stable in the conventions yet, so of their package in incubation alone
_RPC_RESPONSE_STATUS_CODE: t.Final = "rpc.response.status_code"

# the codes the conventions take for a fault of the server, not of the client
_FAULTS: t.Final = frozenset(
    {
        grpc.StatusCode.UNKNOWN,
        grpc.StatusCode.DEADLINE_EXCEEDED,
        grpc.StatusCode.UNIMPLEMENTED,
        grpc.StatusCode.INTERNAL,
        grpc.StatusCode.UNAVAILABLE,
        grpc.StatusCode.DATA_LOSS,
    }
)

# grpcio takes the number of a code as well
_CODES: t.Final = {code.value[0]: code for code in grpc.StatusCode}

# The deadline of the client is the first to pass: its timeout is rounded up on
# its way, by a hundredth, and starts here as the call arrives, seconds.
_DEADLINE_ROUNDING: t.Final = 0.02
_DEADLINE_LATENCY: t.Final = 0.01


class ServerGrpcDurationInterceptor(aio.ServerInterceptor):
    """
    Tells ``duration`` the seconds of each call, of every kind of RPC, a
    stream from its start to its end, by the code it is answered with.
    """

    def __init__(self, duration: "OTelHistogram[GrpcCallOTelAttrs]") -> None:
        self._duration = duration

    @t.override
    async def intercept_service[Request, Response](
        self,
        continuation: "Callable[[grpc.HandlerCallDetails], Awaitable[grpc.RpcMethodHandler[Request, Response] | None]]",  # noqa: E501
        handler_call_details: grpc.HandlerCallDetails,
    ) -> "grpc.RpcMethodHandler[Request, Response] | None":
        handler = await continuation(handler_call_details)
        if handler is None:
            return None  # an unknown method, its name of the client's making
        kind = "_".join(
            "stream" if streaming else "unary"
            for streaming in (handler.request_streaming, handler.response_streaming)
        )
        method = handler_call_details.method.removeprefix("/")
        build = getattr(grpc, f"{kind}_rpc_method_handler")
        return t.cast(
            "grpc.RpcMethodHandler[Request, Response]",
            build(
                self._wrap(getattr(handler, kind), method),
                request_deserializer=handler.request_deserializer,
                response_serializer=handler.response_serializer,
            ),
        )

    def _wrap(self, behavior: "_Behavior", method: str) -> "_Behavior":
        if inspect.isasyncgenfunction(behavior):

            async def stream(
                request: t.Any, context: _Context
            ) -> "AsyncIterator[t.Any]":
                tell = self._start(method, context)
                try:
                    async for response in behavior(request, context):
                        yield response
                except BaseException as error:
                    tell(error)
                    raise
                tell(None)

            return stream

        async def call(request: t.Any, context: _Context) -> t.Any:
            tell = self._start(method, context)
            try:
                response = await behavior(request, context)
            except BaseException as error:
                tell(error)
                raise
            tell(None)
            return response

        return call

    def _start(
        self, method: str, context: _Context
    ) -> "Callable[[BaseException | None], None]":
        started = time.perf_counter()
        timeout = context.time_remaining()

        def tell(error: BaseException | None) -> None:
            code = _get_code(context, timeout, error)
            attrs: "GrpcCallOTelAttrs" = {
                RPC_SYSTEM_NAME: "grpc",
                RPC_METHOD: method,
                _RPC_RESPONSE_STATUS_CODE: code.name,
            }
            if code in _FAULTS:
                attrs[ERROR_TYPE] = code.name
            self._duration.record(time.perf_counter() - started, attrs)

        return tell


def _get_code(
    context: _Context, timeout: float | None, error: BaseException | None
) -> grpc.StatusCode:
    # a stream stopped as it sends is closed, not cancelled
    if isinstance(error, (asyncio.CancelledError, GeneratorExit)):
        # grpcio stops a call out of its deadline as one the client cancelled
        left = context.time_remaining()
        if timeout is not None and left is not None:
            if left <= max(_DEADLINE_ROUNDING * timeout, _DEADLINE_LATENCY):
                return grpc.StatusCode.DEADLINE_EXCEEDED
        return grpc.StatusCode.CANCELLED
    code: grpc.StatusCode | int | None = context.code()
    if not code:  # none was set
        return grpc.StatusCode.OK if error is None else grpc.StatusCode.UNKNOWN
    if isinstance(code, grpc.StatusCode):
        return code
    return _CODES.get(code, grpc.StatusCode.UNKNOWN)
