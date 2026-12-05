"""
The commands of the echo, from its root: ``python . components run-forever
--component grpc.servers.default`` serves it.
"""

import sys

from ingots.defaults.cli import CommandRunner
from ingots.defaults.logging import configure_startup_logging

from project import EchoProject


def main() -> None:
    configure_startup_logging()
    sys.exit(CommandRunner(EchoProject).run())


if __name__ == "__main__":
    main()
