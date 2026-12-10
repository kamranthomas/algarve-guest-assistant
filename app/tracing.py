"""Step 5: tracing with Langfuse.

Each /api/chat request becomes one trace, with a child observation per step:
search, each model call, each booking lookup, the citation check and the guard.
Langfuse shows how long each one took, so the slowest step is visible, not guessed.

Tracing is optional. Without LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY in .env,
every span below is a no-op and the app behaves exactly as before.
Traces go to Langfuse in a background thread, so they don't slow replies down.
"""

import logging
import os
from contextlib import contextmanager
from typing import Any, Iterator

from langfuse import Langfuse

log = logging.getLogger("uvicorn.error")


class _NoOp:
    id = None
    trace_id = None

    def update(self, **_: Any) -> "_NoOp":
        return self


_client: Langfuse | None = None


def init(client: Langfuse | None = None) -> None:
    """Use the given client (tests), or build one from the environment if keys are set."""
    global _client
    if client is not None:
        _client = client
    elif os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
        # Reads LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY and LANGFUSE_BASE_URL itself.
        _client = Langfuse(environment=os.getenv("LANGFUSE_ENVIRONMENT") or "development")
        log.info("Langfuse tracing is on")
    else:
        _client = None


def enabled() -> bool:
    return _client is not None


@contextmanager
def span(name: str, as_type: str = "span", **fields: Any) -> Iterator[Any]:
    """One timed step. `as_type` is a Langfuse type: span, generation, retriever, tool, guardrail."""
    if _client is None:
        yield _NoOp()
        return
    with _client.start_as_current_observation(name=name, as_type=as_type, **fields) as obs:
        yield obs


def current_trace_id() -> str | None:
    return _client.get_current_trace_id() if _client else None


def flush() -> None:
    if _client is not None:
        _client.flush()
