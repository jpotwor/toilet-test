import hmac
import logging
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Annotated

import jwt
import libsql
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from mangum import Mangum
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import insert, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from auth import LoginInput, TokenResponse, account_binding, dummy_password_hash, issue_token, password_hash, token_identity
from database import User, UserQuery, get_engine

app = FastAPI()
logger = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, error: RequestValidationError) -> Response:
    """Return a generic login validation error so submitted credentials are not echoed."""
    if request.url.path == "/auth/token":
        return JSONResponse(status_code=422, content={"detail": "Provide a valid email and password"})
    return await request_validation_exception_handler(request, error)


class UtteranceInput(BaseModel):
    """Accept the text for a new utterance. The signed-in account supplies its owner."""
    utterance: str = Field(min_length=1, max_length=1000)

    @field_validator("utterance")
    @classmethod
    def validate_utterance(cls, value: str) -> str:
        """Reject null characters before writing utterance text to the database."""
        if "\x00" in value:
            raise ValueError("Utterance must not contain null characters")
        return value


class UserQueryResponse(BaseModel):
    """Expose the saved utterance, its timestamp, and its optional response fields."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    ts: datetime
    definition_id: str | None
    utterance: str
    quick_reply: str | None

    @field_validator("ts")
    @classmethod
    def set_timestamp_timezone(cls, value: datetime) -> datetime:
        """Mark timestamps from the database as UTC when they have no timezone."""
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


@contextmanager
def query_session() -> Generator[Session]:
    """Open a database session for one API operation.

    Yields:
        The session. The caller must commit any writes.

    Raises:
        HTTPException: If a database or configuration error prevents the operation.
    """
    try:
        with Session(get_engine()) as session:
            yield session
    except (SQLAlchemyError, libsql.Error, ValueError):
        logger.exception("Could not access Turso user queries")
        raise HTTPException(status_code=503, detail="User queries are unavailable") from None


class UserResponse(BaseModel):
    """Expose the account ID and email without including credential data."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str


def unauthorized() -> HTTPException:
    """Build a 401 error with the authentication challenge for bearer tokens."""
    return HTTPException(status_code=401, detail="Invalid credentials", headers={"WWW-Authenticate": "Bearer"})


@app.post("/auth/token")
def login(item: LoginInput, response: Response) -> TokenResponse:
    """Exchange a valid email and password for a bearer token. Invalid credentials return 401."""
    with query_session() as session:
        user = session.scalar(select(User).where(User.email == item.email))
        # Verify a hash even for unknown accounts to reduce timing differences.
        fallback_hash = dummy_password_hash()
        valid = password_hash.verify(item.password, user.password_hash if user else fallback_hash)
        if user is None or not valid:
            raise unauthorized()
        token = issue_token(user.id, user.password_hash)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return token


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> UserResponse:
    """Resolve a verified bearer token to an existing account.

    Raises:
        HTTPException: If the token is missing or invalid, the account no
            longer exists, or the database is unavailable.
    """
    if credentials is None:
        raise unauthorized()
    with query_session() as session:
        try:
            user_id, binding = token_identity(credentials.credentials)
        except jwt.InvalidTokenError:
            raise unauthorized() from None
        user = session.get(User, user_id)
        # A rebuild can reuse an ID for a different account.
        if user is None or not hmac.compare_digest(binding, account_binding(user.password_hash)):
            raise unauthorized()
        return UserResponse.model_validate(user)


SignedInUser = Annotated[UserResponse, Depends(current_user)]


@app.get("/users/me")
def read_current_user(user: SignedInUser) -> UserResponse:
    """Return the signed-in account's ID and email."""
    return user


@app.get("/")
def read_user_queries(user: SignedInUser) -> list[UserQueryResponse]:
    """List the signed-in user's utterances in ascending ID order."""
    with query_session() as session:
        queries = session.scalars(select(UserQuery).where(UserQuery.user_id == user.id).order_by(UserQuery.id))
        return [UserQueryResponse.model_validate(query) for query in queries]


@app.post("/utterances", status_code=201)
def add_utterance(item: UtteranceInput, user: SignedInUser) -> UtteranceInput:
    """Save an utterance for the signed-in user and return the submitted text."""
    with query_session() as session:
        session.execute(insert(UserQuery).inline().values(utterance=item.utterance, user_id=user.id))
        session.commit()
    return item


handler = Mangum(app, lifespan="off")
