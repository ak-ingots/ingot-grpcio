"""The servicer of a gRPC service, running the operation of its first RPC."""

__all__ = ("DESCRIPTION", "NEXT_STEPS", "Params")

import re

from ingots.py_bootstrap import DOTTED
from py_bootstrap.params import Param, computed

from ingot_grpcio.py_bootstrap import RpcParams

DESCRIPTION = "The servicer of a gRPC service with its binding, and a test"

NEXT_STEPS = """
`mypy` fails on the module until the project has what it runs. What is left:

- the operation `op_@RPC_PYTHON@ = Factory(...)` in the unit `@UNIT@`. It takes
  the request message as its parameters, as it is: until then `mypy` says
  `Cannot infer value of type parameter "ParametersType" of "run_operation"`.
  Make the operation take the request (an alias), or map the fields of the
  request to its parameters, and its result to the response;
- the binding in the server of the project:
  `class AppGrpcServer(@CLASS_NAME@GrpcBinding, DefaultGrpcServer)`;
- `_get_caller` of the servicer, if its calls are not anonymous ones.

The code of the contract `@CONTRACT@` must exist: run `make proto` after
`ingot-grpcio/contract`, before this one.

`@PARENT@` must not be the parent of the contract with the same name: a module
and a package of one name (the tool does not check it).

A new package `@PARENT@` needs an `__init__.py` too.

Each new folder of tests up to `tests/` needs an `__init__.py`, or
`unittest discover` does not find the test.
"""


class Params(RpcParams):
    parent = Param(
        pattern=rf"(?!grpc(\.|$)){DOTTED}",
        cli_help="the package the servicer goes into, dotted, a package of its "
        "own: the transport of the addon, "
        "`ingot_shop.contrib.transports.grpcio.order`, or `ingot_shop.grpc`; "
        "never the contract package with the same name (a module and a "
        "package of one name, not checked), nor one starting with `grpc`, "
        "which would hide grpcio",
    )
    contract = Param(
        pattern=DOTTED,
        cli_help="the package of the generated code, dotted, as "
        "`ingot_shop.api.order.v1`",
    )
    project = Param(
        pattern=rf"{DOTTED}\.[A-Z][A-Za-z0-9]*",
        cli_help="the dotted path of the project class, as "
        "`ingot_shop.project.ShopProject`",
    )
    unit = Param(
        pattern=r"[a-z_][a-z0-9_]*",
        cli_help="the attribute of the project holding the operations of the service",
    )

    @computed
    def project_module(self) -> str:
        module, _, _ = self.project.rpartition(".")
        return module

    @computed
    def project_class(self) -> str:
        _, _, class_name = self.project.rpartition(".")
        return class_name

    @computed
    def rpc_python(self) -> str:
        return "_".join(re.split(r"[-_]", self.rpc))
