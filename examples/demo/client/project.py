"""The project of a client of the echo: the client of ingot-grpcio of the app."""

from ingots.puer import Slot

from ingot_grpcio import GrpcProject
from ingot_grpcio.grpc import GrpcUnit
from ingot_grpcio.grpc.clients import DefaultGrpcClient, GrpcClientsUnit
from ingot_grpcio.grpc.services import GrpcService

from echo.v1 import echo_pb2_grpc


class EchoGrpcClient(DefaultGrpcClient):
    """The client of the echo of the application."""

    echo = GrpcService(echo_pb2_grpc.EchoServiceStub)


class EchoGrpcClientsUnit(GrpcClientsUnit):
    default = Slot(EchoGrpcClient)


class EchoClientGrpcUnit(GrpcUnit):
    clients = Slot(EchoGrpcClientsUnit)


class EchoClientProject(GrpcProject):
    env_configs_prefix = "ECHO_TEST"
    grpc = Slot(EchoClientGrpcUnit)
