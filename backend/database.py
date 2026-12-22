import argparse
import os
from datetime import datetime
from functools import cache
from itertools import combinations
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import libsql
from sqlalchemy import (
    JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, Text,
    Uuid, create_engine, func,
)
from sqlalchemy.dialects import registry
from sqlalchemy.dialects.sqlite.pysqlite import SQLiteDialect_pysqlite
from sqlalchemy.engine import Connection, Engine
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


def _four_text_items(column: str) -> str:
    """Build a SQLite constraint for exactly four JSON strings."""
    checks = [f"json_type({column}) = 'array'", f"json_array_length({column}) = 4"]
    checks.extend(f"json_type({column}, '$[{i}]') = 'text'" for i in range(4))
    return " AND ".join(checks)


def _choice_indices(column: str) -> str:
    """Build a constraint for up to four distinct JSON integer indices."""
    size = f"json_array_length({column})"
    items = [f"json_extract({column}, '$[{i}]')" for i in range(4)]
    checks = [f"json_type({column}) = 'array'", f"{size} BETWEEN 0 AND 4"]
    for i, item in enumerate(items):
        checks.append(
            f"({size} <= {i} OR (json_type({column}, '$[{i}]') = 'integer' "
            f"AND {item} BETWEEN 0 AND 3))"
        )
    for left, right in combinations(range(4), 2):
        checks.append(f"({size} <= {right} OR {items[left]} != {items[right]})")
    return " AND ".join(checks)


class Term(Base):
    """Store one meaning of a term, with a UUID suitable for external indexing."""

    __tablename__ = "terms"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    text: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(Text)
    definition: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.current_timestamp())

    def matching_text(self) -> str:
        """Format the term, category, and definition for meaning comparison."""
        return f"{self.text} ({self.type})\n{self.definition}"


class Query(Base):
    """Store a user's text and the optional result of offline vocabulary processing."""

    __tablename__ = "queries"
    __table_args__ = (
        CheckConstraint(
            "length(text) BETWEEN 1 AND 1000 AND instr(text, char(0)) = 0",
            name="ck_queries_text_length",
        ),
        Index("ix_queries_user_created_at", "user_id", "created_at"),
        Index("ix_queries_term_id", "term_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    term_id: Mapped[UUID | None] = mapped_column(ForeignKey("terms.id"))
    text: Mapped[str] = mapped_column(Text)
    quick_reply: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.current_timestamp())


class QueryProcessingJob(Base):
    """Track a submitted query and the new term whose questions it must generate."""

    __tablename__ = "query_processing_jobs"

    query_id: Mapped[UUID] = mapped_column(ForeignKey("queries.id", ondelete="CASCADE"), primary_key=True)
    question_term_id: Mapped[UUID | None] = mapped_column(ForeignKey("terms.id"))


class Question(Base):
    """Store a four-option vocabulary question and its correct choice indices."""

    __tablename__ = "questions"
    __table_args__ = (
        CheckConstraint("type IN ('single_choice', 'multiple_choice')", name="ck_questions_type"),
        CheckConstraint(_four_text_items("options"), name="ck_questions_options"),
        CheckConstraint(_four_text_items("explanations"), name="ck_questions_explanations"),
        CheckConstraint(_choice_indices("solution"), name="ck_questions_solution_indices"),
        CheckConstraint("type != 'single_choice' OR json_array_length(solution) = 1",
                        name="ck_questions_single_choice"),
        Index("ix_questions_term_id", "term_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    term_id: Mapped[UUID] = mapped_column(ForeignKey("terms.id"))
    type: Mapped[str] = mapped_column(Text)
    question_text: Mapped[str] = mapped_column(Text)
    options: Mapped[list[str]] = mapped_column(JSON)
    solution: Mapped[list[int]] = mapped_column(JSON)
    explanations: Mapped[list[str]] = mapped_column(JSON)


class QuestionAnswer(Base):
    """Record an individual attempt, including the reply and whether it was correct."""

    __tablename__ = "question_answers"
    __table_args__ = (
        CheckConstraint(_choice_indices("reply"), name="ck_question_answers_reply_indices"),
        Index("ix_question_answers_user_created_at", "user_id", "created_at"),
        Index("ix_question_answers_question_id", "question_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    question_id: Mapped[UUID] = mapped_column(ForeignKey("questions.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reply: Mapped[list[int]] = mapped_column(JSON)
    correct: Mapped[bool] = mapped_column(Boolean(create_constraint=True))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.current_timestamp())


class LibsqlDialect(SQLiteDialect_pysqlite):
    """Adapt SQLAlchemy's SQLite dialect to Turso's libSQL Python driver."""
    supports_statement_cache = True

    @classmethod
    def import_dbapi(cls):
        """Supply libSQL as the driver SQLAlchemy uses for database connections."""
        return libsql

    def on_connect(self):
        """Enable foreign keys without registering SQLite's Python SQL functions."""

        def enable_foreign_keys(connection):
            cursor = connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys = ON")
            finally:
                cursor.close()

        return enable_foreign_keys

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


def _allow_empty_choices(connection: Connection) -> None:
    """Replace the old nonempty checks while preserving questions and attempts."""
    schemas = connection.exec_driver_sql(
        "SELECT sql FROM sqlite_schema WHERE type = 'table' "
        "AND name IN ('questions', 'question_answers')"
    ).scalars().all()
    if not any(
        "json_array_length(solution) BETWEEN 1 AND 4" in sql
        or "json_array_length(reply) BETWEEN 1 AND 4" in sql
        for sql in schemas
    ):
        return

    tables = (Question.__table__, QuestionAnswer.__table__)
    # Stage rows without foreign keys so the child can be dropped before its
    # parent. The caller's transaction makes the rebuild all-or-nothing.
    for table in tables:
        columns = ", ".join(column.name for column in table.columns)
        connection.exec_driver_sql(
            f"CREATE TABLE _choice_upgrade_{table.name} AS SELECT {columns} FROM {table.name}"
        )
    Base.metadata.drop_all(connection, tables=tables)
    Base.metadata.create_all(connection, tables=tables)
    for table in tables:
        columns = ", ".join(column.name for column in table.columns)
        connection.exec_driver_sql(
            f"INSERT INTO {table.name} ({columns}) "
            f"SELECT {columns} FROM _choice_upgrade_{table.name}"
        )
        connection.exec_driver_sql(f"DROP TABLE _choice_upgrade_{table.name}")


def create_schema(engine: Engine, *, reset: bool = False) -> None:
    """Set up the vocabulary schema and upgrade legacy quiz constraints.

    The reset preserves accounts and any legacy utterances.
    """
    vocabulary_tables = [
        Term.__table__, Query.__table__, QueryProcessingJob.__table__,
        Question.__table__, QuestionAnswer.__table__,
    ]
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        if reset:
            Base.metadata.drop_all(connection, tables=vocabulary_tables)
        Base.metadata.create_all(connection)
        _allow_empty_choices(connection)

        # Replies and solutions contain unique indices, so equal length and
        # an empty difference are sufficient to establish set equality.
        for event in ("INSERT", "UPDATE OF question_id, reply, correct"):
            trigger_name = event.split()[0].lower()
            connection.exec_driver_sql(f"""
                CREATE TRIGGER IF NOT EXISTS validate_question_answer_{trigger_name}
                BEFORE {event} ON question_answers
                BEGIN
                    SELECT CASE
                        WHEN q.type = 'single_choice' AND json_array_length(NEW.reply) != 1
                            THEN RAISE(ABORT, 'Single-choice replies require one index')
                        WHEN NEW.correct != (
                            json_array_length(NEW.reply) = json_array_length(q.solution)
                            AND NOT EXISTS (
                                SELECT value FROM json_each(NEW.reply)
                                EXCEPT
                                SELECT value FROM json_each(q.solution)
                            )
                        ) THEN RAISE(ABORT, 'Correct flag must match the solution')
                    END FROM questions AS q WHERE q.id = NEW.question_id;
                END
            """)


def main() -> None:
    """Initialize the configured database or rebuild it when explicitly requested."""
    parser = argparse.ArgumentParser(description="Set up the Turso app tables.")
    parser.add_argument("--reset", action="store_true", help="Delete vocabulary data before setup; preserve accounts.")
    args = parser.parse_args()
    create_schema(get_engine(), reset=args.reset)
    print("Turso vocabulary tables rebuilt" if args.reset else "Turso app tables are ready")


if __name__ == "__main__":
    main()
