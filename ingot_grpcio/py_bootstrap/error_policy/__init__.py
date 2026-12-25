"""The policy of an exception of the domain, the status it answers with."""

__all__ = ("DESCRIPTION", "NEXT_STEPS", "Params")

import re

import grpc
from ingots.py_bootstrap import DOTTED
from ingots.py_bootstrap import Params as PartParams
from py_bootstrap.params import Param
from py_bootstrap.params import Params as BaseParams
from py_bootstrap.params import computed

DESCRIPTION = "The policy of an exception, the status it answers with, and a test"

NEXT_STEPS = """
Put it in a slot of the errors unit of the application, a subclass of
`GrpcErrorsUnit`, with a name that is not `internal`, `server_handler` nor
`client_handler`:

    @PYTHON_NAME@ = Slot(@CLASS_NAME@ErrorPolicy)

An exception class has one policy, and a domain with a reason has one: a
second policy for `@EXCEPTION_CLASS@`, or for `@ERROR_DOMAIN@/@REASON@`, in that unit
raises a `TypeError` when the class is created.

The unit is the slot `errors` of the subclass of `GrpcUnit` of the
application, the slot `grpc` of its project:

    errors = Slot(<the errors unit>)

A new package `@PARENT@` needs an `__init__.py` too.

Each new folder of tests up to `tests/` needs an `__init__.py`, or
`unittest discover` does not find the test.
"""

# OK is no error: a status with it carries none
CODES = "|".join(code.name for code in grpc.StatusCode if code != grpc.StatusCode.OK)

UPPER_SNAKE = r"[A-Z][A-Z0-9]*(_[A-Z0-9]+)*"


def default_reason(params: BaseParams) -> str:
    """The class of the exception in UPPER_SNAKE: `OrderFailedError` is
    `ORDER_FAILED_ERROR`."""
    words = re.sub(
        r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])",
        "_",
        params["exception"].rpartition(".")[2],
    )
    return words.upper()


class Params(PartParams):
    exception = Param(
        pattern=rf"{DOTTED}\.[A-Z][A-Za-z0-9]*",
        cli_help="the exception it encodes, as `ingot_shop.errors.OrderFailedError`",
    )
    code = Param(
        "FAILED_PRECONDITION",
        pattern=CODES,
        cli_help="the name of the status code of grpc the call ends with",
    )
    error_domain = Param(
        pattern=r"[a-z][a-z0-9_-]*(\.[a-z0-9][a-z0-9_-]*)*",
        cli_help="the domain of the `ErrorInfo`, as `shop.example.com`",
    )
    reason = Param(
        default_reason,
        pattern=UPPER_SNAKE,
        cli_help="the reason of the `ErrorInfo`, the exception class in UPPER_SNAKE "
        "by default",
    )

    @computed
    def exception_module(self) -> str:
        return self.exception.rpartition(".")[0]

    @computed
    def exception_class(self) -> str:
        return self.exception.rpartition(".")[2]
