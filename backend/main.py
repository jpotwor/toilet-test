import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import libsql
from fastapi import FastAPI, HTTPException
from mangum import Mangum
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import insert, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database import UserQuery, get_engine

app = FastAPI()
logger = logging.getLogger(__name__)


class UtteranceInput(BaseModel):
    utterance: str = Field(min_length=1, max_length=1000)

    @field_validator("utterance")
    @classmethod
    def validate_utterance(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Utterance must not contain null characters")
        return value


class UserQueryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ts: datetime
    definition_id: str | None
    utterance: str
    quick_reply: str | None

    @field_validator("ts")
    @classmethod
    def set_timestamp_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


@contextmanager
def query_session() -> Iterator[Session]:
    try:
        with Session(get_engine()) as session:
            yield session
    except (SQLAlchemyError, libsql.Error, ValueError):
        logger.exception("Could not access Turso user queries")
        raise HTTPException(status_code=503, detail="User queries are unavailable") from None


@app.get("/")
def read_user_queries() -> list[UserQueryResponse]:
    with query_session() as session:
        queries = session.scalars(select(UserQuery).order_by(UserQuery.id))
        return [UserQueryResponse.model_validate(query) for query in queries]


@app.post("/utterances", status_code=201)
def add_utterance(item: UtteranceInput) -> UtteranceInput:
    with query_session() as session:
        session.execute(insert(UserQuery).inline().values(utterance=item.utterance))
        session.commit()
    return item


handler = Mangum(app, lifespan="off")
