"""The duration of the calls of a server told to OpenTelemetry."""

import asyncio
import contextlib
import logging
import typing as t
import unittest
from collections.abc import AsyncIterator

import grpc
from grpc import aio
from ingot_otel import OTelProject, OTelUnit
from ingot_otel.logging import OTelLoggingUnit
from ingot_otel.settings import OTelConfigs, OTelSettingsUnit
from ingots.puer import Slot
from ingots.testing import ProjectFixture
from opentelemetry.sdk.metrics.export import InMemoryMetricReader, MetricReader

from ingot_grpcio import GrpcProject
from ingot_grpcio.contrib.otel import (
    BaseGrpcOTelServer,
    GrpcOTelConfigs,
    GrpcOTelServer,
    GrpcOTelServersUnit,
)
from ingot_grpcio.grpc import GrpcUnit
from ingot_grpcio.grpc.errors import GrpcError
from ingot_grpcio.grpc.servers import DefaultGrpcServer
from ingot_grpcio.grpc.services import GrpcService
from ingot_grpcio.logging import GrpcLoggingUnit
from ingot_grpcio.settings import GrpcSettingsUnit

from ..echo import (
    Context,
    Echo,
    EchoGrpcClient,
    EchoGrpcErrorsUnit,
    connect,
    read_all,
    requests,
)
from ..proto import tst_pb2_grpc
from ..proto.tst_pb2 import EchoReply, EchoRequest

if t.TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Iterable, Iterator

TIMEOUT = 5


class ClosedInterceptor(aio.ServerInterceptor):
    """Refuses each call, after the interceptors of its base."""

    @t.override
    async def intercept_service(
        self, continuation: t.Any, handler_call_details: grpc.HandlerCallDetails
    ) -> t.Any:
        raise RuntimeError("closed")


class ShopEcho(Echo):
    @t.override
    async def answer(self, text: str, context: Context) -> EchoReply:
        match text:  # grpcio takes the number of a code too
            case "int":
                context.set_code(t.cast(t.Any, 5))
                context.set_details("nf")
            case "int abort":
                await context.abort(t.cast(t.Any, 5), "nf")
            case "int made up":
                context.set_code(t.cast(t.Any, 99))
        return await super().answer(text, context)

    @t.override
    async def ServerStream(
        self, request: EchoRequest, context: Context
    ) -> AsyncIterator[EchoReply]:
        if request.text == "flood":  # more than the buffers on its way hold
            for _ in range(1000):
                yield EchoReply(text="a" * 100_000)
        async for reply in super().ServerStream(request, context):
            yield reply


class ShopBinding:
    echo = GrpcService(tst_pb2_grpc.EchoStub, ShopEcho)


class ShopGrpcServer(ShopBinding, GrpcOTelServer):
    pass


class BareGrpcServer(DefaultGrpcServer):
    """Of no interceptor: an exception is told by grpcio, as UNKNOWN."""

    @t.override
    def _iter_interceptors(self) -> "Iterator[aio.ServerInterceptor]":
        yield from ()


class BareShopGrpcServer(ShopBinding, BaseGrpcOTelServer, BareGrpcServer):
    pass


class ClosedGrpcServer(ShopGrpcServer):
    @t.override
    def _iter_interceptors(self) -> "Iterator[aio.ServerInterceptor]":
        yield from super()._iter_interceptors()
        yield ClosedInterceptor()


class ShopGrpcServersUnit(GrpcOTelServersUnit):
    default = Slot(ShopGrpcServer)
    bare = Slot(BareShopGrpcServer)


class ReadOTelUnit(OTelUnit):
    def __init__(self) -> None:
        super().__init__()
        self.reader = InMemoryMetricReader()

    @t.override
    def _iter_metric_readers(self) -> "Iterable[MetricReader]":
        yield self.reader


class ShopConfigs(GrpcOTelConfigs, OTelConfigs):
    pass


class ShopSettingsUnit(GrpcSettingsUnit, OTelSettingsUnit):
    configs = Slot(ShopConfigs)


class ShopLoggingUnit(GrpcLoggingUnit, OTelLoggingUnit):
    project: "ShopProject"


class ShopGrpcUnit(GrpcUnit):
    errors = Slot(EchoGrpcErrorsUnit)
    servers = Slot(ShopGrpcServersUnit)


class ShopProject(GrpcProject, OTelProject):
    settings = Slot(ShopSettingsUnit)
    logging = Slot(ShopLoggingUnit)
    grpc = Slot(ShopGrpcUnit)
    otel = Slot(ReadOTelUnit)


class ClosedGrpcServersUnit(ShopGrpcServersUnit):
    default = Slot(ClosedGrpcServer)


class ClosedGrpcUnit(ShopGrpcUnit):
    servers = Slot(ClosedGrpcServersUnit)


class ClosedProject(ShopProject):
    grpc = Slot(ClosedGrpcUnit)


def get_points(project: ShopProject) -> list[t.Any]:
    data: t.Any = project.otel.reader.get_metrics_data()
    return [
        point
        for resource in (data.resource_metrics if data else ())
        for scope in resource.scope_metrics
        for metric in scope.metrics
        if (metric.name, metric.unit) == ("rpc.server.call.duration", "s")
        for point in metric.data.data_points
    ]


def attrs(method: str, code: str, *, is_fault: bool = False) -> dict[str, str]:
    told = {
        "rpc.system.name": "grpc",
        "rpc.method": f"tst.Echo/{method}",
        "rpc.response.status_code": code,
    }
    return {**told, "error.type": code} if is_fault else told


type Call = Callable[[EchoGrpcClient], Awaitable[t.Any]]


class DurationTestCase(unittest.IsolatedAsyncioTestCase):
    @t.override
    def setUp(self) -> None:
        logging.disable(logging.CRITICAL)  # the faults the tests make
        self.addCleanup(logging.disable, logging.NOTSET)

    async def start(
        self, cls: type[ShopProject] = ShopProject, **configs: str
    ) -> tuple[ShopProject, EchoGrpcClient]:
        local = {"GRPC_DEFAULT_LISTEN_HOST": "127.0.0.1", "GRPC_DEFAULT_PORT": "0"}
        fixture = ProjectFixture(cls, configs={**local, **configs})
        project = await fixture.create(self)
        server = await project.grpc.servers.default
        return project, await connect(self, server.addresses[0])

    async def read_point(self, project: ShopProject) -> t.Any:
        """The one point: the client may have its answer before it is told."""
        async with asyncio.timeout(TIMEOUT):
            while not (points := get_points(project)):
                await asyncio.sleep(0.01)
        [point] = points
        return point

    async def test_a_call_is_told_by_its_method_and_code(self) -> None:
        def unary(text: str) -> Call:
            return lambda client: client.echo.Unary(EchoRequest(text=text))

        cases: dict[str, tuple[Call, dict[str, str]]] = {
            "ok": (unary("a"), attrs("Unary", "OK")),
            "a policy": (unary("funds"), attrs("Unary", "FAILED_PRECONDITION")),
            "a fault": (unary("boom"), attrs("Unary", "INTERNAL", is_fault=True)),
            "an abort": (unary("abort"), attrs("Unary", "NOT_FOUND")),
            "a code set": (unary("odd"), attrs("Unary", "ABORTED")),
            "a number": (unary("int"), attrs("Unary", "NOT_FOUND")),
            "an abort by a number": (unary("int abort"), attrs("Unary", "NOT_FOUND")),
            "a number made up": (
                unary("int made up"),
                attrs("Unary", "UNKNOWN", is_fault=True),
            ),
            "a task cancelled": (
                unary("task"),
                attrs("Unary", "INTERNAL", is_fault=True),
            ),
            "a stream of the server": (
                lambda c: read_all(c.echo.ServerStream(EchoRequest(text="a.b"))),
                attrs("ServerStream", "OK"),
            ),
            "a stream failed at its second reply": (
                lambda c: read_all(c.echo.ServerStream(EchoRequest(text="a.closed"))),
                attrs("ServerStream", "UNAVAILABLE", is_fault=True),
            ),
            "a stream of the client": (
                lambda c: c.echo.ClientStream(requests("a", "b")),
                attrs("ClientStream", "OK"),
            ),
            "both streams": (
                lambda c: read_all(c.echo.BidiStream(requests("a", "b"))),
                attrs("BidiStream", "OK"),
            ),
        }
        for name, (call, expected) in cases.items():
            with self.subTest(name):
                project, client = await self.start()
                with contextlib.suppress(Exception):
                    async with asyncio.timeout(TIMEOUT):
                        await call(client)
                point = await self.read_point(project)
                self.assertEqual(dict(point.attributes), expected)
                self.assertEqual(point.count, 1)

    async def test_a_call_cancelled_is_no_fault_one_late_is(self) -> None:
        for name, timeout, expected in (
            ("cancelled", None, attrs("Unary", "CANCELLED")),
            ("late", 0.3, attrs("Unary", "DEADLINE_EXCEEDED", is_fault=True)),
            # its timeout rounded up on its way, the client is the first to give up
            (
                "late, rounded",
                1.234,
                attrs("Unary", "DEADLINE_EXCEEDED", is_fault=True),
            ),
            ("late, its stream", 0.3, None),
        ):
            with self.subTest(name):
                project, client = await self.start()
                echo = project.grpc.servers.default.echo
                request = EchoRequest(text="wait")
                call: t.Any
                if expected is None:
                    expected = attrs("ServerStream", "DEADLINE_EXCEEDED", is_fault=True)
                    call = read_all(client.echo.ServerStream(request, timeout=timeout))
                    call = asyncio.ensure_future(call)
                else:
                    call = client.echo.Unary(request, timeout=timeout)
                    call = asyncio.ensure_future(wait(call))
                async with asyncio.timeout(TIMEOUT):
                    await echo.waiting.wait()
                    if timeout is None:
                        call.cancel()
                    await asyncio.wait([call])
                    call.cancelled() or call.exception()
                point = await self.read_point(project)
                self.assertEqual(dict(point.attributes), expected)

    async def test_a_stream_stopped_as_it_sends_is_no_success(self) -> None:
        for timeout, expected in (
            (None, attrs("ServerStream", "CANCELLED")),
            (0.4, attrs("ServerStream", "DEADLINE_EXCEEDED", is_fault=True)),
        ):
            with self.subTest(timeout=timeout):
                project, client = await self.start()
                call = client.echo.ServerStream(
                    EchoRequest(text="flood"), timeout=timeout
                )
                async with asyncio.timeout(TIMEOUT):
                    await anext(aiter(call))  # the rest waits for a reader
                if timeout is None:
                    await asyncio.sleep(0.1)
                    call.cancel()
                point = await self.read_point(project)
                self.assertEqual(dict(point.attributes), expected)

    async def test_an_exception_no_interceptor_encodes_is_unknown(self) -> None:
        project, _ = await self.start()
        bare = await project.grpc.servers.bare
        client = await connect(self, bare.addresses[0])
        with self.assertRaises(GrpcError) as raised:
            await client.echo.Unary(EchoRequest(text="boom"))

        self.assertEqual(raised.exception.code, grpc.StatusCode.UNKNOWN)
        point = await self.read_point(project)
        self.assertEqual(
            dict(point.attributes), attrs("Unary", "UNKNOWN", is_fault=True)
        )

    async def test_a_call_an_interceptor_refused_is_told(self) -> None:
        project, client = await self.start(ClosedProject)
        with contextlib.suppress(Exception):
            await client.echo.Unary(EchoRequest(text="a"))

        point = await self.read_point(project)
        self.assertEqual(
            dict(point.attributes), attrs("Unary", "INTERNAL", is_fault=True)
        )

    async def test_an_unknown_method_is_not_told(self) -> None:
        project, client = await self.start()
        with self.assertRaises(GrpcError) as raised:
            await client.ping.Ping(EchoRequest(text="a"))
        self.assertEqual(raised.exception.code, grpc.StatusCode.UNIMPLEMENTED)
        await client.echo.Unary(EchoRequest(text="a"))

        point = await self.read_point(project)
        self.assertEqual(dict(point.attributes), attrs("Unary", "OK"))

    async def test_the_time_of_a_stream_is_to_its_end(self) -> None:
        project, client = await self.start()
        echo = project.grpc.servers.default.echo
        call = client.echo.ServerStream(EchoRequest(text="a.wait"))
        reading = asyncio.ensure_future(read_all(call))
        async with asyncio.timeout(TIMEOUT):
            await echo.waiting.wait()
            await asyncio.sleep(0.2)
            self.assertEqual(get_points(project), [])
            echo.release.set()
            await reading

        self.assertGreaterEqual((await self.read_point(project)).sum, 0.2)

    async def test_the_buckets_are_of_the_config(self) -> None:
        default = GrpcOTelConfigs.GRPC_OTEL_DURATION_BUCKETS.default
        cases: tuple[tuple[dict[str, str], tuple[float, ...]], ...] = (
            ({}, default),
            ({"GRPC_OTEL_DURATION_BUCKETS": "0.1,1"}, (0.1, 1.0)),
        )
        for configs, expected in cases:
            with self.subTest(configs=configs):
                project, client = await self.start(ShopProject, **configs)
                await client.echo.Unary(EchoRequest(text="a"))
                point = await self.read_point(project)
                self.assertEqual(tuple(point.explicit_bounds), expected)


async def wait(call: "Awaitable[t.Any]") -> t.Any:
    return await call
