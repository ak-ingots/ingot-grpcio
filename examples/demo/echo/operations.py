"""The operations of the echo: a text answered, or failed as asked."""

__all__ = ("BaseEchoOperation", "FailEchoOperation", "SendEchoOperation")

import typing as t

from ingots.defaults.operations import BaseOperation, OperationMetadata, Permissions

from .errors import EchoFailedError


class BaseEchoOperation(BaseOperation[str, str]):
    """An operation of the echo, anyone may run: it requires nothing."""

    @t.override
    def _get_permissions(self) -> Permissions:
        return Permissions()


class SendEchoOperation(BaseEchoOperation):
    @t.override
    async def _run(self, parameters: str, metadata: OperationMetadata) -> str:
        return parameters


class FailEchoOperation(BaseEchoOperation):
    @t.override
    async def _run(self, parameters: str, metadata: OperationMetadata) -> str:
        raise EchoFailedError.for_text(parameters)
