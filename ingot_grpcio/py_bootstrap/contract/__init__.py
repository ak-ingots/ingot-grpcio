"""The contract of one gRPC service, its proto file, with its first RPC."""

__all__ = ("DESCRIPTION", "NEXT_STEPS", "Params")

from ingot_grpcio.py_bootstrap import RpcParams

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


Params = RpcParams
