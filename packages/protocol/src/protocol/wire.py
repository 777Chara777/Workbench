"""Network transport: one JSON object per line over TCP.

The client sends ``Hello`` and reads ``HelloReply``. Then, for every ``Request`` it sends, it
reads ``ServerMessage`` lines until one carries the response.
"""

from pydantic import BaseModel

from protocol.envelope import Response

DEFAULT_PORT = 8765


class Hello(BaseModel):
    token: str | None = None


class HelloReply(BaseModel):
    ok: bool
    error: str | None = None


class Progress(BaseModel):
    message: str
    current: int
    total: int | None  # None: not known in advance


class ServerMessage(BaseModel):
    progress: Progress | None = None
    response: Response | None = None
