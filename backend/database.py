import argparse
import os
from datetime import datetime
from functools import cache
from urllib.parse import urlsplit

import libsql
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, create_engine, func
from sqlalchemy.dialects import registry
from sqlalchemy.dialects.sqlite.pysqlite import SQLiteDialect_pysqlite
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.pool import NullPool


class Base(DeclarativeBase):
    """Share SQLAlchemy metadata across the application's database models."""
    pass


class User(Base):
    """Store an account's unique email, password hash, and creation time."""
    __tablename__ = "users"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    ts: Mapped[datetime] = mapped_column(DateTime, server_default=func.current_timestamp())


class UserQuery(Base):
    """Store an utterance and its owner. Legacy rows may be unowned until claimed."""
    __tablename__ = "user_queries"
    __table_args__ = (
        CheckConstraint(
            "length(utterance) <= 1000 AND instr(utterance, char(0)) = 0",
            name="ck_user_queries_utterance_length",
        ),
        Index("ix_user_queries_user_id", "user_id"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, server_default=func.current_timestamp())
    definition_id: Mapped[str | None] = mapped_column(String)
    utterance: Mapped[str] = mapped_column(String(1000))
    quick_reply: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class LibsqlDialect(SQLiteDialect_pysqlite):
    """Adapt SQLAlchemy's SQLite dialect to Turso's libSQL Python driver."""
    supports_statement_cache = True

    @classmethod
    def import_dbapi(cls):
        """Supply libSQL as the driver SQLAlchemy uses for database connections."""
        return libsql

    def on_connect(self):
        """Skip SQLite's setup hook because libSQL cannot register Python SQL functions."""
        return None

    def is_disconnect(self, error, connection, cursor):
        """Skip SQLite's disconnect check because libSQL uses a different error type."""
        return False


registry.register("sqlite.turso_libsql", __name__, "LibsqlDialect")


@cache
def get_engine() -> Engine:
    """Build and cache the SQLAlchemy engine for remote Turso connections.

    Raises:
        ValueError: If the database URL or token is missing, or the URL is invalid.
    """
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
        """Open a libSQL connection using the configured Turso token."""
        return libsql.connect(database_url, auth_token=os.environ["TURSO_AUTH_TOKEN"])

    return create_engine(
        "sqlite+turso_libsql://", creator=connect, poolclass=NullPool, hide_parameters=True
    )


def create_schema(engine: Engine, *, reset: bool = False) -> None:
    """Create missing app tables, optionally dropping app data first.

    Args:
        engine: The engine connected to the target database.
        reset: Permanently remove app tables and old migration history before
            rebuilding. Other tables are left alone.
    """
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        if reset:
            Base.metadata.drop_all(connection)
            connection.exec_driver_sql("DROP TABLE IF EXISTS schema_migrations")
        Base.metadata.create_all(connection)
        columns = connection.exec_driver_sql("PRAGMA table_info(user_queries)").all()
        if not any(row[1] == "user_id" for row in columns):
            raise RuntimeError("The existing user_queries table is incompatible with the current schema")


def main() -> None:
    """Initialize the configured database or rebuild it when explicitly requested."""
    parser = argparse.ArgumentParser(description="Set up the Turso app tables.")
    parser.add_argument("--reset", action="store_true", help="Delete all app data before setup.")
    args = parser.parse_args()
    create_schema(get_engine(), reset=args.reset)
    print("Turso app tables rebuilt" if args.reset else "Turso app tables are ready")


if __name__ == "__main__":
    main()
