"""Error contract: {"error": {"code", "message", "details", "request_id"}}."""
from __future__ import annotations

import uuid


class ZeroTraceError(Exception):
    code = "error"
    status = 400

    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def to_body(self, request_id: str | None = None) -> dict:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "details": self.details,
                "request_id": request_id or uuid.uuid4().hex,
            }
        }


class ValidationFailed(ZeroTraceError):
    code = "validation_failed"
    status = 422


class PermissionDenied(ZeroTraceError):
    code = "permission_denied"
    status = 403


class AuthenticationFailed(ZeroTraceError):
    code = "authentication_failed"
    status = 401


class Conflict(ZeroTraceError):
    """Optimistic-concurrency or state conflict (HTTP 409). `details` carries the current state."""
    code = "conflict"
    status = 409


class InvalidTransition(Conflict):
    code = "invalid_transition"


class ApprovalRequired(PermissionDenied):
    """An action that needs a recorded human approval was attempted without one (gate H2)."""
    code = "approval_required"


class ConfigInvalid(ZeroTraceError):
    code = "config_invalid"
    status = 400


def install_error_handlers(app) -> None:
    """Map ZeroTraceError to the standard error body on a FastAPI app."""
    from fastapi import Request
    from fastapi.responses import JSONResponse

    @app.exception_handler(ZeroTraceError)
    async def _handler(request: Request, exc: ZeroTraceError):
        return JSONResponse(status_code=exc.status, content=exc.to_body())
