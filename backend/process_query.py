"""Process committed queries after the API response is ready."""

import json
import logging
from functools import cache
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from add_definitions import define_query
from add_questions import MULTIPLE_CHOICE, QUESTIONS_PER_TERM, SINGLE_CHOICE, add_questions
from database import Query, QueryProcessingJob, Question, get_engine

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


@cache
def _lambda_client():
    import boto3
    from botocore.config import Config

    return boto3.client(
        "lambda",
        config=Config(connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 1}),
    )


def dispatch_query(function_name: str, query_id: UUID) -> None:
    """Ask Lambda to accept a query event without waiting for processing."""
    from botocore.exceptions import BotoCoreError, ClientError

    try:
        result = _lambda_client().invoke(
            FunctionName=function_name,
            InvocationType="Event",
            Payload=json.dumps({"query_id": str(query_id)}).encode(),
        )
        if result.get("StatusCode") != 202:
            logger.error("Lambda did not accept query %s for processing", query_id)
    except (BotoCoreError, ClientError) as error:
        logger.error("Could not dispatch query %s: %s", query_id, type(error).__name__)


def process_query(query_id: UUID) -> None:
    """Link one query and fill questions only for a term created by its job.

    A failed attempt leaves the job pending. On replay, the saved term link
    and question target let processing resume without recreating the term.
    """
    engine = get_engine()
    with Session(engine) as session:
        job = session.get(QueryProcessingJob, query_id)
        if job is None:
            return
        query = session.get(Query, query_id)
        if query is None:
            return
        pending_text = query.text if query.term_id is None else None

    if pending_text is not None:
        define_query(engine, query_id, pending_text)

    with Session(engine) as session:
        job = session.get(QueryProcessingJob, query_id)
        if job is None:
            return
        question_term_id = job.question_term_id

    if question_term_id is not None:
        add_questions(engine, term_id=question_term_id)
        with Session(engine) as session:
            counts = dict(session.execute(
                select(Question.type, func.count()).where(Question.term_id == question_term_id)
                .group_by(Question.type)
            ).all())
        if any(counts.get(kind, 0) < QUESTIONS_PER_TERM for kind in (SINGLE_CHOICE, MULTIPLE_CHOICE)):
            raise RuntimeError(f"Question generation incomplete for query {query_id}")

    with engine.begin() as connection:
        connection.execute(delete(QueryProcessingJob).where(QueryProcessingJob.query_id == query_id))
    logger.info("Finished processing query %s", query_id)


def handler(event: dict[str, str], context: object) -> None:
    """Handle a Lambda event containing one query ID."""
    process_query(UUID(event["query_id"]))


def process_locally(query_id: UUID) -> None:
    """Process a local request after sending its response and log any failure."""
    try:
        process_query(query_id)
    except Exception:
        logger.exception("Background processing failed for query %s", query_id)
