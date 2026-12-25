"""A project that runs gRPC: the settings, the logging, the gRPC unit and the
project of an application or a package, over `ingots/project`."""

__all__ = ("DESCRIPTION", "INCLUDES", "NEXT_STEPS", "Params")

from py_bootstrap import params

DESCRIPTION = (
    "A project that serves gRPC: its settings, logging and gRPC units, the "
    "project, an entry point and a test; with no name, a flat application"
)

INCLUDES = ["ingots/project"]

NEXT_STEPS = """
The server of the project is the component `grpc.servers.default`; it
listens on `GRPC_DEFAULT_PORT`, with the prefix of the project, and says
it serves nothing until it extends a binding of a service: see
`ingot-grpcio/servicer`; the command to run it is the one below, with
`components run-forever --component grpc.servers.default` after it.
"""


class Params(params.Params):
    """Everything comes from `ingots/project`."""
