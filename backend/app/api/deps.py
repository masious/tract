"""How an endpoint reaches the database.

`Context` is the only way an endpoint gets a session. It verifies the bearer
token, loads the user and its finisher, and scopes one transaction to that
finisher, so Row-Level Security filters every statement the endpoint runs
(docs/spec.md, "Tenant isolation").

Two deliberate exceptions, neither of which ever sets a tenant, so tenant
tables look empty to them:

- `PublicConnection`, for the two public auth endpoints, which must read
  `finishers` and `users` before any tenant is known.
- `/health`, which takes a connection from the engine for `SELECT 1`.

Nothing else may import `engine`.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.api.errors import unauthenticated
from app.db import engine
from app.models import Finisher, User
from app.security import InvalidToken, decode_access_token

# auto_error=False: a missing or non-Bearer header reaches request_context as
# None, so every authentication failure gets the same 401.
bearer = HTTPBearer(auto_error=False, description="Access token from POST /auth/login")


@dataclass(frozen=True)
class RequestContext:
    """An authenticated request: who is asking, and a session that sees only
    their finisher's rows."""

    session: AsyncSession
    user: User
    finisher: Finisher


async def request_context(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> AsyncIterator[RequestContext]:
    if credentials is None:
        raise unauthenticated()
    try:
        user_id = decode_access_token(credentials.credentials)
    except InvalidToken:
        raise unauthenticated() from None

    # One transaction per request: committed when the endpoint returns, rolled
    # back when it raises. Endpoints never commit or roll back themselves.
    async with AsyncSession(engine, expire_on_commit=False) as session, session.begin():
        # `users` and `finishers` are not under Row-Level Security.
        row = (
            await session.execute(
                select(User, Finisher)
                .join(Finisher, Finisher.id == User.finisher_id)
                .where(User.id == user_id)
            )
        ).one_or_none()
        if row is None:
            raise unauthenticated()
        user, finisher = row
        # Transaction-local (third argument true): it ends with the transaction,
        # so the pooled connection cannot carry it into another request.
        await session.execute(
            text("SELECT set_config('app.finisher_id', :id, true)"), {"id": str(finisher.id)}
        )
        yield RequestContext(session=session, user=user, finisher=finisher)


# scope="function": the transaction is committed before the response is sent,
# so a client that reads right after a write sees it, and a failed commit is an
# error response instead of a silent loss. Build response models inside the
# endpoint; the session is closed by the time FastAPI serializes the result.
Context = Annotated[RequestContext, Depends(request_context, scope="function")]


async def public_connection() -> AsyncIterator[AsyncConnection]:
    async with engine.connect() as conn:
        yield conn


PublicConnection = Annotated[AsyncConnection, Depends(public_connection, scope="function")]
