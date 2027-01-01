"""Step 1 tests: the key stays on the server. No real API calls."""

import os

import pytest
from fastapi.testclient import TestClient

FAKE_KEY = "sk-or-v1-test-not-a-real-key-123"
os.environ["OPENROUTER_API_KEY"] = FAKE_KEY

from app import main  # noqa: E402
from app.rate_limit import RateLimiter  # noqa: E402
from tests.fakes import FakeClient  # noqa: E402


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
    assert r.json()["reply"] == "Check-in is from 16:00."
    assert fake.completions.calls[0]["model"] == main.MODEL


@pytest.mark.parametrize("path", ["/", "/static/chat.js", "/static/index.html", "/static/style.css"])
def test_nothing_the_browser_downloads_contains_the_key(client, path):
    body = client.get(path).text
    assert FAKE_KEY not in body
    assert "sk-or" not in body
    assert "openrouter.ai" not in body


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
    import httpx
    import openai

    async def boom(**kwargs):
        raise openai.APIConnectionError(request=httpx.Request("POST", "https://openrouter.ai/api/v1"))

    fake.completions.create = boom
    r = ask(client)
    assert r.status_code == 502
    assert FAKE_KEY not in r.text


def test_missing_key_gives_clear_error_not_a_crash(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    main.limiter = RateLimiter(max_requests=3)
    r = ask(TestClient(main.app))
    assert r.status_code == 503
    assert r.json()["detail"] == "The assistant isn't set up yet."


def test_browsers_check_for_a_new_page(client):
    assert client.get("/").headers["cache-control"] == "no-cache"
