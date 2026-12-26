"""
An application of the contract of ``tests/proto``: its server answers a text
back, and :func:`answer` tells the texts that fail or wait. A server and its
client are of two projects, as in two processes.
"""

import asyncio
import functools
import typing as t
import unittest
from collections.abc import AsyncIterator, Iterator

import grpc
from google.protobuf.message import Message
from google.rpc import error_details_pb2
from grpc import aio
from ingots.puer import Slot
from ingots.testing import ProjectFixture

from ingot_grpcio import GrpcProject
from ingot_grpcio.grpc import GrpcUnit
from ingot_grpcio.grpc.clients import DefaultGrpcClient, GrpcClientsUnit
from ingot_grpcio.grpc.errors import BaseStaticGrpcErrorPolicy, GrpcErrorsUnit
from ingot_grpcio.grpc.servers import DefaultGrpcServer, GrpcServersUnit
from ingot_grpcio.grpc.services import GrpcService, GrpcServicer

from .proto import tst_pb2_grpc
from .proto.tst_pb2 import EchoReply, EchoRequest

Context: t.TypeAlias = aio.ServicerContext[EchoRequest, EchoReply]


class ShopError(Exception):
    pass


class ShopClosed(ShopError):
    pass


class InsufficientFunds(ShopError):
    args: tuple[str, str]

    @property
    def account(self) -> str:
        return self.args[1]

    @t.override
    def __str__(self) -> str:
        return self.args[0]


class ShopErrorPolicy(BaseStaticGrpcErrorPolicy):
    EXCEPTION = ShopError
    CODE = grpc.StatusCode.UNAVAILABLE
    DOMAIN = "shop.example.com"
    REASON = "SHOP"


class InsufficientFundsPolicy(BaseStaticGrpcErrorPolicy):
    EXCEPTION = InsufficientFunds
    CODE = grpc.StatusCode.FAILED_PRECONDITION
    DOMAIN = "shop.example.com"
    REASON = "INSUFFICIENT_FUNDS"

    @t.override
    def _get_metadata(self, error: Exception) -> dict[str, str]:
        assert isinstance(error, InsufficientFunds)
        return {"account": error.account}

    @t.override
    def _iter_details(self, error: Exception) -> Iterator[Message]:
        violation = error_details_pb2.PreconditionFailure.Violation(type="FUNDS")
        yield error_details_pb2.PreconditionFailure(violations=[violation])


class Echo(GrpcServicer, tst_pb2_grpc.EchoServicer):
    # of the text "wait": the call is in progress, may finish, was cancelled
    waiting = functools.cached_property(lambda self: asyncio.Event())
    release = functools.cached_property(lambda self: asyncio.Event())
    cancelled = functools.cached_property(lambda self: asyncio.Event())

    async def answer(self, text: str, context: Context) -> EchoReply:
        match text:
            case "funds":
                raise InsufficientFunds("no funds on acc-1", "acc-1")
            case "closed":
                raise ShopClosed("closed till monday")
            case "boom":
                raise RuntimeError("the secret of the server")
            case "abort":
                await context.abort(grpc.StatusCode.NOT_FOUND, "gone")
            case "task":
                task = asyncio.ensure_future(asyncio.sleep(5))
                task.cancel()
                await task
            case "odd":  # as another server may send
                context.set_trailing_metadata(
                    (("grpc-status-details-bin", b"\xff\xff"),)
                )
                context.set_code(grpc.StatusCode.ABORTED)
                context.set_details("odd")
            case "wait":
                self.waiting.set()
                try:
                    await asyncio.wait_for(self.release.wait(), 5)
                except asyncio.CancelledError:
                    self.cancelled.set()
                    raise
        return EchoReply(text=text)

    @t.override
    async def Unary(self, request: EchoRequest, context: Context) -> EchoReply:
        context.set_trailing_metadata((("served-by", "echo"),))
        return await self.answer(request.text, context)

    @t.override
    async def ClientStream(
        self, request_iterator: AsyncIterator[EchoRequest], context: Context
    ) -> EchoReply:
        texts = [request.text async for request in request_iterator]
        return await self.answer(".".join(texts), context)

    @t.override
    async def ServerStream(
        self, request: EchoRequest, context: Context
    ) -> AsyncIterator[EchoReply]:
        for text in request.text.split("."):
            yield await self.answer(text, context)

    @t.override
    async def BidiStream(
        self, request_iterator: AsyncIterator[EchoRequest], context: Context
    ) -> AsyncIterator[EchoReply]:
        async for request in request_iterator:
            yield await self.answer(request.text, context)


class Ping(GrpcServicer, tst_pb2_grpc.PingServicer):
    @t.override
    async def Ping(self, request: EchoRequest, context: t.Any) -> EchoReply:
        return EchoReply(text="pong")


class EchoBinding:
    echo = GrpcService(tst_pb2_grpc.EchoStub, Echo)


class EchoGrpcServer(EchoBinding, DefaultGrpcServer):
    pass


class EchoGrpcClient(EchoBinding, DefaultGrpcClient):
    # a contract alone: the server does not serve it
    ping = GrpcService(tst_pb2_grpc.PingStub)


class EchoGrpcErrorsUnit(GrpcErrorsUnit):
    shop = Slot(ShopErrorPolicy)
    insufficient_funds = Slot(InsufficientFundsPolicy)


class EchoGrpcServersUnit(GrpcServersUnit):
    default = Slot(EchoGrpcServer)


class EchoGrpcClientsUnit(GrpcClientsUnit):
    default = Slot(EchoGrpcClient)


class EchoGrpcUnit(GrpcUnit):
    errors = Slot(EchoGrpcErrorsUnit)
    servers = Slot(EchoGrpcServersUnit)
    clients = Slot(EchoGrpcClientsUnit)


class EchoProject(GrpcProject):
    grpc = Slot(EchoGrpcUnit)


async def serve(
    case: unittest.IsolatedAsyncioTestCase,
    project_cls: type[EchoProject] = EchoProject,
    /,
    **configs: str,
) -> EchoGrpcServer:
    """The server of a project of its own, on a port the system chose."""
    local = {"GRPC_DEFAULT_LISTEN_HOST": "127.0.0.1", "GRPC_DEFAULT_PORT": "0"}
    fixture = ProjectFixture(project_cls, configs={**local, **configs})
    project = await fixture.create(case)
    return await project.grpc.servers.default


async def connect(
    case: unittest.IsolatedAsyncioTestCase, address: str
) -> EchoGrpcClient:
    """The client of a project of its own, configured to call ``address``."""
    host, port = address.rsplit(":", 1)
    configs = {"GRPC_DEFAULT_HOST": host, "GRPC_DEFAULT_PORT": port}
    project = await ProjectFixture(EchoProject, configs=configs).create(case)
    return await project.grpc.clients.default


async def requests(*texts: str) -> AsyncIterator[EchoRequest]:
    for text in texts:
        yield EchoRequest(text=text)


async def read_all(replies: t.Any) -> list[str]:
    return [reply.text async for reply in replies]
