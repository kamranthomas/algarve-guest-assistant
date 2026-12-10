"""Step 5: each request becomes one trace with a timed observation per step.

Uses an in-memory exporter, so nothing is sent anywhere.
"""

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from langfuse import Langfuse
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app import main, tracing
from app.rate_limit import RateLimiter
from tests.fakes import reply


@pytest.fixture
def spans(monkeypatch):
    exporter = InMemorySpanExporter()
    client = Langfuse(public_key="pk-lf-test", secret_key="sk-lf-test", base_url="http://127.0.0.1:9",
                      span_exporter=exporter, flush_at=1)
    monkeypatch.setattr(tracing, "init", lambda client_=None: None)  # keep lifespan from replacing it
    tracing._client = client
    monkeypatch.setattr(main, "limiter", RateLimiter(max_requests=100))
    yield lambda: (client.flush(), exporter.get_finished_spans())[1]
    tracing._client = None


class ScriptedClient:
    """Returns a tool call first, then a final answer."""

    def __init__(self):
        call = SimpleNamespace(id="c1", type="function",
                               function=SimpleNamespace(name="get_booking",
                                                        arguments=json.dumps({"reference": "AMD-1042", "surname": "Silva"})))
        first = SimpleNamespace(content="", tool_calls=[call], model_dump=lambda **_: {"tool_calls": "get_booking"})
        final = reply("Your door code is 4817.").choices[0].message
        final.model_dump = lambda **_: {"content": "final"}
        usage = SimpleNamespace(prompt_tokens=100, completion_tokens=20)
        self.queue = [SimpleNamespace(choices=[SimpleNamespace(message=m)], usage=usage) for m in (first, final)]
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    async def create(self, **_):
        return self.queue.pop(0)


def test_one_trace_with_a_span_per_step(spans, monkeypatch):
    async def fake_booking(reference, surname, http=None):
        return {"ok": True, "booking": {"guest": "Ana Silva", "arrival": "2026-12-12", "departure": "2026-12-19",
                                        "door_code": "4817", "code_active": "from 16:00"}}

    monkeypatch.setattr(main, "get_booking", fake_booking)
    main.app.dependency_overrides[main.get_client] = ScriptedClient
    try:
        with TestClient(main.app) as c:
            r = c.post("/api/chat", json={"messages": [{"role": "user", "content": "Door code? AMD-1042, Silva"}]})
    finally:
        main.app.dependency_overrides.clear()

    assert r.status_code == 200 and "4817" in r.json()["reply"]
    finished = spans()
    names = [s.name for s in finished]
    assert names.count("model") == 2
    assert {"chat", "search", "get_booking", "citation check", "guard"} <= set(names)
    root = next(s for s in finished if s.name == "chat")
    assert all(s.context.trace_id == root.context.trace_id for s in finished)
    assert r.headers["X-Trace-Id"] == format(root.context.trace_id, "032x")


def test_no_keys_means_no_tracing(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    tracing.init()
    assert not tracing.enabled()
    with tracing.span("anything") as obs:
        obs.update(output="ignored")
