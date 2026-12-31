"""Exponential backoff retry helper."""

from __future__ import annotations

import time
from collections.abc import Callable


def with_backoff[T](
    fn: Callable[[], T],
    retries: int = 3,
    base_delay: float = 1.0,
    factor: float = 2.0,
) -> T:
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            return fn()
        except Exception as e:
            last_exc = e
            if attempt >= retries:
                break
            time.sleep(base_delay * (factor**attempt))
    assert last_exc is not None
    raise last_exc
