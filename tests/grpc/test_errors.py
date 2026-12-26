import asyncio
import logging
import pickle
import typing as t
import unittest
from collections.abc import Iterator
from unittest import mock

import grpc
from google.rpc import error_details_pb2, status_pb2
from grpc import aio
from ingots.puer import Slot, create_entity
from ingots.testing import ProjectFixture, ProjectTestCase

from ingot_grpcio.grpc.errors import (
    BaseGrpcErrorPolicy,
    BaseStaticGrpcErrorPolicy,
    GrpcError,
    GrpcErrorsUnit,
)

from ..echo import (
    EchoGrpcClient,
    EchoGrpcErrorsUnit,
    EchoGrpcServer,
    EchoGrpcUnit,
    EchoProject,
    ShopClosed,
    ShopError,
    ShopErrorPolicy,
    connect,
    read_all,
    requests,
    serve,
)
from ..proto.tst_pb2 import EchoRequest


class CallTestCase(unittest.IsolatedAsyncioTestCase):
    """The exceptions of the RPCs, as a client of the server sees them."""

    @t.override
    async def asyncSetUp(self) -> None:
        self.server = await serve(self)
        self.echo = (await connect(self, self.server.addresses[0])).echo

    async def call(self, text: str) -> GrpcError:
        with self.assertRaises(GrpcError) as raised:
            await self.echo.Unary(EchoRequest(text=text), timeout=5)
        return raised.exception

    async def test_an_exception_is_answered_and_logged_by_its_policy(self) -> None:
        with self.assertLogs("ingot_grpcio", "DEBUG") as logs:
            error = await self.call("funds")
        self.assertEqual(error.code, grpc.StatusCode.FAILED_PRECONDITION)
        self.assertEqual((str(error), error.message), ("no funds on acc-1",) * 2)
        self.assertEqual(
            (error.domain, error.reason, error.metadata),
            ("shop.example.com", "INSUFFICIENT_FUNDS", {"account": "acc-1"}),
        )
        failure = error.find_detail(error_details_pb2.PreconditionFailure)
        self.assertEqual(failure and failure.violations[0].type, "FUNDS")
        self.assertIsNone(error.find_detail(error_details_pb2.RetryInfo))
        self.assertIsInstance(error.__cause__, aio.AioRpcError)
        self.assertEqual(
            logs.output,
            [
                # with no traceback
                "INFO:ingot_grpcio.grpc.errors.server_handler:/tst.Echo/Unary: "
                "InsufficientFunds('no funds on acc-1', 'acc-1'), "
                "shop.example.com/INSUFFICIENT_FUNDS",
                "DEBUG:ingot_grpcio.grpc.errors.client_handler:/tst.Echo/Unary: "
                "FAILED_PRECONDITION 'no funds on acc-1', "
                "shop.example.com/INSUFFICIENT_FUNDS",
            ],
        )

    async def test_an_exception_takes_the_policy_of_its_nearest_base(self) -> None:
        error = await self.call("closed")
        self.assertEqual((error.reason, error.message), ("SHOP", "closed till monday"))

    async def test_every_kind_of_rpc_answers_an_exception(self) -> None:
        with self.assertRaises(GrpcError) as raised:
            await self.echo.ClientStream(requests("funds"), timeout=5)
        self.assertEqual(raised.exception.reason, "INSUFFICIENT_FUNDS")
        for name, call in (
            ("server", self.echo.ServerStream(EchoRequest(text="a.funds"), timeout=5)),
            ("both", self.echo.BidiStream(requests("a", "funds"), timeout=5)),
        ):
            with self.subTest(name):
                replies = aiter(call)
                self.assertEqual((await anext(replies)).text, "a")
                with self.assertRaises(GrpcError) as raised:
                    await anext(replies)
                self.assertEqual(raised.exception.reason, "INSUFFICIENT_FUNDS")
                self.assertIsInstance(raised.exception.__cause__, aio.AioRpcError)

    async def test_an_unexpected_exception_tells_nothing(self) -> None:
        with self.assertLogs("ingot_grpcio", "ERROR") as logs:
            error = await self.call("boom")
            with self.assertRaises(GrpcError) as raised:
                call = self.echo.ServerStream(EchoRequest(text="boom"), timeout=5)
                await read_all(call)
        self.assertEqual(len(logs.output), 2)
        for output in logs.output:
            self.assertIn("RuntimeError('the secret of the server')", output)
            self.assertIn("Traceback", output)
        for failed in (error, raised.exception):
            self.assertEqual(failed.code, grpc.StatusCode.INTERNAL)
            self.assertEqual(failed.message, "internal error")
            self.assertEqual(
                (failed.domain, failed.reason), ("ingot_grpcio", "INTERNAL")
            )
            # the cause has all the client got, the metadata among it
            cause = t.cast(aio.AioRpcError, failed.__cause__)
            self.assertNotIn("secret", f"{cause!r} {cause.trailing_metadata()}")

    async def test_the_debug_info_tells_the_traceback(self) -> None:
        server = await serve(self, GRPC_DEFAULT_IS_SEND_DEBUG_INFO="on")
        self.echo = (await connect(self, server.addresses[0])).echo
        with self.assertLogs("ingot_grpcio", "ERROR"):
            error = await self.call("boom")
        self.assertEqual(error.message, "internal error")
        info = error.find_detail(error_details_pb2.DebugInfo)
        self.assertEqual(info and info.detail, "RuntimeError: the secret of the server")
        self.assertIn("in answer", info.stack_entries[-1] if info else "")

    async def test_an_abort_of_an_rpc_passes_as_it_is(self) -> None:
        with self.assertNoLogs(level="INFO"):
            error = await self.call("abort")
            call = self.echo.ServerStream(EchoRequest(text="abort"), timeout=5)
            with self.assertRaises(GrpcError) as raised:
                await read_all(call)
        for failed in (error, raised.exception):
            self.assertEqual(failed.code, grpc.StatusCode.NOT_FOUND)
            self.assertEqual((failed.message, failed.reason), ("gone", ""))


class DenyingInterceptor(aio.ServerInterceptor):
    @t.override
    async def intercept_service(self, continuation: t.Any, details: t.Any) -> t.Any:
        if dict(details.invocation_metadata).get("by") == "task":
            task = asyncio.ensure_future(asyncio.sleep(5))
            task.cancel()
            await task
        raise ShopClosed("closed till monday")


class DenyingGrpcServer(EchoGrpcServer):
    @t.override
    def _iter_interceptors(self) -> Iterator[aio.ServerInterceptor]:
        yield from super()._iter_interceptors()
        yield DenyingInterceptor()


class BrokenPolicy(ShopErrorPolicy):
    EXCEPTION = ShopClosed
    REASON = "CLOSED"

    @t.override
    def _get_metadata(self, error: Exception) -> dict[str, str]:
        raise RuntimeError("the secret of the policy")


class BrokenErrorsUnit(EchoGrpcErrorsUnit):
    closed = Slot(BrokenPolicy)


class BrokenGrpcUnit(EchoGrpcUnit):
    errors = Slot(BrokenErrorsUnit)


class BrokenProject(EchoProject):
    grpc = Slot(BrokenGrpcUnit)


class ServerFailuresTestCase(unittest.IsolatedAsyncioTestCase):
    async def fail_each_kind(
        self, client: EchoGrpcClient, text: str
    ) -> list[GrpcError]:
        request, errors = EchoRequest(text=text), []
        for call in (
            client.echo.Unary(request, timeout=2),
            client.echo.ClientStream(requests(text), timeout=2),
            read_all(client.echo.ServerStream(request, timeout=2)),
            read_all(client.echo.BidiStream(requests(text), timeout=2)),
        ):
            with self.assertRaises(GrpcError) as raised:
                await call
            errors.append(raised.exception)
        return errors

    async def test_an_exception_of_an_interceptor_is_answered(self) -> None:
        project = (await serve(self)).project
        server = await create_entity(DenyingGrpcServer, project)
        client = await connect(self, server.addresses[0])
        for error in await self.fail_each_kind(client, "a"):
            self.assertEqual((error.reason, str(error)), ("SHOP", "closed till monday"))

        # nor is a request waited for
        slow = client.echo.BidiStream(timeout=2)
        with self.assertRaises(GrpcError) as raised:
            await slow.read()
        self.assertEqual(raised.exception.reason, "SHOP")

    async def test_an_interceptor_awaiting_a_cancelled_task_is_answered(self) -> None:
        project = (await serve(self)).project
        server = await create_entity(DenyingGrpcServer, project)
        client = await connect(self, server.addresses[0])
        with (
            self.assertLogs("ingot_grpcio", "ERROR"),
            self.assertRaises(GrpcError) as raised,
        ):
            await client.echo.Unary(
                EchoRequest(text="a"), timeout=2, metadata=(("by", "task"),)
            )
        self.assertEqual(raised.exception.code, grpc.StatusCode.INTERNAL)

    async def test_a_policy_giving_no_failure_is_internal(self) -> None:
        for number in (0, 99):
            status = status_pb2.Status(code=number, message="the secret")
            with (
                self.subTest(number),
                mock.patch.object(ShopErrorPolicy, "_encode", return_value=status),
                self.assertLogs("ingot_grpcio", "ERROR"),
            ):
                client = await connect(self, (await serve(self)).addresses[0])
                with self.assertRaises(GrpcError) as raised:
                    await client.echo.Unary(EchoRequest(text="closed"), timeout=2)
                self.assertEqual(raised.exception.code, grpc.StatusCode.INTERNAL)
                self.assertEqual(raised.exception.message, "internal error")

    async def test_a_policy_that_fails_tells_nothing(self) -> None:
        server = await serve(self, BrokenProject)
        client = await connect(self, server.addresses[0])
        with self.assertLogs("ingot_grpcio", "ERROR") as logs:
            for error in await self.fail_each_kind(client, "closed"):
                self.assertEqual(error.code, grpc.StatusCode.INTERNAL)
                self.assertEqual(error.message, "internal error")
        self.assertIn("the secret of the policy", logs.output[0])

    async def test_a_cancellation_of_a_task_of_the_rpc_is_answered(self) -> None:
        client = await connect(self, (await serve(self)).addresses[0])
        with self.assertLogs("ingot_grpcio", "ERROR"):
            for error in await self.fail_each_kind(client, "task"):
                self.assertEqual(error.code, grpc.StatusCode.INTERNAL)


class GrpcErrorTestCase(unittest.TestCase):
    def test_an_unknown_code_is_unknown(self) -> None:
        error = GrpcError.from_status(status_pb2.Status(code=99, message="m"))
        self.assertEqual(error.code, grpc.StatusCode.UNKNOWN)

    def test_the_error_pickles(self) -> None:
        error = GrpcError.from_status(status_pb2.Status(code=10, message="m"))
        copy = pickle.loads(pickle.dumps(error))
        self.assertEqual((copy.message, copy.code), ("m", grpc.StatusCode.ABORTED))


class ShopClosedPolicy(BaseGrpcErrorPolicy):
    """A strategy of its own: the reason depends on the exception."""

    EXCEPTION = ShopClosed
    LOG_LEVEL = logging.WARNING
    LOG_EXC_INFO = True

    @t.override
    def _encode(self, error: Exception) -> status_pb2.Status:
        info = error_details_pb2.ErrorInfo(domain="shop", reason=str(error).upper())
        status = status_pb2.Status(code=grpc.StatusCode.ABORTED.value[0])
        status.details.add().Pack(info)
        return status


class ShopClosedErrorsUnit(EchoGrpcErrorsUnit):
    closed = Slot(ShopClosedPolicy)


class ShopClosedGrpcUnit(EchoGrpcUnit):
    errors = Slot(ShopClosedErrorsUnit)


class ShopClosedProject(EchoProject):
    grpc = Slot(ShopClosedGrpcUnit)


class PolicyTestCase(ProjectTestCase):
    project = ProjectFixture(ShopClosedProject)

    def test_a_policy_of_its_own_chooses_the_status_and_the_log(self) -> None:
        handler = self.project.grpc.errors.server_handler
        for reason in ("STRIKE", "HOLIDAY"):
            with self.subTest(reason), self.assertLogs("ingot_grpcio") as logs:
                error = ShopClosed(reason.lower())
                sent = GrpcError.from_status(handler.handle(error, "/tst.Echo/Unary"))
                self.assertEqual(
                    (sent.code, sent.reason), (grpc.StatusCode.ABORTED, reason)
                )
                [record] = logs.records
                self.assertEqual(record.levelno, logging.WARNING)
                self.assertEqual(record.exc_info and record.exc_info[1], error)

    def test_a_policy_without_an_exception_is_a_base_of_others(self) -> None:
        class AppPolicy(BaseStaticGrpcErrorPolicy):
            DOMAIN = "app"

        policy = create_entity(AppPolicy, self.project)
        self.assertRegex(repr(policy), r"^<\S*AppPolicy app/->$")
        with self.assertRaisesRegex(
            TypeError, r"BadErrorsUnit.app: .*AppPolicy declares no EXCEPTION$"
        ):

            class BadErrorsUnit(GrpcErrorsUnit):
                app = Slot(AppPolicy)

    def test_a_policy_with_an_exception_declares_its_status(self) -> None:
        with self.assertRaisesRegex(TypeError, r"Bad declares no CODE, REASON$"):

            class Bad(BaseStaticGrpcErrorPolicy):
                EXCEPTION = ShopError
                DOMAIN = "shop.example.com"

    def test_the_exception_of_a_policy_is_an_exception_class(self) -> None:
        for exception in ("x", int, KeyboardInterrupt):
            with (
                self.subTest(exception),
                self.assertRaisesRegex(TypeError, r"Bad.EXCEPTION: .* is no exception"),
            ):

                class Bad(BaseGrpcErrorPolicy):
                    EXCEPTION = exception  # type: ignore[assignment]

    def test_an_exception_has_one_policy(self) -> None:
        class OtherShopErrorPolicy(ShopErrorPolicy):
            REASON = "OTHER"

        with self.assertRaisesRegex(
            TypeError, r"BadErrorsUnit: ShopError has both shop and other$"
        ):

            class BadErrorsUnit(EchoGrpcErrorsUnit):
                other = Slot(OtherShopErrorPolicy)

    def test_a_domain_and_reason_have_one_policy(self) -> None:
        class ClosedPolicy(ShopErrorPolicy):
            EXCEPTION = ShopClosed

        with self.assertRaisesRegex(
            TypeError, r"BadErrorsUnit: shop.example.com/SHOP has both shop and closed$"
        ):

            class BadErrorsUnit(EchoGrpcErrorsUnit):
                closed = Slot(ClosedPolicy)
