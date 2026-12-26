import contextlib
import importlib.util
import io
import os
import pathlib
import subprocess
import sys
import tempfile
import typing as t
import unittest
from unittest import mock

from google.longrunning import operations_pb2_grpc  # type: ignore[import-untyped]
from google.protobuf import descriptor_pb2
from ingots.defaults.cli import CommandRunner
from ingots.puer import Slot

from ingot_grpcio import GrpcProject
from ingot_grpcio.grpc.servers import DefaultGrpcServer
from ingot_grpcio.grpc.services import GrpcService, build_descriptor_set

from ..echo import EchoBinding, EchoGrpcServersUnit, EchoGrpcUnit, EchoProject, Ping
from ..proto import tst_pb2_grpc

# the wheel test installs the wheel alone, without the tools of development
HAS_PROTOC = importlib.util.find_spec("grpc_tools") is not None


class PingGrpcServer(DefaultGrpcServer):
    ping = GrpcService(tst_pb2_grpc.PingStub, Ping)


class TwoGrpcServersUnit(EchoGrpcServersUnit):
    ping = Slot(PingGrpcServer)


class TwoGrpcUnit(EchoGrpcUnit):
    servers = Slot(TwoGrpcServersUnit)


class TwoServersProject(EchoProject):
    grpc = Slot(TwoGrpcUnit)


def list_services(descriptor_set: descriptor_pb2.FileDescriptorSet) -> list[str]:
    return [
        f"{file.package}.{service.name}"
        for file in descriptor_set.file
        for service in file.service
    ]


class BuildTestCase(unittest.TestCase):
    def test_a_file_comes_once_after_its_imports_with_all_its_messages(self) -> None:
        # each imports files of google.protobuf, some of them twice over
        services: list[GrpcService[t.Any, t.Any]] = [
            EchoBinding.echo,
            GrpcService(operations_pb2_grpc.OperationsStub),
        ]
        descriptor_set = build_descriptor_set(services)
        seen: list[str] = []
        for file in descriptor_set.file:
            self.assertLessEqual(set(file.dependency), set(seen), file.name)
            seen.append(file.name)
        self.assertEqual(len(seen), len(set(seen)))
        self.assertIn("google/protobuf/any.proto", seen)
        [file] = [f for f in descriptor_set.file if f.name == "tests/proto/tst.proto"]
        self.assertEqual(
            [message.name for message in file.message_type],
            ["EchoRequest", "EchoReply"],
        )


class CommandTestCase(unittest.TestCase):
    @t.override
    def setUp(self) -> None:
        self.root = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.output = self.root / "api.binpb"
        self.enterContext(mock.patch.dict(os.environ, clear=True))

    def export(
        self, *argv: str, project_cls: type[GrpcProject] = TwoServersProject
    ) -> int:
        configs = ("IS_PRINT_CONFIGS=off", "IS_CONFIGURE_LOGGING=off")
        options = [part for config in configs for part in ("--config", config)]
        command = ["grpc", "export", *argv, "--output", str(self.output)]
        with contextlib.redirect_stderr(io.StringIO()):
            return CommandRunner(project_cls, [*options, *command]).run()

    def test_the_services_of_the_servers_chosen_are_exported(self) -> None:
        both = ["tst.Echo", "tst.Ping"]  # in the order of the file
        for servers, services in (
            ((), both),
            (("ping",), ["tst.Ping"]),
            (("ping", "default"), both),
        ):
            with self.subTest(servers), self.assertLogs("ingot_grpcio", "INFO") as logs:
                argv = [part for name in servers for part in ("--server", name)]
                self.assertEqual(self.export(*argv), 0)
                exported = descriptor_pb2.FileDescriptorSet.FromString(
                    self.output.read_bytes()
                )
                self.assertEqual(list_services(exported), services)
                self.assertIn(
                    f"exported {', '.join(services)} of "
                    f"{', '.join(servers or ('default', 'ping'))} to {self.output}",
                    logs.output[-1],
                )

    def test_an_unknown_server_fails(self) -> None:
        with self.assertLogs(level="ERROR") as logs:
            self.assertEqual(self.export("--server", "ping", "--server", "nope"), 1)
        self.assertIn("no server nope in grpc.servers: default, ping", logs.output[-1])
        self.assertFalse(self.output.exists())

    def test_servers_of_no_services_fail(self) -> None:
        with self.assertLogs(level="ERROR") as logs:
            self.assertEqual(self.export(project_cls=GrpcProject), 1)
        self.assertIn("nothing to export: no services in default", logs.output[-1])
        self.assertFalse(self.output.exists())

    @unittest.skipUnless(HAS_PROTOC, "no grpcio-tools to generate the code")
    def test_protoc_generates_an_sdk_of_what_is_served(self) -> None:
        with self.assertLogs("ingot_grpcio", "INFO"):
            self.assertEqual(self.export("--server", "default"), 0)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "grpc_tools.protoc",
                f"--descriptor_set_in={self.output}",
                f"--python_out={self.root}",
                f"--grpc_python_out={self.root}",
                "tests/proto/tst.proto",
            ],
            check=True,
            capture_output=True,
            cwd=self.root,
            timeout=60,
        )
        generated = (self.root / "tests/proto/tst_pb2_grpc.py").read_text()
        self.assertIn("class EchoStub", generated)
        self.assertNotIn("class PingStub", generated)
