import asyncio
import typing as t
import unittest
from collections.abc import Iterator

import grpc
from grpc import aio
from ingots.puer import create_entity
from ingots.testing import ProjectFixture

from ingot_grpcio import GrpcProject
from ingot_grpcio.grpc.errors import GrpcError

from ..echo import (
    EchoGrpcClient,
    EchoProject,
    connect,
    read_all,
    requests,
    serve,
)
from ..proto import tst_pb2_grpc
from ..proto.tst_pb2 import EchoReply, EchoRequest

CLIENT_LOGGER = "ingot_grpcio.grpc.errors.client_handler"


class RecordingInterceptor(aio.UnaryUnaryClientInterceptor):
    codes: t.ClassVar[list[grpc.StatusCode]] = []

    @t.override
    async def intercept_unary_unary(
        self,
        continuation: t.Callable[
            [aio.ClientCallDetails, t.Any],
            t.Awaitable[aio.UnaryUnaryCall[t.Any, t.Any]],
        ],
        client_call_details: aio.ClientCallDetails,
        request: t.Any,
    ) -> aio.UnaryUnaryCall[t.Any, t.Any]:
        call = await continuation(client_call_details, request)
        self.codes.append(await call.code())
        return call


class AwaitingInterceptor(
    aio.UnaryUnaryClientInterceptor,
    aio.StreamUnaryClientInterceptor,
    aio.UnaryStreamClientInterceptor,
):
    """It waits for the call, and so fails with it."""

    @t.override
    async def intercept_unary_unary(
        self, continuation: t.Any, client_call_details: t.Any, request: t.Any
    ) -> t.Any:
        call = await continuation(client_call_details, request)
        await call
        return call

    @t.override
    async def intercept_stream_unary(
        self, continuation: t.Any, client_call_details: t.Any, request_iterator: t.Any
    ) -> t.Any:
        return await self.intercept_unary_unary(
            continuation, client_call_details, request_iterator
        )

    @t.override
    async def intercept_unary_stream(
        self, continuation: t.Any, client_call_details: t.Any, request: t.Any
    ) -> t.Any:
        call = await continuation(client_call_details, request)
        await call.wait_for_connection()
        return call


class AwaitingGrpcClient(EchoGrpcClient):
    @t.override
    def _iter_interceptors(self) -> Iterator[aio.ClientInterceptor]:
        yield from super()._iter_interceptors()
        yield AwaitingInterceptor()


class KeepingInterceptor(
    aio.UnaryUnaryClientInterceptor, aio.StreamUnaryClientInterceptor
):
    """It keeps the calls as the interceptor of the errors gives them."""

    def __init__(self) -> None:
        self.calls: list[t.Any] = []

    @t.override
    async def intercept_unary_unary(
        self, continuation: t.Any, client_call_details: t.Any, request: t.Any
    ) -> t.Any:
        self.calls.append(await continuation(client_call_details, request))
        return self.calls[-1]

    @t.override
    async def intercept_stream_unary(
        self, continuation: t.Any, client_call_details: t.Any, request_iterator: t.Any
    ) -> t.Any:
        return await self.intercept_unary_unary(
            continuation, client_call_details, request_iterator
        )


def keep_calls(client_class: type[EchoGrpcClient]) -> t.Any:
    keeping = KeepingInterceptor()

    class KeepingGrpcClient(client_class):  # type: ignore[misc, valid-type]
        @t.override
        def _iter_interceptors(self) -> Iterator[aio.ClientInterceptor]:
            yield keeping
            yield from super()._iter_interceptors()

    return KeepingGrpcClient, keeping.calls


class WritingInterceptor(aio.StreamUnaryClientInterceptor):
    """It writes the requests itself."""

    @t.override
    async def intercept_stream_unary(
        self, continuation: t.Any, client_call_details: t.Any, request_iterator: t.Any
    ) -> t.Any:
        call = await continuation(client_call_details, None)
        async for request in request_iterator:
            await call.write(EchoRequest(text=request.text.upper()))
        await call.done_writing()
        return call


class WritingGrpcClient(EchoGrpcClient):
    @t.override
    def _iter_interceptors(self) -> Iterator[aio.ClientInterceptor]:
        yield WritingInterceptor()
        yield from super()._iter_interceptors()


class RecordingGrpcClient(EchoGrpcClient):
    @t.override
    def _iter_interceptors(self) -> Iterator[aio.ClientInterceptor]:
        yield from super()._iter_interceptors()
        yield RecordingInterceptor()


class CallTestCase(unittest.IsolatedAsyncioTestCase):
    @t.override
    async def asyncSetUp(self) -> None:
        self.server = await serve(self)
        self.client = await connect(self, self.server.addresses[0])
        self.echo = self.client.echo

    async def test_every_kind_of_rpc_is_answered(self) -> None:
        reply = await self.echo.Unary(EchoRequest(text="a"), timeout=5)
        self.assertEqual(reply.text, "a")
        reply = await self.echo.ClientStream(requests("a", "b"), timeout=5)
        self.assertEqual(reply.text, "a.b")
        replies = self.echo.ServerStream(EchoRequest(text="a.b"), timeout=5)
        self.assertEqual(await read_all(replies), ["a", "b"])
        both = self.echo.BidiStream(requests("a", "b"), timeout=5)
        self.assertEqual(await read_all(both), ["a", "b"])

    async def test_a_call_tells_its_metadata_and_code(self) -> None:
        call = self.echo.Unary(EchoRequest(text="a"), timeout=5)
        await call
        self.assertEqual(await call.code(), grpc.StatusCode.OK)
        self.assertIn(("served-by", "echo"), list(await call.trailing_metadata()))

    async def test_a_stream_is_written_and_read_until_it_fails(self) -> None:
        call = self.echo.BidiStream(timeout=5)
        await call.write(EchoRequest(text="a"))
        self.assertEqual(t.cast(EchoReply, await call.read()).text, "a")
        await call.write(EchoRequest(text="funds"))
        with self.assertRaises(GrpcError) as raised:
            await call.read()
        self.assertEqual(raised.exception.reason, "INSUFFICIENT_FUNDS")
        self.assertEqual(await call.code(), grpc.StatusCode.FAILED_PRECONDITION)

    async def test_a_stream_of_requests_is_written(self) -> None:
        call = self.client.echo.ClientStream(timeout=2)
        for text in ("a", "b"):
            await call.write(EchoRequest(text=text))
        await call.done_writing()
        self.assertEqual((await call).text, "a.b")

    async def test_a_failed_call_tells_its_code_details_and_metadata(self) -> None:
        for call in (
            self.client.echo.Unary(EchoRequest(text="funds"), timeout=5),
            self.client.echo.ClientStream(requests("funds"), timeout=5),
        ):
            with self.assertLogs(CLIENT_LOGGER, "DEBUG") as logs:
                for _ in range(2):
                    with self.assertRaises(GrpcError):
                        await call
            self.assertEqual(len(logs.records), 1)
            self.assertTrue(call.done())
            self.assertEqual(await call.code(), grpc.StatusCode.FAILED_PRECONDITION)
            self.assertEqual(await call.details(), "no funds on acc-1")
            metadata = dict(await call.trailing_metadata())
            self.assertIn("grpc-status-details-bin", metadata)

    async def test_details_that_are_no_status_leave_the_code(self) -> None:
        with self.assertRaises(GrpcError) as raised:
            await self.client.echo.Unary(EchoRequest(text="odd"), timeout=5)
        self.assertEqual(raised.exception.code, grpc.StatusCode.ABORTED)
        self.assertEqual(raised.exception.message, "odd")

    async def test_the_failure_of_an_interceptor_awaiting_is_decoded(self) -> None:
        client = await create_entity(AwaitingGrpcClient, self.client.project)
        for call in (
            client.echo.Unary(EchoRequest(text="funds"), timeout=5),
            client.echo.ClientStream(requests("funds"), timeout=5),
        ):
            with self.assertRaises(GrpcError) as raised:
                await call
            self.assertEqual(raised.exception.reason, "INSUFFICIENT_FUNDS")
            self.assertEqual(await call.code(), grpc.StatusCode.FAILED_PRECONDITION)
            self.assertEqual(await call.details(), "no funds on acc-1")
            metadata = dict(await call.trailing_metadata())
            self.assertIn("grpc-status-details-bin", metadata)
        with self.assertRaises(GrpcError) as raised:
            await read_all(client.echo.ServerStream(EchoRequest(text="funds")))
        self.assertEqual(raised.exception.reason, "INSUFFICIENT_FUNDS")

    async def test_an_interceptor_before_the_errors_is_given_a_whole_call(
        self,
    ) -> None:
        for base in (EchoGrpcClient, AwaitingGrpcClient):
            client_class, calls = keep_calls(base)
            client = await create_entity(client_class, self.client.project)
            for call_rpc, request in (
                (client.echo.Unary, EchoRequest(text="funds")),
                (client.echo.ClientStream, requests("funds")),
            ):
                with self.subTest(base.__name__):
                    with self.assertRaises(GrpcError):
                        await call_rpc(request, timeout=5)
                    call = calls[-1]
                    self.assertTrue(call.done())
                    self.assertFalse(call.cancelled())
                    self.assertFalse(call.cancel())
                    self.assertLessEqual(call.time_remaining() or 0, 5)
                    self.assertIsNotNone(await call.initial_metadata())
                    told: asyncio.Queue[t.Any] = asyncio.Queue()
                    call.add_done_callback(told.put_nowait)
                    self.assertIs(await asyncio.wait_for(told.get(), 5), call)
                    with self.assertRaises(GrpcError):
                        await call.wait_for_connection()

    async def test_an_interceptor_before_the_errors_writes_the_requests(self) -> None:
        client = await create_entity(WritingGrpcClient, self.client.project)
        reply = await client.echo.ClientStream(requests("a", "b"), timeout=5)
        self.assertEqual(reply.text, "A.B")

    async def test_waiting_for_no_connection_is_decoded(self) -> None:
        client = await connect(self, "127.0.0.1:1")
        with self.assertRaises(GrpcError) as raised:
            await client.echo.Unary(EchoRequest(text="a")).wait_for_connection()
        self.assertEqual(raised.exception.code, grpc.StatusCode.UNAVAILABLE)

    async def test_a_service_the_server_does_not_serve_is_unimplemented(self) -> None:
        with self.assertRaises(GrpcError) as raised:
            await self.client.ping.Ping(EchoRequest(), timeout=5)
        self.assertEqual(raised.exception.code, grpc.StatusCode.UNIMPLEMENTED)

    async def test_a_call_cancelled_is_cancelled_on_the_server(self) -> None:
        servicer = self.server.echo
        with self.assertNoLogs(level="ERROR"):
            unary = self.echo.Unary(EchoRequest(text="wait"), timeout=5)
            await asyncio.wait_for(servicer.waiting.wait(), 5)
            unary.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await unary
            self.assertEqual(await unary.code(), grpc.StatusCode.CANCELLED)
            await asyncio.wait_for(servicer.cancelled.wait(), 5)

            servicer.waiting.clear()
            servicer.cancelled.clear()
            stream = self.echo.ServerStream(EchoRequest(text="wait"), timeout=5)
            await asyncio.wait_for(servicer.waiting.wait(), 5)
            stream.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await stream.read()
            self.assertEqual(await stream.code(), grpc.StatusCode.CANCELLED)
            await asyncio.wait_for(servicer.cancelled.wait(), 5)

    async def test_a_call_past_its_timeout_fails_and_is_cancelled(self) -> None:
        with self.assertRaises(GrpcError) as raised:
            await self.echo.Unary(EchoRequest(text="wait"), timeout=0.1)
        self.assertEqual(raised.exception.code, grpc.StatusCode.DEADLINE_EXCEEDED)
        await asyncio.wait_for(self.server.echo.cancelled.wait(), 5)

    async def test_a_client_outlives_its_server(self) -> None:
        server = await serve(self, GRPC_DEFAULT_SHUTDOWN_GRACE="0")
        address = server.addresses[0]
        echo = (await connect(self, address)).echo
        replies = echo.ServerStream(EchoRequest(text="a.wait"), timeout=5)
        self.assertEqual(t.cast(EchoReply, await replies.read()).text, "a")
        await server.project._do_shut_down()
        with self.assertRaises(GrpcError) as raised:
            await replies.read()
        self.assertEqual(raised.exception.code, grpc.StatusCode.UNAVAILABLE)
        with self.assertRaises(GrpcError) as raised:
            await echo.Unary(EchoRequest(text="a"), timeout=5)
        error = raised.exception
        self.assertEqual(error.code, grpc.StatusCode.UNAVAILABLE)
        # no server answered: no details
        self.assertEqual((error.domain, error.reason, error.metadata), ("", "", {}))
        # another server takes its port
        await serve(self, GRPC_DEFAULT_PORT=address.rsplit(":", 1)[1])
        request = EchoRequest(text="back")
        reply = await echo.Unary(request, wait_for_ready=True, timeout=10)
        self.assertEqual(reply.text, "back")

    async def test_an_interceptor_of_its_own_sees_the_calls_before_the_errors(
        self,
    ) -> None:
        client = await create_entity(RecordingGrpcClient, self.client.project)
        self.addCleanup(RecordingInterceptor.codes.clear)
        await client.echo.Unary(EchoRequest(text="a"), timeout=5)
        with self.assertRaises(GrpcError):
            await client.echo.Unary(EchoRequest(text="funds"), timeout=5)
        self.assertEqual(
            RecordingInterceptor.codes,
            [grpc.StatusCode.OK, grpc.StatusCode.FAILED_PRECONDITION],
        )


class LifecycleTestCase(unittest.IsolatedAsyncioTestCase):
    async def test_a_client_has_its_stubs_and_channel_from_await_to_shutdown(
        self,
    ) -> None:
        configs = {"GRPC_DEFAULT_HOST": "nowhere.test", "GRPC_DEFAULT_PORT": "1"}
        project = await ProjectFixture(EchoProject, configs=configs).create(self)
        client = project.grpc.clients.default
        with self.assertRaisesRegex(
            RuntimeError, r"^<EchoGrpcClient -> is not configured: await it before"
        ):
            client.echo
        with self.assertLogs("ingot_grpcio", "INFO") as logs:
            await client
        self.assertEqual(repr(client), "<EchoGrpcClient nowhere.test:1>")
        self.assertIn(f"{client!r}: calling tst.Ping, tst.Echo", logs.output[0])
        stub = client.echo
        self.assertIsInstance(stub, tst_pb2_grpc.EchoStub)
        self.assertIs(client.echo, stub)
        await project._do_shut_down()
        with self.assertRaisesRegex(aio.UsageError, "Channel is closed"):
            await stub.Unary(EchoRequest(text="a"), timeout=5)

    async def test_a_client_of_no_services_warns(self) -> None:
        project = await ProjectFixture(GrpcProject).create(self)
        with self.assertLogs("ingot_grpcio", "WARNING") as logs:
            client = await project.grpc.clients.default
        self.assertIn(f"{client!r}: calling nothing", logs.output[0])
