import os
from datetime import datetime
from functools import cache
from urllib.parse import urlsplit

import libsql
from sqlalchemy import CheckConstraint, DateTime, String, Text, create_engine, func
from sqlalchemy.dialects import registry
from sqlalchemy.dialects.sqlite.pysqlite import SQLiteDialect_pysqlite
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateTable


class Base(DeclarativeBase):
    pass


class UserQuery(Base):
    __tablename__ = "user_queries"
    __table_args__ = (
        CheckConstraint(
            "length(utterance) <= 1000 AND instr(utterance, char(0)) = 0",
            name="ck_user_queries_utterance_length",
        ),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, server_default=func.current_timestamp())
    definition_id: Mapped[str | None] = mapped_column(String)
    utterance: Mapped[str] = mapped_column(String(1000))
    quick_reply: Mapped[str | None] = mapped_column(Text)


class LibsqlDialect(SQLiteDialect_pysqlite):
    supports_statement_cache = True

    @classmethod
    def import_dbapi(cls):
        return libsql

    def on_connect(self):
        # libSQL does not support registering the Python functions pysqlite adds.
        return None

    def is_disconnect(self, error, connection, cursor):
        # libSQL exposes a single Error type rather than sqlite3.ProgrammingError.
        return False


registry.register("sqlite.turso_libsql", __name__, "LibsqlDialect")


@cache
def get_engine() -> Engine:
    database_url = os.environ.get("TURSO_DATABASE_URL")
    if not database_url or not os.environ.get("TURSO_AUTH_TOKEN"):
        raise ValueError("Set TURSO_DATABASE_URL and TURSO_AUTH_TOKEN to connect to Turso")

    url = urlsplit(database_url)
    if (
        url.scheme not in {"libsql", "https"}
        or not url.hostname
        or url.username is not None
        or url.path not in {"", "/"}
        or url.query
        or url.fragment
    ):
        raise ValueError("TURSO_DATABASE_URL must be a Turso database URL")
    database_url = url._replace(scheme="https").geturl()

    def connect():
        return libsql.connect(database_url, auth_token=os.environ["TURSO_AUTH_TOKEN"])

    return create_engine(
        "sqlite+turso_libsql://", creator=connect, poolclass=NullPool, hide_parameters=True
    )


def create_schema(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(CreateTable(UserQuery.__table__, if_not_exists=True))


if __name__ == "__main__":
    create_schema(get_engine())
    print("Turso user_queries table is ready")
