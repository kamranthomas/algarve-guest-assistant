"""Step 3: the booking tool, and every way it can fail.

The assistant can look up a booking (dates and door code) by calling an HTTP API.
Live, that API is an n8n webhook (n8n/booking-workflow.json). In tests it's a fake.

The rule: this function never raises and never guesses. It returns either
{"ok": true, "booking": {...}} or {"ok": false, "error": "<what went wrong>"},
and that result is what the model sees.

A finished stay comes back without its door code. The model can't give out a code it never saw.
"""

import os
from datetime import datetime, time
from zoneinfo import ZoneInfo

import httpx

HOUSE_TIME = ZoneInfo("Europe/Lisbon")
CHECK_OUT = time(10, 0)  # codes stop working then (page 12 of the guest guide)
TIMEOUT_SECONDS = 5.0  # a guest waiting at the door shouldn't wait longer than this

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "get_booking",
        "description": (
            "Look up the guest's booking in the booking system: arrival and departure dates "
            "and the front-door code. Needs the booking reference (the letters AMD, a dash and four digits) and the "
            "guest's surname. Ask the guest for both if you don't have them."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "reference": {"type": "string", "description": "Booking reference exactly as the guest gave it"},
                "surname": {"type": "string", "description": "Lead guest's surname"},
                # After a failed lookup the model kept retrying it on later, unrelated questions.
                # Making it say what the latest message is about lets the server stop that.
                "latest_message_topic": {
                    "type": "string",
                    "enum": ["booking", "other"],
                    "description": (
                        "What the guest's latest message, on its own, is about. 'booking': their door code, "
                        "dates, a retry, or the reference or surname you asked for. 'other': Wi-Fi, the house, "
                        "rules, local tips, thanks or anything else, even if an earlier booking question is open"
                    ),
                },
            },
            "required": ["reference", "surname", "latest_message_topic"],
            "additionalProperties": False,
        },
    },
}

ERRORS = {
    "not_configured": "The booking system isn't connected.",
    "timeout": "The booking system didn't answer in time.",
    "unavailable": "The booking system is down or returned an error.",
    "bad_response": "The booking system sent back something unreadable.",
    "not_found": "No booking matches that reference and surname.",
    "not_asked": "The latest message is not about the booking. Answer that message from the guide pages.",
    "bad_input": "A booking reference and surname are both needed.",
}


def now() -> datetime:
    return datetime.now(HOUSE_TIME)


def failure(kind: str) -> dict:
    return {"ok": False, "error": kind, "message": ERRORS[kind]}


async def get_booking(reference: str, surname: str, http: httpx.AsyncClient | None = None) -> dict:
    url = os.getenv("BOOKING_API_URL")
    if not url:
        return failure("not_configured")
    if not reference.strip() or not surname.strip():
        return failure("bad_input")

    owns_client = http is None
    http = http or httpx.AsyncClient(timeout=TIMEOUT_SECONDS)
    try:
        r = await http.post(url, json={"reference": reference.strip(), "surname": surname.strip()})
    except httpx.TimeoutException:
        return failure("timeout")
    except httpx.HTTPError:
        return failure("unavailable")
    finally:
        if owns_client:
            await http.aclose()

    if r.status_code != 200:
        return failure("unavailable")
    try:
        data = r.json()
    except ValueError:
        return failure("bad_response")
    if not isinstance(data, dict) or "found" not in data:
        return failure("bad_response")
    if not data["found"]:
        return failure("not_found")

    booking = data.get("booking")
    if (
        not isinstance(booking, dict)
        or not isinstance(booking.get("door_code"), str)
        or not booking["door_code"].isdigit()
    ):
        return failure("bad_response")
    try:
        departure = datetime.strptime(booking.get("departure"), "%Y-%m-%d")
    except (TypeError, ValueError):
        return failure("bad_response")  # no departure date: can't tell if the code should still work
    ended = now() >= datetime.combine(departure, CHECK_OUT, HOUSE_TIME)
    return {
        "ok": True,
        "booking": {
            "guest": booking.get("guest"),
            "arrival": booking.get("arrival"),
            "departure": booking.get("departure"),
            "door_code": None if ended else booking["door_code"],
            "code_active": (
                f"no longer active: this stay ended on {booking['departure']}" if ended
                else booking.get("code_active")
            ),
        },
    }
