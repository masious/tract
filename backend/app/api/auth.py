"""Pick-a-finisher login (D16) and the current user."""

import uuid
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from app.api.deps import Context, PublicConnection
from app.api.errors import INVALID, NOT_FOUND, UNAUTHENTICATED, not_found
from app.models import Finisher, User
from app.security import create_access_token

router = APIRouter(tags=["auth"])


class FinisherOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    display_name: str


class Me(BaseModel):
    user: UserOut
    finisher: FinisherOut


class LoginRequest(BaseModel):
    finisher_id: uuid.UUID


class LoginResponse(Me):
    access_token: str
    token_type: Literal["bearer"] = "bearer"


@router.get("/auth/finishers")
async def list_finishers(conn: PublicConnection) -> list[FinisherOut]:
    """Every finisher, for the login picker. Public."""
    rows = await conn.execute(
        select(Finisher.id, Finisher.code, Finisher.name).order_by(Finisher.code)
    )
    return [FinisherOut.model_validate(row) for row in rows]


@router.post("/auth/login", responses=NOT_FOUND | INVALID)
async def login(body: LoginRequest, conn: PublicConnection) -> LoginResponse:
    """Sign in as the user of the chosen finisher. Public, no password."""
    finisher = (
        await conn.execute(
            select(Finisher.id, Finisher.code, Finisher.name).where(Finisher.id == body.finisher_id)
        )
    ).one_or_none()
    # The seed gives every finisher exactly one user; the ordering only keeps
    # the choice stable if there are ever more.
    user = (
        await conn.execute(
            select(User.id, User.display_name)
            .where(User.finisher_id == body.finisher_id)
            .order_by(User.display_name, User.id)
            .limit(1)
        )
    ).one_or_none()
    if finisher is None or user is None:
        raise not_found("Finisher")
    return LoginResponse(
        access_token=create_access_token(user.id),
        user=UserOut.model_validate(user),
        finisher=FinisherOut.model_validate(finisher),
    )


@router.get("/me", responses=UNAUTHENTICATED)
async def me(ctx: Context) -> Me:
    """The user the token belongs to, and that user's finisher."""
    return Me(
        user=UserOut.model_validate(ctx.user),
        finisher=FinisherOut.model_validate(ctx.finisher),
    )
