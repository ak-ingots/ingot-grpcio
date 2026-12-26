"""The interceptor encoding the exceptions of the RPCs of a server."""

__all__ = ("ServerGrpcErrorsInterceptor",)

import asyncio
import inspect
import typing as t

import grpc
from grpc import aio
from grpc_status import rpc_status

if t.TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

    from ingot_grpcio.grpc.errors import ServerGrpcErrorHandler

Behavior: t.TypeAlias = "Callable[..., t.Any]"


class ServerGrpcErrorsInterceptor(aio.ServerInterceptor):
    """
    Handles an exception an RPC raises with the server handler of the errors,
    which logs and encodes it, and aborts the call with its status: every
    kind of RPC, streams included, and the interceptors after it. An abort
    of the handler of the RPC itself passes as it is.
    """

    def __init__(self, handler: "ServerGrpcErrorHandler", is_debug_info: bool) -> None:
        self._handler = handler
        self._is_debug_info = is_debug_info

    @t.override
    async def intercept_service[Request, Response](
        self,
        continuation: "Callable[[grpc.HandlerCallDetails], Awaitable[grpc.RpcMethodHandler[Request, Response] | None]]",  # noqa: E501
        handler_call_details: grpc.HandlerCallDetails,
    ) -> "grpc.RpcMethodHandler[Request, Response] | None":
        method = handler_call_details.method
        try:
            handler = await continuation(handler_call_details)
        except asyncio.CancelledError as error:
            return self._build_refusal(told_apart(error), method)
        except Exception as error:
            return self._build_refusal(error, method)
        if handler is None:
            return None  # an unknown method: grpcio answers UNIMPLEMENTED
        kind = "_".join(
            "stream" if streaming else "unary"
            for streaming in (handler.request_streaming, handler.response_streaming)
        )
        behavior = self._wrap(getattr(handler, kind), method)
        build = getattr(grpc, f"{kind}_rpc_method_handler")
        return t.cast(
            "grpc.RpcMethodHandler[Request, Response]",
            build(
                behavior,
                request_deserializer=handler.request_deserializer,
                response_serializer=handler.response_serializer,
            ),
        )

    def _build_refusal(
        self, error: Exception, method: str
    ) -> "grpc.RpcMethodHandler[t.Any, t.Any]":
        """The handler of a call an interceptor refused, of any kind of RPC."""

        async def refuse(
            requests: t.Any, context: aio.ServicerContext[t.Any, t.Any]
        ) -> "AsyncIterator[t.Any]":
            await self._abort(error, context, method)
            yield  # pragma: no cover

        # a stream of requests is not read before the answer: it fits any kind
        return grpc.stream_stream_rpc_method_handler(refuse)

    def _wrap(self, behavior: Behavior, method: str) -> Behavior:
        if inspect.isasyncgenfunction(behavior):

            async def stream(
                request: t.Any, context: aio.ServicerContext[t.Any, t.Any]
            ) -> "AsyncIterator[t.Any]":
                try:
                    async for response in behavior(request, context):
                        yield response
                except aio.AbortError:
                    raise
                except asyncio.CancelledError as error:
                    await self._abort(told_apart(error), context, method)
                except Exception as error:
                    await self._abort(error, context, method)

            return stream

        async def call(
            request: t.Any, context: aio.ServicerContext[t.Any, t.Any]
        ) -> t.Any:
            try:
                return await behavior(request, context)
            except aio.AbortError:
                raise
            except asyncio.CancelledError as error:
                await self._abort(told_apart(error), context, method)
            except Exception as error:
                await self._abort(error, context, method)

        return call

    async def _abort(
        self,
        error: Exception,
        context: aio.ServicerContext[t.Any, t.Any],
        method: str,
    ) -> t.NoReturn:
        status = self._handler.handle(error, method, is_debug_info=self._is_debug_info)
        await context.abort_with_status(rpc_status.to_status(status))
        raise AssertionError("abort_with_status() returned")  # pragma: no cover


def told_apart(error: asyncio.CancelledError) -> Exception:
    """
    Internal: a failure for the cancellation of a task the RPC awaited, which
    grpcio would leave with no answer; that of the call itself is raised on.
    """
    task = asyncio.current_task()
    if task is None or task.cancelling():
        raise error
    failure = RuntimeError("a task the RPC awaited was cancelled")
    failure.__cause__ = error
    return failure
