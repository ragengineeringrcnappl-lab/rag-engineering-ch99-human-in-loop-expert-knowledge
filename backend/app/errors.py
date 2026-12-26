"""One error type for governance rules. The API layer maps it to an HTTP status and a stable code."""

from __future__ import annotations


class GovernanceError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message

    def as_detail(self) -> dict:
        return {"code": self.code, "message": self.message}
