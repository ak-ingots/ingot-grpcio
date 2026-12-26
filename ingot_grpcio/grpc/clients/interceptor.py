"""The interceptor decoding the failed calls of a client."""

__all__ = ("ClientGrpcErrorsInterceptor",)

import typing as t

import grpc
from grpc import aio

if t.TYPE_CHECKING:
    from collections.abc import (
        AsyncIterable,
        AsyncIterator,
        Awaitable,
        Callable,
        Generator,
        Iterable,
    )

    from ingot_grpcio.grpc.errors import ClientGrpcErrorHandler, GrpcError

Requests: t.TypeAlias = "AsyncIterable[t.Any] | Iterable[t.Any]"


class ClientGrpcErrorsInterceptor(
    aio.UnaryUnaryClientInterceptor,
    aio.UnaryStreamClientInterceptor,
    aio.StreamUnaryClientInterceptor,
    aio.StreamStreamClientInterceptor,
):
    """
    Raises a failed call as the :class:`~ingot_grpcio.grpc.errors.GrpcError`
    the client handler of the errors decodes, the ``AioRpcError`` of grpcio
    as its cause: every kind of RPC, at the ``await`` of a unary response or
    at the failing read of a stream. The call stays a call: its metadata,
    code and ``cancel()`` are there, and so is ``write()`` of a stream.
    """

    def __init__(self, handler: "ClientGrpcErrorHandler") -> None:
        self._handler = handler

    @t.override
    async def intercept_unary_unary(
        self,
        continuation: "Callable[[aio.ClientCallDetails, t.Any], Awaitable[aio.UnaryUnaryCall[t.Any, t.Any]]]",  # noqa: E501
        client_call_details: aio.ClientCallDetails,
        request: t.Any,
    ) -> "aio.UnaryUnaryCall[t.Any, t.Any]":
        call: t.Any
        try:
            call = await continuation(client_call_details, request)
        except aio.AioRpcError as error:
            call = FailedCall(error)  # awaited by an interceptor after this one
        return DecodedUnaryUnaryCall(call, self._build_decode(client_call_details))

    @t.override
    async def intercept_unary_stream(
        self,
        continuation: "Callable[[aio.ClientCallDetails, t.Any], Awaitable[aio.UnaryStreamCall[t.Any, t.Any]]]",  # noqa: E501
        client_call_details: aio.ClientCallDetails,
        request: t.Any,
    ) -> "AsyncIterator[t.Any]":
        call = await self._start(
            continuation(client_call_details, request), client_call_details
        )
        return self._iter(call, client_call_details)

    @t.override
    async def intercept_stream_unary(
        self,
        continuation: "Callable[[aio.ClientCallDetails, Requests], Awaitable[aio.StreamUnaryCall[t.Any, t.Any]]]",  # noqa: E501
        client_call_details: aio.ClientCallDetails,
        request_iterator: Requests,
    ) -> "aio.StreamUnaryCall[t.Any, t.Any]":
        call: t.Any
        try:
            call = await continuation(client_call_details, request_iterator)
        except aio.AioRpcError as error:
            call = FailedCall(error)  # awaited by an interceptor after this one
        return DecodedStreamUnaryCall(call, self._build_decode(client_call_details))

    @t.override
    async def intercept_stream_stream(
        self,
        continuation: "Callable[[aio.ClientCallDetails, Requests], Awaitable[aio.StreamStreamCall[t.Any, t.Any]]]",  # noqa: E501
        client_call_details: aio.ClientCallDetails,
        request_iterator: Requests,
    ) -> "AsyncIterator[t.Any]":
        call = await self._start(
            continuation(client_call_details, request_iterator), client_call_details
        )
        return self._iter(call, client_call_details)

    async def _start[Call](
        self, starting: "Awaitable[Call]", details: aio.ClientCallDetails
    ) -> Call:
        # an interceptor after this one may await the call, and fail with it
        try:
            return await starting
        except aio.AioRpcError as error:
            raise self._handler.handle(error, get_method(details)) from error

    def _build_decode(
        self, details: aio.ClientCallDetails
    ) -> "Callable[[aio.AioRpcError], GrpcError]":
        return lambda error: self._handler.handle(error, get_method(details))

    async def _iter(
        self,
        call: "aio.UnaryStreamCall[t.Any, t.Any] | aio.StreamStreamCall[t.Any, t.Any]",
        details: aio.ClientCallDetails,
    ) -> "AsyncIterator[t.Any]":
        # grpcio wraps the iterator in a call of the call it is given
        try:
            async for response in call:
                yield response
        except aio.AioRpcError as error:
            raise self._handler.handle(error, get_method(details)) from error


class DecodedCall:
    """
    Internal: the call of a unary response, given to the caller at once: its
    ``await`` alone raises the failure decoded. To await it in the interceptor
    would keep the caller from ``write()``, and from the code and metadata of
    a failed call.
    """

    def __init__(
        self, call: t.Any, decode: "Callable[[aio.AioRpcError], GrpcError]"
    ) -> None:
        self._call = call
        self._decode = decode
        self._error: GrpcError | None = None

    def __getattr__(self, name: str) -> t.Any:
        # grpcio reads what is not of its interface too, the end of the writing
        return getattr(self._call, name)

    def __await__(self) -> "Generator[t.Any, None, t.Any]":
        try:
            return (yield from self._call.__await__())
        except aio.AioRpcError as error:
            raise self._decode_once(error) from error

    def cancelled(self) -> bool:
        return t.cast(bool, self._call.cancelled())

    def done(self) -> bool:
        return t.cast(bool, self._call.done())

    def time_remaining(self) -> float | None:
        return t.cast("float | None", self._call.time_remaining())

    def cancel(self) -> bool:
        return t.cast(bool, self._call.cancel())

    def add_done_callback(self, callback: "Callable[[t.Any], None]") -> None:
        self._call.add_done_callback(lambda _: callback(self))

    async def initial_metadata(self) -> t.Any:
        return await self._call.initial_metadata()

    async def trailing_metadata(self) -> t.Any:
        return await self._call.trailing_metadata()

    async def code(self) -> "grpc.StatusCode":
        return t.cast("grpc.StatusCode", await self._call.code())

    async def details(self) -> str:
        return t.cast(str, await self._call.details())

    async def wait_for_connection(self) -> None:
        try:
            await self._call.wait_for_connection()
        except aio.AioRpcError as error:
            raise self._decode_once(error) from error

    def _decode_once(self, error: aio.AioRpcError) -> "GrpcError":
        if self._error is None:  # logged once
            self._error = self._decode(error)
        return self._error


class FailedCall:
    """Internal: a call of a unary response that failed before it was given."""

    _done_writing_flag = True  # read by grpcio

    def __init__(self, error: aio.AioRpcError) -> None:
        self._error = error

    def __await__(self) -> "Generator[t.Any, None, t.Any]":
        raise self._error
        yield  # pragma: no cover

    def cancelled(self) -> bool:
        return self._error.code() is grpc.StatusCode.CANCELLED

    def done(self) -> bool:
        return True

    def time_remaining(self) -> float | None:
        return None

    def cancel(self) -> bool:
        return False

    def add_done_callback(self, callback: "Callable[[t.Any], None]") -> None:
        callback(self)

    async def initial_metadata(self) -> t.Any:
        return self._error.initial_metadata()

    async def trailing_metadata(self) -> t.Any:
        return self._error.trailing_metadata()

    async def code(self) -> grpc.StatusCode:
        return self._error.code()

    async def details(self) -> str:
        return self._error.details() or ""

    async def wait_for_connection(self) -> None:
        raise self._error


class DecodedUnaryUnaryCall(DecodedCall, aio.UnaryUnaryCall[t.Any, t.Any]):
    """Internal: the call of a unary request."""


class DecodedStreamUnaryCall(DecodedCall, aio.StreamUnaryCall[t.Any, t.Any]):
    """
    Internal: the call of a stream of requests. grpcio writes to a queue of
    its own; the writing is here for the interceptors before this one.
    """

    @t.override
    async def write(self, request: t.Any) -> None:
        await self._call.write(request)

    @t.override
    async def done_writing(self) -> None:
        await self._call.done_writing()


def get_method(details: aio.ClientCallDetails) -> str:
    """Internal: the method of a call, which grpcio gives in bytes."""
    method: str | bytes = details.method
    return method.decode() if isinstance(method, bytes) else method
