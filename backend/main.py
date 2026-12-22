import hmac
import logging
import os
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

import jwt
import libsql
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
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
from database import Query, QueryProcessingJob, User, get_engine
from process_query import dispatch_query, process_locally
from vocabulary_llm import QuickReplyUnavailable, generate_quick_reply

app = FastAPI()
logger = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, error: RequestValidationError) -> Response:
    """Return a generic login validation error so submitted credentials are not echoed."""
    if request.url.path == "/auth/token":
        return JSONResponse(status_code=422, content={"detail": "Provide a valid email and password"})
    return await request_validation_exception_handler(request, error)


class QueryInput(BaseModel):
    """Accept the text for a new vocabulary query."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=1000)

    @field_validator("text")
    @classmethod
    def validate_text(cls, value: str) -> str:
        """Reject null characters before writing query text to the database."""
        if "\x00" in value:
            raise ValueError("Query text must not contain null characters")
        return value


class QueryResponse(BaseModel):
    """Expose the saved query and any result from vocabulary processing."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: int
    term_id: UUID | None
    text: str
    quick_reply: str | None
    created_at: datetime

    @field_validator("created_at")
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


@app.get("/queries")
def read_queries(user: SignedInUser) -> list[QueryResponse]:
    """List the signed-in user's queries, newest first."""
    with query_session() as session:
        statement = (
            select(Query)
            .where(Query.user_id == user.id)
            .order_by(Query.created_at.desc(), Query.id.desc())
        )
        return [QueryResponse.model_validate(query) for query in session.scalars(statement)]


@app.post("/queries", status_code=201)
def add_query(item: QueryInput, user: SignedInUser, background_tasks: BackgroundTasks) -> QueryResponse:
    """Return the saved query and quick reply while definition processing runs separately."""
    try:
        quick_reply = generate_quick_reply(item.text)
    except QuickReplyUnavailable as error:
        logger.warning("Quick reply unavailable: %s", type(error.__cause__ or error).__name__)
        raise HTTPException(status_code=503, detail="Quick reply is unavailable") from None

    with query_session() as session:
        query_id = uuid4()
        session.execute(insert(Query).inline().values(
            id=query_id, user_id=user.id, text=item.text, quick_reply=quick_reply
        ))
        session.execute(insert(QueryProcessingJob).values(query_id=query_id))
        query = session.scalars(select(Query).where(Query.id == query_id)).one()
        response = QueryResponse.model_validate(query)
        session.commit()
    worker = os.environ.get("QUERY_WORKER_NAME")
    if worker:
        dispatch_query(worker, query_id)
    else:
        background_tasks.add_task(process_locally, query_id)
    return response


handler = Mangum(app, lifespan="off")
