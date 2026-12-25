"""The domain ``ingot-grpcio`` of py-bootstrap: what an application writes
over grpcio, ``ingot-grpcio/<name>``."""

__all__ = ("contract", "error_policy", "project", "servicer")

import re

from ingots.py_bootstrap import Params
from py_bootstrap.params import Param, computed


class RpcParams(Params):
    """What the bootstraps of one RPC share: its name, as the verb and the
    subject, and its class."""

    rpc = Param(
        pattern=r"[a-z][a-z0-9]*([-_][a-z0-9]+)*",
        cli_help="the verb and subject of the RPC, as `get-order`",
    )

    @computed
    def rpc_class(self) -> str:
        return "".join(word.capitalize() for word in re.split(r"[-_]", self.rpc))
