import contextlib
import io
import os
import typing as t
import unittest
from unittest import mock

from ingots.defaults.cli import CommandRunner

import ingot_grpcio
from ingot_grpcio.__main__ import main


class ProjectTestCase(unittest.TestCase):
    @t.override
    def setUp(self) -> None:
        self.enterContext(mock.patch.dict(os.environ, clear=True))
        # the logging is not under test: keep the handlers of the test run
        self.enterContext(mock.patch("logging.config.dictConfig"))

    def run_project(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = CommandRunner(
                ingot_grpcio.GrpcProject, ["--config", "IS_PRINT_CONFIGS=off", *argv]
            ).run()
        return code, out.getvalue()

    def test_the_configs_of_the_addon_are_read(self) -> None:
        os.environ["INGOT_GRPC_LOGGING_LEVEL"] = "debug"
        code, out = self.run_project("settings", "list")
        self.assertEqual(code, 0)
        self.assertIn("GRPC_LOGGING_LEVEL = DEBUG\n", out)

    def test_the_logging_has_the_logger_of_the_addon(self) -> None:
        code, out = self.run_project(
            "--config", "GRPC_LOGGING_LEVEL=warning", "logging", "info"
        )
        self.assertEqual(code, 0)
        # its records are written once, not by the root logger too
        self.assertIn(
            "        ingot_grpcio:\n            level: 30\n"
            "            handlers: ['default']\n            propagate: False\n",
            out,
        )
        # beside the loggers of the defaults
        self.assertIn("        ingots:\n            level: 20\n", out)

    def test_the_addon_runs_on_its_own(self) -> None:
        os.environ["INGOT_IS_PRINT_CONFIGS"] = "off"
        with (
            mock.patch("sys.argv", ["ingot_grpcio", "logging", "info"]),
            contextlib.redirect_stdout(io.StringIO()) as out,
            self.assertRaises(SystemExit) as exit,
        ):
            main()
        self.assertEqual(exit.exception.code, 0)
        self.assertIn("ingot_grpcio:", out.getvalue())
