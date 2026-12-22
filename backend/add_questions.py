"""Generate up to two questions of each choice type per term."""

import json
from collections import Counter
from random import shuffle
from threading import Lock
from time import perf_counter
from uuid import UUID

import libsql
from sqlalchemy import func, insert, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database import Question, Term, create_schema, get_engine
from job_workers import openai_concurrency, run_workers
from vocabulary_llm import (
    MultipleChoiceQuestion, SingleChoiceQuestion, StructuredOutputUnavailable,
    generate_multiple_choice_question, generate_single_choice_question,
)

SINGLE_CHOICE = "single_choice"
MULTIPLE_CHOICE = "multiple_choice"
QUESTIONS_PER_TERM = 2


def _saved_questions(session: Session, term_id: UUID, question_type: str) -> list[Question]:
    return list(
        session.scalars(
            select(Question)
            .where(Question.term_id == term_id, Question.type == question_type)
            .order_by(Question.id)
            .limit(QUESTIONS_PER_TERM)
        )
    )


def _question_context(question: Question) -> str:
    """Serialize a saved question as it was presented, including its answer key."""
    return json.dumps({
        "question": question.question_text,
        "options": question.options,
        "solution": question.solution,
        "explanations": question.explanations,
    }, ensure_ascii=False)


def _save_question(
    engine: Engine, term_id: UUID, term_text: str, question_type: str,
    previous_question: str | None, question: SingleChoiceQuestion | MultipleChoiceQuestion,
    write_lock: Lock,
) -> bool:
    """Save only if the question was generated against the current term and context."""
    with write_lock, Session(engine) as session, session.begin():
        # Serialize the context check and insert across overlapping runs.
        session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        term = session.get(Term, term_id)
        if term is None or term.matching_text() != term_text:
            return False
        saved = _saved_questions(session, term_id, question_type)
        if len(saved) >= QUESTIONS_PER_TERM:
            return False
        current_context = _question_context(saved[0]) if saved else None
        if current_context != previous_question:
            return False
        if saved and (
            " ".join(saved[0].question_text.casefold().split())
            == " ".join(question.question_text.casefold().split())
        ):
            raise StructuredOutputUnavailable("OpenAI repeated the previous question text")

        # Shuffle the paired options before splitting them into database columns.
        if isinstance(question, SingleChoiceQuestion):
            choices = [(question.correct_option, True)]
            choices.extend((option, False) for option in question.distractors)
        else:
            choices = [(option, option.correct) for option in question.options]
        shuffle(choices)
        session.execute(insert(Question).inline().values(
            term_id=term_id,
            type=question_type,
            question_text=question.question_text,
            options=[option.text for option, _ in choices],
            solution=[index for index, (_, correct) in enumerate(choices) if correct],
            explanations=[option.explanation for option, _ in choices],
        ))
        return True


def _pending_terms(
    engine: Engine, question_type: str, term_id: UUID | None,
) -> list[tuple[UUID, str, str]]:
    question_count = (
        select(func.count(Question.id))
        .where(Question.term_id == Term.id, Question.type == question_type)
        .correlate(Term)
        .scalar_subquery()
    )
    statement = select(Term).where(question_count < QUESTIONS_PER_TERM)
    if term_id is not None:
        statement = statement.where(Term.id == term_id)
    with Session(engine) as session:
        return [
            (term.id, term.matching_text(), question_type)
            for term in session.scalars(
                statement.order_by(Term.created_at, Term.id)
            )
        ]


def _process_term(
    engine: Engine, term_id: UUID, term_text: str, question_type: str, write_lock: Lock,
) -> Counter[str]:
    generate_question = (
        generate_single_choice_question if question_type == SINGLE_CHOICE
        else generate_multiple_choice_question
    )
    counts: Counter[str] = Counter()
    try:
        for _ in range(QUESTIONS_PER_TERM):
            with Session(engine) as session:
                saved = _saved_questions(session, term_id, question_type)
            if len(saved) >= QUESTIONS_PER_TERM:
                break
            previous = _question_context(saved[0]) if saved else None
            question = generate_question(term_text, previous_question=previous)
            created = _save_question(
                engine, term_id, term_text, question_type, previous, question, write_lock,
            )
            counts["created" if created else "skipped"] += 1
    except (StructuredOutputUnavailable, SQLAlchemyError, libsql.Error, ValueError) as error:
        counts["failed"] += 1
        reason = str(error) if isinstance(error, StructuredOutputUnavailable) else type(error).__name__
        print(f"Term {term_id} ({question_type}): {reason}")
    return counts


def add_questions(
    engine: Engine, *, concurrency: int | None = None, term_id: UUID | None = None,
) -> Counter[str]:
    """Fill each term up to two questions of each type and count the outcomes.

    Each committed first question guides the second, including after a rerun.
    If no concurrency is supplied, use the configured environment limit.
    Pass a term ID to restrict processing to one term.
    """
    limit = openai_concurrency() if concurrency is None else concurrency
    pending = _pending_terms(engine, SINGLE_CHOICE, term_id) + _pending_terms(engine, MULTIPLE_CHOICE, term_id)
    write_lock = Lock()

    def process(item: tuple[UUID, str, str]) -> Counter[str]:
        return _process_term(engine, *item, write_lock)

    counts: Counter[str] = Counter()
    for result in run_workers(process, pending, limit):
        counts.update(result)
    return counts


def main() -> None:
    """Fill missing questions and report outcomes and elapsed time."""
    started_at = perf_counter()
    try:
        concurrency = openai_concurrency()
        engine = get_engine()
        create_schema(engine)
        counts = add_questions(engine, concurrency=concurrency)
    except (ValueError, SQLAlchemyError, libsql.Error) as error:
        detail = str(error) if isinstance(error, ValueError) else type(error).__name__
        raise SystemExit(f"Could not run add-questions: {detail}") from None
    print(
        f"Created: {counts['created']}; skipped: {counts['skipped']}; "
        f"failed: {counts['failed']}; elapsed: {perf_counter() - started_at:.2f}s; "
        f"max concurrency: {concurrency}"
    )
    if counts["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
