import subprocess
import sys
import typing as t
import unittest
from unittest import mock

import grpc
from google.protobuf import descriptor_pb2
from grpc import aio
from grpc_reflection.v1alpha import reflection_pb2, reflection_pb2_grpc

from ..echo import serve

Request: t.TypeAlias = reflection_pb2.ServerReflectionRequest
Response: t.TypeAlias = reflection_pb2.ServerReflectionResponse


class ReflectionTestCase(unittest.IsolatedAsyncioTestCase):
    async def ask(self, request: Request, **configs: str) -> Response:
        """The answer of a server to a request, as a visual client asks it."""
        server = await serve(self, **configs)
        async with aio.insecure_channel(server.addresses[0]) as channel:
            stub = reflection_pb2_grpc.ServerReflectionStub(channel)
            call = stub.ServerReflectionInfo(iter([request]), timeout=5)
            [response] = [response async for response in call]
            return response

    async def test_a_server_lists_what_it_serves(self) -> None:
        response = await self.ask(
            Request(list_services=""), GRPC_DEFAULT_IS_REFLECTION="on"
        )
        self.assertEqual(
            {service.name for service in response.list_services_response.service},
            {"tst.Echo", "grpc.reflection.v1alpha.ServerReflection"},
        )

    async def test_a_file_tells_only_the_services_served(self) -> None:
        response = await self.ask(
            Request(file_containing_symbol="tst.Echo"), GRPC_DEFAULT_IS_REFLECTION="on"
        )
        files = [
            descriptor_pb2.FileDescriptorProto.FromString(data)
            for data in response.file_descriptor_response.file_descriptor_proto
        ]
        [file] = [file for file in files if file.name == "tests/proto/tst.proto"]
        # Ping of the same file is not served
        self.assertEqual([service.name for service in file.service], ["Echo"])
        self.assertEqual(
            [message.name for message in file.message_type],
            ["EchoRequest", "EchoReply"],
        )

    async def test_the_reflection_is_off_by_default(self) -> None:
        with self.assertRaises(aio.AioRpcError) as raised:
            await self.ask(Request(list_services=""))
        self.assertEqual(raised.exception.code(), grpc.StatusCode.UNIMPLEMENTED)


class ExtraTestCase(unittest.IsolatedAsyncioTestCase):
    async def test_without_the_extra_the_server_tells_how_to_install(self) -> None:
        name = "ingot_grpcio.grpc.servers.reflection"
        hidden = {"grpc_reflection": None, "grpc_reflection.v1alpha": None}
        with mock.patch.dict(sys.modules, hidden):  # import grpc_reflection fails
            sys.modules.pop(name, None)  # restored on exit
            with self.assertRaisesRegex(
                ImportError, r'pip install "ingot-grpcio\[reflection\]"$'
            ):
                await serve(self, GRPC_DEFAULT_IS_REFLECTION="on")

    def test_the_package_needs_no_extra_to_be_imported(self) -> None:
        # grpcio imports grpc_reflection itself when installed: check ours
        code = (
            "import sys, ingot_grpcio, ingot_grpcio.grpc.servers; "
            "print('ingot_grpcio.grpc.servers.reflection' in sys.modules)"
        )
        done = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        self.assertEqual(done.stdout, "False\n")
