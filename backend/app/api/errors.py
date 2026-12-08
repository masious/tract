"""The one error shape of the API: `{"detail": "<message>"}`.

`HTTPException` already produces it. The handlers here bring the two cases
FastAPI shapes differently into line: validation failures (a list of error
objects by default) and unhandled exceptions (plain text by default).
"""

from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class ErrorDetail(BaseModel):
    detail: str


def _responses(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {code: {"model": ErrorDetail} for code in codes}


# For `responses=` on routers and routes, so the OpenAPI document describes the
# errors as they are really returned. Declaring 422 also replaces FastAPI's
# default validation-error schema.
UNAUTHENTICATED = _responses(status.HTTP_401_UNAUTHORIZED)
NOT_FOUND = _responses(status.HTTP_404_NOT_FOUND)
INVALID = _responses(status.HTTP_422_UNPROCESSABLE_CONTENT)


def unauthenticated() -> HTTPException:
    """The same 401 whatever is wrong with the token, so a caller learns nothing from it."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


def not_found(what: str) -> HTTPException:
    """404 for an unknown id. An id that belongs to another finisher must raise the
    very same error: Row-Level Security makes such a row look absent, so do not add
    a separate branch for it."""
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} not found")


def _validation_message(exc: RequestValidationError) -> str:
    """`limit: Input should be less than or equal to 200; q: ...`"""
    parts = []
    for error in exc.errors():
        # The first element says where the value came from (body, query, path).
        loc = error["loc"][1:] or error["loc"]
        parts.append(f"{'.'.join(str(p) for p in loc)}: {error['msg']}")
    return "; ".join(parts) or "Invalid request"


async def _on_validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": _validation_message(exc)},
    )


async def _on_unhandled_error(_: Request, __: Exception) -> JSONResponse:
    # Nothing about the failure is sent to the client. The server still logs
    # the traceback, because Starlette re-raises after calling this handler.
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Internal server error"},
    )


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, _on_validation_error)
    app.add_exception_handler(Exception, _on_unhandled_error)
