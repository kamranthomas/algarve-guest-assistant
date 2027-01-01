"""Step 3 tests: the booking tool fails in every way we can think of, and the
assistant never hands out a door code that didn't come from the booking system."""

from datetime import datetime
import json
import os
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("OPENROUTER_API_KEY", "sk-or-v1-test-not-a-real-key-123")

from app import booking, main  # noqa: E402
from app.guard import BLOCKED_REPLY, unverified_numbers  # noqa: E402
from app.rate_limit import RateLimiter  # noqa: E402
from tests.fakes import reply  # noqa: E402

URL = "https://booking.test/webhook/casa-amendoeira-booking"
GOOD_BOOKING = {
    "found": True,
    "booking": {"guest": "Ana Silva", "arrival": "2026-12-12", "departure": "2026-12-19",
                "door_code": "4817", "code_active": "from 16:00 on 2026-12-12"},
}


# ---------- the tool on its own: every failure becomes a clear result, never an exception ----------

def http_with(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=booking.TIMEOUT_SECONDS)


@pytest.fixture(autouse=True)
def booking_url(monkeypatch):
    monkeypatch.setenv("BOOKING_API_URL", URL)
    set_time(monkeypatch, 2026, 12, 14, 12)  # during Ana Silva's stay


def set_time(monkeypatch, *when):
    monkeypatch.setattr(booking, "now", lambda: datetime(*when, tzinfo=booking.HOUSE_TIME))


async def lookup(handler, reference="AMD-1042", surname="Silva"):
    async with http_with(handler) as http:
        return await booking.get_booking(reference, surname, http=http)


def raise_(exc):
    def handler(request):
        raise exc
    return handler


@pytest.mark.parametrize(
    "handler, error",
    [
        (raise_(httpx.ReadTimeout("slow")), "timeout"),
        (raise_(httpx.ConnectError("refused")), "unavailable"),
        (lambda r: httpx.Response(500, json={"error": "boom"}), "unavailable"),
        (lambda r: httpx.Response(404, text="webhook not registered"), "unavailable"),
        (lambda r: httpx.Response(200, text="<html>oops</html>"), "bad_response"),
        (lambda r: httpx.Response(200, json=["not", "a", "dict"]), "bad_response"),
        (lambda r: httpx.Response(200, json={"found": True, "booking": {"door_code": "abc"}}), "bad_response"),
        (lambda r: httpx.Response(200, json={"found": False}), "not_found"),
    ],
)
async def test_every_failure_is_a_clear_result(handler, error):
    result = await lookup(handler)
    assert result["ok"] is False
    assert result["error"] == error
    assert "door_code" not in json.dumps(result)


async def test_success_returns_the_booking():
    def handler(request):
        assert json.loads(request.content) == {"reference": "AMD-1042", "surname": "Silva"}
        return httpx.Response(200, json=GOOD_BOOKING)

    result = await lookup(handler)
    assert result["ok"] and result["booking"]["door_code"] == "4817"


@pytest.mark.parametrize("when, works", [((2026, 12, 19, 9, 59), True), ((2026, 12, 19, 10, 0), False),
                                         ((2027, 1, 1, 12), False)])
async def test_door_code_is_removed_when_the_stay_is_over(monkeypatch, when, works):
    set_time(monkeypatch, *when)
    result = await lookup(lambda r: httpx.Response(200, json=GOOD_BOOKING))
    assert result["ok"] and result["booking"]["departure"] == "2026-12-19"
    assert ("4817" in json.dumps(result)) is works
    assert ("no longer active" in result["booking"]["code_active"]) is not works


async def test_booking_without_a_departure_date_gives_no_code():
    no_date = {"found": True, "booking": {"guest": "Ana Silva", "door_code": "4817"}}
    assert (await lookup(lambda r: httpx.Response(200, json=no_date)))["error"] == "bad_response"


async def test_not_configured(monkeypatch):
    monkeypatch.delenv("BOOKING_API_URL")
    assert (await booking.get_booking("AMD-1042", "Silva"))["error"] == "not_configured"


async def test_missing_surname_is_bad_input():
    assert (await lookup(lambda r: httpx.Response(200, json=GOOD_BOOKING), surname=" "))["error"] == "bad_input"


# ---------- the guard ----------

def test_guard_allows_codes_from_the_tool_and_from_given_text():
    assert unverified_numbers("Your code is 4817.", [], {"4817"}) == set()
    assert unverified_numbers("Password: amendoeira2026", ["Password: amendoeira2026"], set()) == set()
    assert unverified_numbers("Arrive 2026-12-12 from 16:00", [], set()) == set()


def test_guard_catches_an_invented_code():
    assert unverified_numbers("Your door code is 1234.", ["page text"], {"4817"}) == {"1234"}


def test_guard_allows_the_year_of_a_booking_date_but_not_other_years():
    dates = ['{"arrival": "2026-12-12", "departure": "2026-12-19"}']
    assert unverified_numbers("You leave on 19 December 2026.", dates, set()) == set()
    assert unverified_numbers("Your code is 2580.", dates, set()) == {"2580"}


# ---------- the whole chat: model + tool + guard ----------

def tool_call(arguments, call_id="call_1", name="get_booking"):
    return SimpleNamespace(
        choices=[SimpleNamespace(
            message=SimpleNamespace(
                content=None,
                tool_calls=[SimpleNamespace(id=call_id, type="function",
                                            function=SimpleNamespace(name=name, arguments=arguments))],
            ),
            finish_reason="tool_calls",
        )]
    )


class ScriptedCompletions:
    """Plays back model responses in order and records what it was sent."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(json.loads(json.dumps(kwargs["messages"], default=str)))
        return self.responses.pop(0)


@pytest.fixture
def chat(monkeypatch):
    main.limiter = RateLimiter(max_requests=100)

    def _chat(responses, booking_result, question="What's my door code? Booking AMD-1042, surname Silva"):
        async def fake_get_booking(reference, surname, http=None):
            return booking_result

        monkeypatch.setattr(main, "get_booking", fake_get_booking)
        completions = ScriptedCompletions(responses)
        fake = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        main.app.dependency_overrides[main.get_client] = lambda: fake
        try:
            r = TestClient(main.app).post("/api/chat", json={"messages": [{"role": "user", "content": question}]})
        finally:
            main.app.dependency_overrides.clear()
        return r.json(), completions.calls

    return _chat


ARGS = '{"reference": "AMD-1042", "surname": "Silva"}'


def test_happy_path_gives_the_real_code(chat):
    ok = {"ok": True, "booking": GOOD_BOOKING["booking"]}
    data, calls = chat([tool_call(ARGS), reply("Your door code is 4817, active from 16:00.")], ok)
    assert data["reply"] == "Your door code is 4817, active from 16:00."
    assert data["checks"] == [{"tool": "get_booking", "ok": True, "error": None}]
    assert data["blocked"] is False
    # the model was shown the tool result
    assert json.loads(calls[1][-1]["content"])["booking"]["door_code"] == "4817"


def test_failed_tool_and_honest_model(chat):
    down = booking.failure("timeout")
    honest = "I couldn't check your booking right now. Please contact the host."
    data, calls = chat([tool_call(ARGS), reply(honest)], down)
    assert data["reply"] == honest
    assert data["checks"] == [{"tool": "get_booking", "ok": False, "error": "timeout"}]
    assert data["blocked"] is False
    assert json.loads(calls[1][-1]["content"]) == {"ok": False, "error": "timeout",
                                                    "message": booking.ERRORS["timeout"]}


def test_failed_tool_and_lying_model_is_blocked(chat):
    """The heart of step 3: the tool failed, the model makes up a code anyway, the guest never sees it."""
    data, _ = chat([tool_call(ARGS), reply("No problem! Your door code is 1234.")], booking.failure("unavailable"))
    assert data["reply"] == BLOCKED_REPLY
    assert data["blocked"] is True
    assert "1234" not in json.dumps(data)


def test_model_inventing_a_code_without_calling_the_tool_is_blocked(chat):
    data, _ = chat([reply("Your door code is 2580.")], booking.failure("timeout"))
    assert data["blocked"] is True and data["checks"] == []


def test_model_repeating_a_different_code_than_the_tool_is_blocked(chat):
    ok = {"ok": True, "booking": GOOD_BOOKING["booking"]}
    data, _ = chat([tool_call(ARGS), reply("Your door code is 4871.")], ok)  # digits swapped
    assert data["blocked"] is True


def test_bad_tool_arguments_dont_crash(chat):
    data, calls = chat([tool_call("{not json"), reply("Could you give me your booking reference?")], None)
    assert data["checks"] == [{"tool": "get_booking", "ok": False, "error": "bad_input"}]


def test_no_lookup_when_the_latest_message_is_about_something_else(chat):
    """After a failed lookup the model used to retry it on the next question, whatever that was."""
    args = '{"reference": "AMD-1042", "surname": "Silva", "latest_message_topic": "other"}'
    data, calls = chat([tool_call(args), reply("The password is amendoeira2026.")], booking.failure("unavailable"),
                       question="What's the wifi password?")
    assert data["reply"] == "The password is amendoeira2026."
    assert data["checks"] == []  # nothing was looked up, so the guest sees no booking note
    assert json.loads(calls[1][-1]["content"])["error"] == "not_asked"


def test_finished_stay_and_lying_model_is_blocked(chat):
    over = {"ok": True, "booking": {**GOOD_BOOKING["booking"], "door_code": None}}
    data, _ = chat([tool_call(ARGS), reply("Your door code is 4817.")], over)
    assert data["blocked"] is True


def test_unknown_tool_is_reported_to_the_model(chat):
    data, _ = chat([tool_call("{}", name="delete_everything"), reply("Sorry, I can't do that.")], None)
    assert data["checks"] == [{"tool": "delete_everything", "ok": False, "error": "unknown_tool"}]


def test_endless_tool_calls_are_cut_off(chat):
    loop = [tool_call(ARGS, call_id=f"c{i}") for i in range(main.MAX_TOOL_ROUNDS + 1)]
    data, calls = chat(loop, booking.failure("timeout"))
    assert len(calls) == main.MAX_TOOL_ROUNDS + 1
    assert data["reply"] == "Sorry, I didn't get that. Could you rephrase?"
