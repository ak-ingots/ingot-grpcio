import typing as t
import unittest
from unittest import mock

import grpc
from grpc import aio
from ingots.defaults.operations import (
    BaseOperation,
    Caller,
    OperationMetadata,
    OperationPermissionsError,
    OperationsOwner,
    PermissionFlags,
    Permissions,
    PermissionsSlot,
)
from ingots.puer import Factory, Slot, Unit, create_entity
from ingots.testing import ProjectFixture

from ingot_grpcio.grpc.errors import GrpcError
from ingot_grpcio.grpc.services import GrpcService

from ..echo import (
    Context,
    Echo,
    EchoGrpcServer,
    EchoGrpcServersUnit,
    EchoGrpcUnit,
    EchoProject,
    connect,
    serve,
)
from ..proto import tst_pb2_grpc
from ..proto.tst_pb2 import EchoReply, EchoRequest


class GreetOperation(BaseOperation[str, str]):
    """Greets the caller it runs for, who may greet."""

    parent: "GreetingUnit"

    @t.override
    def _get_permissions(self) -> Permissions:
        permissions = self.parent.permissions
        return permissions(permissions.flags.CAN_GREET)

    @t.override
    async def _run(self, parameters: str, metadata: OperationMetadata) -> str:
        return f"{parameters}, {metadata.caller.uid}"


class GreetingUnit(OperationsOwner, Unit):
    class Flags(PermissionFlags):
        CAN_GREET = 1 << 0

    permissions = PermissionsSlot(Flags)

    op_greet = Factory(GreetOperation)


class AnonymousEcho(Echo):
    project: "GreetingProject"

    @t.override
    async def Unary(self, request: EchoRequest, context: Context) -> EchoReply:
        greet = self.project.greeting.op_greet
        return EchoReply(text=await self.run_operation(greet, request.text, context))


class GreetingEcho(AnonymousEcho):
    @t.override
    async def _get_caller(self, context: aio.ServicerContext[t.Any, t.Any]) -> Caller:
        metadata = dict(context.invocation_metadata() or ())
        may_greet = Permissions({"greeting": GreetingUnit.Flags.CAN_GREET})
        return Caller(uid=str(metadata["caller"]), permissions=may_greet)


class GreetingGrpcServer(EchoGrpcServer):
    echo = GrpcService(tst_pb2_grpc.EchoStub, GreetingEcho)


class GreetingGrpcServersUnit(EchoGrpcServersUnit):
    default = Slot(GreetingGrpcServer)


class GreetingGrpcUnit(EchoGrpcUnit):
    servers = Slot(GreetingGrpcServersUnit)


class GreetingProject(EchoProject):
    grpc = Slot(GreetingGrpcUnit)
    greeting = Slot(GreetingUnit)


class CallerTestCase(unittest.IsolatedAsyncioTestCase):
    async def test_an_operation_runs_for_the_caller_its_call_tells(self) -> None:
        server = await serve(self, GreetingProject)
        client = await connect(self, server.addresses[0])
        for caller in ("alice", "bob"):
            reply = await client.echo.Unary(
                EchoRequest(text="hi"), metadata=(("caller", caller),), timeout=5
            )
            self.assertEqual(reply.text, f"hi, {caller}")

    async def test_a_caller_refused_is_told_with_nothing_of_the_operation(
        self,
    ) -> None:
        class RefusedEcho(GreetingEcho):
            @t.override
            async def _get_caller(self, context: Context) -> Caller:
                return Caller(uid="mallory")

        class RefusedGrpcServer(GreetingGrpcServer):
            echo = GrpcService(tst_pb2_grpc.EchoStub, RefusedEcho)

        class RefusedGrpcServersUnit(GreetingGrpcServersUnit):
            default = Slot(RefusedGrpcServer)

        class RefusedGrpcUnit(GreetingGrpcUnit):
            servers = Slot(RefusedGrpcServersUnit)

        class RefusedProject(GreetingProject):
            grpc = Slot(RefusedGrpcUnit)

        server = await serve(self, RefusedProject)
        client = await connect(self, server.addresses[0])
        with (
            self.assertLogs("ingot_grpcio.grpc.errors.server_handler") as logs,
            self.assertRaises(GrpcError) as raised,
        ):
            await client.echo.Unary(EchoRequest(text="hi"), timeout=5)
        error = raised.exception
        self.assertEqual(error.code, grpc.StatusCode.PERMISSION_DENIED)
        self.assertEqual(
            (error.message, error.domain, error.reason, error.metadata),
            ("permission denied", "ingot_grpcio", "PERMISSION_DENIED", {}),
        )
        # an answer of the API, not a fault of the server
        self.assertEqual([record.levelname for record in logs.records], ["INFO"])
        self.assertIsNone(logs.records[0].exc_info)

    async def test_a_caller_no_one_tells_is_anonymous_and_may_nothing(self) -> None:
        project = await ProjectFixture(GreetingProject).create(self)
        servicer = create_entity(AnonymousEcho, project)
        with (
            self.assertLogs("ingots.defaults.operations", "INFO"),
            self.assertRaises(OperationPermissionsError) as raised,
        ):
            await servicer.Unary(EchoRequest(text="hi"), mock.Mock())
        self.assertEqual(raised.exception.caller, Caller(uid="anonymous"))
