"""The services a server or a client has, checked when its class is created."""

import unittest

from ingot_grpcio.grpc.clients import DefaultGrpcClient
from ingot_grpcio.grpc.servers import DefaultGrpcServer
from ingot_grpcio.grpc.services import GrpcService, GrpcServicer

from ..echo import Echo, EchoBinding, EchoGrpcServer, EchoProject, Ping
from ..proto import tst_pb2_grpc
from ..proto.tst_pb2 import EchoRequest


class PingBinding:
    ping = GrpcService(tst_pb2_grpc.PingStub, Ping)


def list_names(server_cls: type[DefaultGrpcServer]) -> list[str]:
    return [service.name for service in server_cls.grpc_services_iter()]


class ServiceTestCase(unittest.TestCase):
    def test_a_stub_is_one_grpcio_generates(self) -> None:
        for stub in (EchoRequest, tst_pb2_grpc.EchoServicer, lambda channel: None):
            with (
                self.subTest(stub),
                self.assertRaisesRegex(
                    LookupError, r"is not a stub that grpcio generates$"
                ),
            ):
                GrpcService(stub)  # type: ignore[arg-type]

    def test_a_servicer_extends_the_generated_base_of_the_service(self) -> None:
        with self.assertRaisesRegex(
            TypeError,
            r"^<GrpcService tst.Echo>: the servicer Ping does not extend "
            r"EchoServicer$",
        ):
            GrpcService(tst_pb2_grpc.EchoStub, Ping)

    def test_a_servicer_is_a_servicer_of_the_addon(self) -> None:
        with self.assertRaisesRegex(
            TypeError, r"the servicer <class .*EchoServicer'> is no GrpcServicer$"
        ):
            GrpcService(
                tst_pb2_grpc.EchoStub, tst_pb2_grpc.EchoServicer  # type: ignore
            )

    def test_a_contract_alone_builds_no_servicer(self) -> None:
        contract = GrpcService(tst_pb2_grpc.EchoStub)
        with self.assertRaisesRegex(
            LookupError, r"^<GrpcService tst.Echo> has no servicer: nothing"
        ):
            contract.build_servicer(EchoProject())

    def test_a_service_keeps_its_name(self) -> None:
        service = GrpcService(tst_pb2_grpc.EchoStub, Echo)
        with self.assertRaisesRegex(
            TypeError, r"Bad.other: <GrpcService tst.Echo> is already echo$"
        ):

            class Bad:
                echo = service
                other = service


class BindingTestCase(unittest.TestCase):
    def test_the_services_come_in_the_order_of_the_bindings(self) -> None:
        class PingEchoServer(PingBinding, EchoBinding, DefaultGrpcServer):
            pass

        class EchoPingServer(EchoBinding, PingBinding, DefaultGrpcServer):
            pass

        self.assertEqual(list_names(PingEchoServer), ["ping", "echo"])
        self.assertEqual(list_names(EchoPingServer), ["echo", "ping"])

    def test_an_attribute_hides_a_service_of_a_base_after_it_only(self) -> None:
        class NoEcho:
            echo = None

        class PingServer(PingBinding, NoEcho, EchoGrpcServer):  # type: ignore
            pass

        class EchoServer(EchoBinding, NoEcho, DefaultGrpcServer):  # type: ignore
            pass

        self.assertEqual(list_names(PingServer), ["ping"])
        self.assertEqual(list_names(EchoServer), ["echo"])

    def test_a_service_is_given_once(self) -> None:
        with self.assertRaisesRegex(
            TypeError, r"\bBad: 'tst.Echo' is in both other and echo$"
        ):

            class Bad(EchoGrpcServer):
                other = GrpcService(tst_pb2_grpc.EchoStub, Echo)

    def test_a_server_refuses_a_contract_with_no_servicer(self) -> None:
        with self.assertRaisesRegex(
            TypeError, r"\bBad.echo: <GrpcService tst.Echo> has no servicer to serve$"
        ):

            class Bad(DefaultGrpcServer):
                echo = GrpcService(tst_pb2_grpc.EchoStub)


class ReplacementTestCase(unittest.TestCase):
    def test_a_replacement_refines_the_servicer_of_a_service(self) -> None:
        class LoudEcho(Echo):
            pass

        class LoudServer(PingBinding, EchoGrpcServer):
            echo = GrpcService(tst_pb2_grpc.EchoStub, LoudEcho)

        self.assertIs(LoudServer.echo.servicer_cls, LoudEcho)
        self.assertEqual(list_names(LoudServer), ["echo", "ping"])

    def test_a_replacement_implements_a_contract(self) -> None:
        class ContractBinding:
            echo = GrpcService(tst_pb2_grpc.EchoStub)

        class EchoServer(ContractBinding, DefaultGrpcServer):
            echo = GrpcService(tst_pb2_grpc.EchoStub, Echo)  # type: ignore

        self.assertIs(EchoServer.echo.servicer_cls, Echo)

    def test_a_replacement_keeps_the_contract(self) -> None:
        with self.assertRaisesRegex(
            TypeError,
            r"\bBad.echo: <GrpcService tst.Ping> replaces another service, "
            r"<GrpcService tst.Echo>$",
        ):

            class Bad(EchoGrpcServer):
                echo = GrpcService(tst_pb2_grpc.PingStub, Ping)  # type: ignore

    def test_a_replacement_extends_the_servicer(self) -> None:
        class OtherEcho(GrpcServicer, tst_pb2_grpc.EchoServicer):
            pass

        with self.assertRaisesRegex(
            TypeError, r"\bBad.echo: the servicer \S*OtherEcho does not extend Echo$"
        ):

            class Bad(EchoGrpcServer):
                # mypy sees it too: the servicer is no Echo
                echo = GrpcService(
                    tst_pb2_grpc.EchoStub, OtherEcho  # type: ignore[type-abstract]
                )  # type: ignore[assignment]

    def test_a_replacement_drops_no_servicer(self) -> None:
        class Client(EchoBinding, DefaultGrpcClient):
            pass

        with self.assertRaisesRegex(
            TypeError, r"\bBad.echo: the servicer None does not extend Echo$"
        ):

            class Bad(Client):
                echo = GrpcService(tst_pb2_grpc.EchoStub)
