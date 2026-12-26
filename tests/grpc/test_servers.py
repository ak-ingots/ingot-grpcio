import asyncio
import socket
import typing as t
import unittest
from collections.abc import Iterator
from unittest import mock

import grpc
from grpc import aio
from ingots.puer import create_entity
from ingots.testing import ProjectFixture

from ingot_grpcio import GrpcProject
from ingot_grpcio.grpc.errors import GrpcError
from ingot_grpcio.grpc.servers import DefaultGrpcServer
from ingot_grpcio.grpc.services import GrpcService

from ..echo import (
    Echo,
    EchoGrpcServer,
    EchoProject,
    Ping,
    ShopClosed,
    connect,
    serve,
)
from ..proto import tst_pb2_grpc
from ..proto.tst_pb2 import EchoRequest


class TwoHostsGrpcServer(EchoGrpcServer):
    ping = GrpcService(tst_pb2_grpc.PingStub, Ping)

    @t.override
    def _get_listen_hosts(self) -> tuple[str, ...]:
        return (*super()._get_listen_hosts(), "localhost")


class ClosedInterceptor(aio.ServerInterceptor):
    @t.override
    async def intercept_service[Request, Response](
        self,
        continuation: t.Callable[
            [grpc.HandlerCallDetails],
            t.Awaitable[grpc.RpcMethodHandler[Request, Response] | None],
        ],
        handler_call_details: grpc.HandlerCallDetails,
    ) -> grpc.RpcMethodHandler[Request, Response] | None:
        async def refuse(request: t.Any, context: t.Any) -> t.Any:
            raise ShopClosed("closed till monday")

        handler = await continuation(handler_call_details)
        assert handler is not None
        return grpc.unary_unary_rpc_method_handler(
            refuse, handler.request_deserializer, handler.response_serializer
        )


class ClosedGrpcServer(EchoGrpcServer):
    @t.override
    def _iter_interceptors(self) -> Iterator[aio.ServerInterceptor]:
        yield from super()._iter_interceptors()
        yield ClosedInterceptor()


class ServerTestCase(unittest.IsolatedAsyncioTestCase):
    async def test_a_server_serves_its_services_on_every_host_it_tells(self) -> None:
        project = (await serve(self)).project
        server = await create_entity(TwoHostsGrpcServer, project)
        first, second = server.addresses
        self.assertRegex(first, r"^127\.0\.0\.1:[1-9]\d*$")
        self.assertRegex(second, r"^localhost:[1-9]\d*$")
        self.assertEqual(repr(server), f"<TwoHostsGrpcServer {first}, {second}>")
        for address in (first, second):
            with self.subTest(address):
                client = await connect(self, address)
                reply = await client.echo.Unary(EchoRequest(text="a"), timeout=5)
                self.assertEqual(reply.text, "a")
                reply = await client.ping.Ping(EchoRequest(), timeout=5)
                self.assertEqual(reply.text, "pong")

    async def test_the_errors_of_an_interceptor_of_its_own_are_answered(self) -> None:
        project = (await serve(self)).project
        server = await create_entity(ClosedGrpcServer, project)
        client = await connect(self, server.addresses[0])
        with self.assertRaises(GrpcError) as raised:
            await client.echo.Unary(EchoRequest(text="a"), timeout=5)
        self.assertEqual(raised.exception.reason, "SHOP")

    async def test_a_server_that_fails_to_start_leaves_its_port(self) -> None:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        configs = {
            "GRPC_DEFAULT_LISTEN_HOST": "127.0.0.1",
            "GRPC_DEFAULT_PORT": str(port),
        }
        project = await ProjectFixture(EchoProject, configs=configs).create(self)
        server = project.grpc.servers.default
        with (
            mock.patch.object(type(server), "_get_is_reflection", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            await server
        self.assertEqual(server.addresses, ())
        with socket.socket() as probe:
            self.assertNotEqual(probe.connect_ex(("127.0.0.1", port)), 0)

    async def test_a_start_cancelled_is_cancelled_and_leaves_its_port(self) -> None:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        configs = {
            "GRPC_DEFAULT_LISTEN_HOST": "127.0.0.1",
            "GRPC_DEFAULT_PORT": str(port),
        }
        project = await ProjectFixture(EchoProject, configs=configs).create(self)
        start = asyncio.ensure_future(project.grpc.servers.default._configure())
        await asyncio.sleep(0)
        start.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await start
        with socket.socket() as probe:
            self.assertNotEqual(probe.connect_ex(("127.0.0.1", port)), 0)

    async def test_a_servicer_is_created_once_under_its_server(self) -> None:
        server = await serve(self)
        self.assertIsInstance(server.echo, Echo)
        self.assertIs(server.echo, server.echo)
        self.assertIs(server.echo.project, server.project)
        self.assertEqual(server.echo.full_name, "grpc.servers.default.echo")

    async def test_a_server_of_no_services_warns(self) -> None:
        configs = {"GRPC_DEFAULT_LISTEN_HOST": "127.0.0.1", "GRPC_DEFAULT_PORT": "0"}
        project = await ProjectFixture(GrpcProject, configs=configs).create(self)
        with self.assertLogs("ingot_grpcio", "WARNING") as logs:
            server: DefaultGrpcServer = await project.grpc.servers.default
        self.assertIn(f"{server!r}: serving nothing", logs.output[0])

    async def test_the_calls_past_the_limit_are_refused(self) -> None:
        server = await serve(self, GRPC_DEFAULT_MAX_CONCURRENT_RPCS="1")
        client = await connect(self, server.addresses[0])
        first = client.echo.Unary(EchoRequest(text="wait"), timeout=5)
        await asyncio.wait_for(server.echo.waiting.wait(), 5)
        with self.assertRaises(GrpcError) as raised:
            await client.echo.Unary(EchoRequest(text="a"), timeout=5)
        self.assertEqual(raised.exception.code, grpc.StatusCode.RESOURCE_EXHAUSTED)
        server.echo.release.set()
        self.assertEqual((await first).text, "wait")

    async def test_a_limit_of_0_is_no_limit(self) -> None:
        server = await serve(self, GRPC_DEFAULT_MAX_CONCURRENT_RPCS="0")
        client = await connect(self, server.addresses[0])
        first = client.echo.Unary(EchoRequest(text="wait"), timeout=5)
        await asyncio.wait_for(server.echo.waiting.wait(), 5)
        await client.echo.Unary(EchoRequest(text="a"), timeout=5)
        server.echo.release.set()
        await first


class ShutdownTestCase(unittest.IsolatedAsyncioTestCase):
    async def test_the_calls_in_progress_finish_and_new_ones_are_refused(self) -> None:
        server = await serve(self)
        client = await connect(self, server.addresses[0])
        call = client.echo.Unary(EchoRequest(text="wait"), timeout=5)
        await asyncio.wait_for(server.echo.waiting.wait(), 5)
        shutdown = asyncio.create_task(server.project._do_shut_down())
        await asyncio.wait({shutdown}, timeout=0.1)
        self.assertFalse(shutdown.done())
        with self.assertRaises(GrpcError) as raised:
            await client.echo.Unary(EchoRequest(text="late"), timeout=5)
        self.assertEqual(raised.exception.code, grpc.StatusCode.UNAVAILABLE)
        server.echo.release.set()
        self.assertEqual((await call).text, "wait")
        await asyncio.wait_for(shutdown, 5)

    async def test_the_calls_past_the_grace_are_cancelled(self) -> None:
        server = await serve(self, GRPC_DEFAULT_SHUTDOWN_GRACE="0.1")
        client = await connect(self, server.addresses[0])
        call = client.echo.Unary(EchoRequest(text="wait"), timeout=5)
        await asyncio.wait_for(server.echo.waiting.wait(), 5)
        await asyncio.wait_for(server.project._do_shut_down(), 2)
        with self.assertRaises(GrpcError) as raised:
            await call
        self.assertEqual(raised.exception.code, grpc.StatusCode.UNAVAILABLE)
        await asyncio.wait_for(server.echo.cancelled.wait(), 5)

    async def test_the_clients_of_a_project_close_before_its_servers(self) -> None:
        server = await serve(self)
        client = await server.project.grpc.clients.default
        with self.assertLogs("ingot_grpcio", "INFO") as logs:
            await server.project._do_shut_down()
        self.assertEqual(
            [record.getMessage() for record in logs.records],
            [
                f"{client!r}: closed",
                f"{server!r}: stopping, 30.0 s of grace",
                f"{server!r}: stopped",
            ],
        )
