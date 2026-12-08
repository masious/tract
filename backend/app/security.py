"""Access tokens: HS256 JWTs whose `sub` is the user id (docs/spec.md, "API Contract").

A token names a user and nothing else. The finisher is looked up from the user
on every request, so no claim can select a tenant.
"""

import uuid
from datetime import UTC, datetime, timedelta

import jwt

from app.config import get_settings

ALGORITHM = "HS256"
TOKEN_LIFETIME = timedelta(hours=8)


class InvalidToken(Exception):
    """The token is malformed, wrongly signed, expired or missing a claim."""


def create_access_token(user_id: uuid.UUID, *, now: datetime | None = None) -> str:
    issued_at = now or datetime.now(UTC)
    claims = {"sub": str(user_id), "iat": issued_at, "exp": issued_at + TOKEN_LIFETIME}
    return jwt.encode(claims, get_settings().jwt_secret, algorithm=ALGORITHM)


def decode_access_token(token: str) -> uuid.UUID:
    """Return the user id the token was issued to, or raise `InvalidToken`."""
    try:
        claims = jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
        return uuid.UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError) as exc:
        raise InvalidToken from exc
