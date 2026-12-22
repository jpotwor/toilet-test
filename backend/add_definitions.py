"""Generate and link vocabulary definitions for unassigned queries."""

import re
from collections import Counter
from pathlib import Path
from threading import Lock
from time import perf_counter
from unicodedata import normalize
from uuid import UUID, uuid4

import libsql
from sqlalchemy import insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database import Query, QueryProcessingJob, Term, get_engine
from job_workers import openai_concurrency, run_workers
from vocabulary_llm import (
    StructuredOutputUnavailable, TermDefinition, definition_format,
    find_matching_term, generate_definition,
)

CATEGORY_FILE = Path(__file__).resolve().parents[1] / "vocabulary_categories.txt"
PACKAGED_CATEGORY_FILE = Path(__file__).with_name("vocabulary_categories.txt")


def load_categories(path: Path) -> tuple[str, ...]:
    """Read seven numbered vocabulary categories followed by Other.

    Raises:
        ValueError: If numbering, uniqueness, or the catch-all category is invalid.
    """
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    labels = []
    for index, line in enumerate(lines, start=1):
        match = re.fullmatch(rf"{index}\.\s+(.+)", line)
        if match is None:
            raise ValueError(f"{path.name} must contain consecutive numbered categories")
        labels.append(match[1])
    if len(labels) != 8 or len({label.casefold() for label in labels}) != 8 or labels[-1] != "Other":
        raise ValueError(f"{path.name} must contain seven distinct categories followed by Other")
    return tuple(labels)


def _spelling(text: str) -> str:
    return normalize("NFC", " ".join(text.split()).casefold())


def _candidates(session: Session, text: str) -> tuple[tuple[UUID, str], ...]:
    """Read same-spelling terms in the order used to break matching ties."""
    spelling = _spelling(text)
    terms = session.scalars(select(Term).order_by(Term.created_at, Term.id))
    return tuple((term.id, term.matching_text()) for term in terms if _spelling(term.text) == spelling)


def _link_query(
    engine: Engine, query_id: UUID, definition: TermDefinition, write_lock: Lock,
) -> str:
    for _ in range(3):
        with Session(engine) as session:
            candidates = _candidates(session, definition.text)
        matching_id = find_matching_term(definition, candidates)

        with write_lock, Session(engine) as session, session.begin():
            # Serialize the recheck and write so concurrent jobs cannot both insert
            # a term for the same sense after seeing the same candidate list.
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            query = session.get(Query, query_id)
            if query is None or query.term_id is not None:
                return "skipped"
            if candidates != _candidates(session, definition.text):
                continue

            term_id = matching_id if matching_id is not None else uuid4()
            if matching_id is None:
                session.execute(insert(Term).inline().values(
                    id=term_id, text=definition.text, type=definition.category,
                    definition=definition.definition_with_examples(),
                ))
                session.execute(
                    update(QueryProcessingJob).where(QueryProcessingJob.query_id == query_id)
                    .values(question_term_id=term_id)
                )
            session.execute(update(Query).where(Query.id == query_id).values(term_id=term_id))
            return "created" if matching_id is None else "reused"
    raise StructuredOutputUnavailable("Matching candidates changed repeatedly")


def define_query(engine: Engine, query_id: UUID, text: str) -> None:
    """Generate and link a definition for a single submitted query."""
    path = PACKAGED_CATEGORY_FILE if PACKAGED_CATEGORY_FILE.is_file() else CATEGORY_FILE
    format_ = definition_format(load_categories(path))
    _link_query(engine, query_id, generate_definition(text, format_), Lock())


def add_definitions(
    engine: Engine, categories: tuple[str, ...], *, concurrency: int | None = None,
) -> Counter[str]:
    """Process pending queries and count created, reused, skipped, and failed items.

    Each term and its query link commit together. Failed items stay pending.
    If no concurrency is supplied, use the configured environment limit.
    """
    limit = openai_concurrency() if concurrency is None else concurrency
    format_ = definition_format(categories)
    with Session(engine) as session:
        pending = session.execute(
            select(Query.id, Query.text)
            .where(Query.term_id.is_(None))
            .order_by(Query.created_at, Query.id)
        ).all()

    write_lock = Lock()

    def process(item) -> str:
        query_id, text = item
        try:
            definition = generate_definition(text, format_)
            return _link_query(engine, query_id, definition, write_lock)
        except (StructuredOutputUnavailable, SQLAlchemyError, libsql.Error, ValueError) as error:
            reason = str(error) if isinstance(error, StructuredOutputUnavailable) else type(error).__name__
            print(f"Query {query_id}: {reason}")
            return "failed"

    return Counter(run_workers(process, pending, limit))


def main() -> None:
    """Run the definition job, report elapsed time, and exit nonzero on failures."""
    started_at = perf_counter()
    try:
        concurrency = openai_concurrency()
        categories = load_categories(CATEGORY_FILE)
        counts = add_definitions(get_engine(), categories, concurrency=concurrency)
    except (OSError, ValueError, SQLAlchemyError, libsql.Error) as error:
        detail = str(error) if isinstance(error, (OSError, ValueError)) else type(error).__name__
        raise SystemExit(f"Could not run add-definitions: {detail}") from None
    print(
        f"Linked: {counts['created'] + counts['reused']} "
        f"(new: {counts['created']}, reused: {counts['reused']}); "
        f"skipped: {counts['skipped']}; failed: {counts['failed']}; "
        f"elapsed: {perf_counter() - started_at:.2f}s; max concurrency: {concurrency}"
    )
    if counts["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
