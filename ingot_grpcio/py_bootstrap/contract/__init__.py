"""The contract of one gRPC service, its proto file, with its first RPC."""

__all__ = ("DESCRIPTION", "NEXT_STEPS", "Params")

import re

from ingots.py_bootstrap import Params as DomainParams
from py_bootstrap.params import Param, computed

DESCRIPTION = "The proto file of a gRPC service with its first RPC, and a test"

NEXT_STEPS = """
Generate the code of the contract: if `make proto` of the repository does not
find `@PARENT_DIR@@PYTHON_NAME@/v1/@PYTHON_NAME@.proto` itself, add it.

Add the other RPCs of the service as `rpc <Verb><Subject>`, each with its
own request and response (`<Rpc>Request`, `<Rpc>Response`), and the HTTP
mapping if the service has one.

Run `buf lint` on it: the service has no `Service` suffix on purpose.

Then build the servicer, `ingot-grpcio/servicer`: it goes into a package of
its own, the transport, never beside the contract package `@PARENT@.@PYTHON_NAME@`
of the same name.

A new package `@PARENT@` needs an `__init__.py` too.

Each new folder of tests up to `tests/` needs an `__init__.py`, or
`unittest discover` does not find the test.
"""


class Params(DomainParams):
    rpc = Param(
        pattern=r"[a-z][a-z0-9]*([-_][a-z0-9]+)*",
        cli_help="the verb and subject of the first RPC, as `get-order`",
    )

    @computed
    def rpc_class(self) -> str:
        return "".join(word.capitalize() for word in re.split(r"[-_]", self.rpc))
