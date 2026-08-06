"""Error envelope and error codes — API spec §6.0 and §6.9.

Every non-2xx response the API produces has the same body:

    {"error": {"code", "message", "field", "details"}, "request_id"}
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

REQUEST_ID_HEADER = "X-Request-Id"


class ErrorCode(str, Enum):
    """API spec §6.9. `EXTRACTION_FAILED` is deliberately absent — it is not an
    HTTP error but a deal `status`, surfaced in a 200 body with a failure_reason."""

    VALIDATION_FAILED = "VALIDATION_FAILED"
    UNSUPPORTED_MERCHANT = "UNSUPPORTED_MERCHANT"
    MALFORMED_URL = "MALFORMED_URL"
    BLOCKED_HOST = "BLOCKED_HOST"
    DUPLICATE_DEAL = "DUPLICATE_DEAL"
    ALREADY_PUBLISHED = "ALREADY_PUBLISHED"
    STALE_WRITE = "STALE_WRITE"
    CRITICAL_NOT_CONFIRMED = "CRITICAL_NOT_CONFIRMED"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    CSRF_FAILED = "CSRF_FAILED"
    RATE_LIMITED = "RATE_LIMITED"
    UNSUPPORTED_CURRENCY = "UNSUPPORTED_CURRENCY"
    RETRY_LIMIT_EXCEEDED = "RETRY_LIMIT_EXCEEDED"
    EMAIL_EXISTS = "EMAIL_EXISTS"
    WEAK_PASSWORD = "WEAK_PASSWORD"
    INVALID_TIMEZONE = "INVALID_TIMEZONE"
    NOT_FOUND = "NOT_FOUND"
    UNAUTHENTICATED = "UNAUTHENTICATED"
    FORBIDDEN = "FORBIDDEN"
    INTERNAL_ERROR = "INTERNAL_ERROR"


#: Default HTTP status for each code, so a raise site only has to name the code.
_DEFAULT_STATUS: dict[ErrorCode, int] = {
    ErrorCode.VALIDATION_FAILED: 422,
    ErrorCode.UNSUPPORTED_MERCHANT: 422,
    ErrorCode.MALFORMED_URL: 422,
    ErrorCode.BLOCKED_HOST: 422,
    ErrorCode.DUPLICATE_DEAL: 409,
    ErrorCode.ALREADY_PUBLISHED: 409,
    ErrorCode.STALE_WRITE: 409,
    ErrorCode.CRITICAL_NOT_CONFIRMED: 422,
    ErrorCode.INVALID_CREDENTIALS: 401,
    ErrorCode.CSRF_FAILED: 403,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.UNSUPPORTED_CURRENCY: 422,
    ErrorCode.RETRY_LIMIT_EXCEEDED: 429,
    ErrorCode.EMAIL_EXISTS: 409,
    ErrorCode.WEAK_PASSWORD: 422,
    ErrorCode.INVALID_TIMEZONE: 422,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.UNAUTHENTICATED: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.INTERNAL_ERROR: 500,
}


class ErrorBody(BaseModel):
    code: ErrorCode
    message: str = Field(description="Human-readable, safe to show a user.")
    field: str | None = Field(default=None, description="Offending request field, when field-level.")
    details: dict[str, Any] | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody
    request_id: str

    model_config = {
        "json_schema_extra": {
            "example": {
                "error": {
                    "code": "UNSUPPORTED_MERCHANT",
                    "message": "We don't support this store yet.",
                    "field": "url",
                    "details": {"domain": "sketchy-deals.example"},
                },
                "request_id": "req_01J8X7YQ2K5N3M8B4T6V9W0ZAB",
            }
        }
    }


class APIError(Exception):
    """Raise this instead of HTTPException so the envelope is never bypassed."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        status_code: int | None = None,
        field: str | None = None,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code or _DEFAULT_STATUS[code]
        self.field = field
        self.details = details
        self.headers = headers or {}


def error_payload(
    code: ErrorCode,
    message: str,
    request_id: str,
    *,
    field: str | None = None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return ErrorResponse(
        error=ErrorBody(code=code, message=message, field=field, details=details),
        request_id=request_id,
    ).model_dump(mode="json")


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "") or request.headers.get(REQUEST_ID_HEADER, "")


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(APIError)
    async def _api_error(request: Request, exc: APIError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(
                exc.code,
                exc.message,
                _request_id(request),
                field=exc.field,
                details=exc.details,
            ),
            headers={REQUEST_ID_HEADER: _request_id(request), **exc.headers},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        first_field = ".".join(str(p) for p in errors[0]["loc"][1:]) if errors else None
        return JSONResponse(
            # Literal 422: the Starlette constant for it was renamed and the old
            # name warns on newer versions than backend/requirements.txt pins.
            status_code=422,
            content=error_payload(
                ErrorCode.VALIDATION_FAILED,
                "One or more fields are invalid.",
                _request_id(request),
                field=first_field,
                # `errors()` can carry non-JSON values in `ctx`; stringify defensively.
                details={"errors": [{**e, "ctx": str(e.get("ctx"))} if e.get("ctx") else e for e in errors]},
            ),
            headers={REQUEST_ID_HEADER: _request_id(request)},
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {
            401: ErrorCode.UNAUTHENTICATED,
            403: ErrorCode.FORBIDDEN,
            404: ErrorCode.NOT_FOUND,
            429: ErrorCode.RATE_LIMITED,
        }.get(exc.status_code, ErrorCode.INTERNAL_ERROR if exc.status_code >= 500 else ErrorCode.VALIDATION_FAILED)
        return JSONResponse(
            status_code=exc.status_code,
            content=error_payload(code, str(exc.detail), _request_id(request)),
            headers={REQUEST_ID_HEADER: _request_id(request), **(exc.headers or {})},
        )


#: Reusable OpenAPI `responses` fragments so every route documents its error cases
#: without repeating the envelope schema.
def responses(*codes: int) -> dict[int | str, dict[str, Any]]:
    descriptions = {
        400: "Malformed request",
        401: "Not authenticated",
        403: "CSRF or authorization failure",
        404: "Entity does not exist",
        409: "Conflict — duplicate, illegal transition, or stale write",
        422: "Validation failure",
        429: "Rate limited — see Retry-After",
    }
    return {
        code: {"model": ErrorResponse, "description": descriptions.get(code, "Error")} for code in codes
    }
