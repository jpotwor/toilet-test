"""Limit concurrent OpenAI work in the offline vocabulary jobs."""

import os
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor


def openai_concurrency() -> int:
    """Read the positive worker limit from OPENAI_MAX_CONCURRENCY."""
    try:
        limit = int(os.environ.get("OPENAI_MAX_CONCURRENCY", "4"))
    except ValueError:
        raise ValueError("OPENAI_MAX_CONCURRENCY must be a positive integer") from None
    if limit < 1:
        raise ValueError("OPENAI_MAX_CONCURRENCY must be a positive integer")
    return limit


def run_workers[T, R](work: Callable[[T], R], items: Iterable[T], limit: int) -> Iterator[R]:
    """Run a bounded number of work items and yield their results."""
    if limit == 1:
        yield from map(work, items)
        return
    with ThreadPoolExecutor(max_workers=limit) as executor:
        yield from executor.map(work, items, buffersize=limit)
