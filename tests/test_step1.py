"""Step 1 tests. No real API calls: the Anthropic client is replaced with a fake."""

import os
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

FAKE_KEY = "sk-ant-test-not-a-real-key-123"
os.environ["ANTHROPIC_API_KEY"] = FAKE_KEY

from app import main  # noqa: E402
from app.rate_limit import RateLimiter  # noqa: E402


class FakeMessages:
    def __init__(self):
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text="Check-in is from 4pm.")],
        )


class FakeClient:
    def __init__(self):
        self.messages = FakeMessages()


@pytest.fixture
def fake():
    return FakeClient()


@pytest.fixture
def client(fake):
    main.limiter = RateLimiter(max_requests=3)
    main.app.dependency_overrides[main.get_client] = lambda: fake
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def ask(client, text="What time is check-in?"):
    return client.post("/api/chat", json={"messages": [{"role": "user", "content": text}]})


def test_chat_goes_through_backend(client, fake):
    r = ask(client)
    assert r.status_code == 200
    assert r.json() == {"reply": "Check-in is from 4pm."}
    assert fake.messages.calls[0]["model"] == main.MODEL


@pytest.mark.parametrize("path", ["/", "/static/chat.js", "/static/index.html", "/static/style.css"])
def test_nothing_the_browser_downloads_contains_the_key(client, path):
    body = client.get(path).text
    assert FAKE_KEY not in body
    assert "sk-ant" not in body
    assert "api.anthropic.com" not in body


def test_rate_limit_kicks_in(client):
    assert [ask(client).status_code for _ in range(4)] == [200, 200, 200, 429]


def test_rejects_oversized_message(client):
    assert ask(client, "x" * 2001).status_code == 422


def test_last_message_must_be_from_guest(client):
    r = client.post(
        "/api/chat",
        json={"messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]},
    )
    assert r.status_code == 422


def test_upstream_errors_dont_leak_details(client, fake):
    import anthropic
    import httpx2

    async def boom(**kwargs):
        raise anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))

    fake.messages.create = boom
    r = ask(client)
    assert r.status_code == 502
    assert FAKE_KEY not in r.text
