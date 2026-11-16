from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from protocol.version import PROTOCOL_VERSION


class ProtocolError(BaseModel):
    code: str
    message: str


class Request(BaseModel):
    protocol_version: int = PROTOCOL_VERSION
    request_id: str = Field(default_factory=lambda: uuid4().hex)
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)


class Response(BaseModel):
    protocol_version: int = PROTOCOL_VERSION
    request_id: str
    type: str
    success: bool
    payload: dict[str, Any] = Field(default_factory=dict)
    error: ProtocolError | None = None
