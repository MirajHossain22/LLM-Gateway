"""Gateway-level errors that map 1:1 to OpenAI-style HTTP error responses."""
from __future__ import annotations

from typing import Any


class GatewayError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        headers: dict[str, str] | None = None,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}
        self.details = details

    def body(self) -> dict[str, Any]:
        err: dict[str, Any] = {"message": self.message, "type": self.code, "code": self.code}
        if self.details is not None:
            err["details"] = self.details
        return {"error": err}
