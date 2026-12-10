"""Step 3: the booking tool, and every way it can fail.

The assistant can look up a booking (dates and door code) by calling an HTTP API.
Live, that API is an n8n webhook (n8n/booking-workflow.json). In tests it's a fake.

The rule: this function never raises and never guesses. It returns either
{"ok": true, "booking": {...}} or {"ok": false, "error": "<what went wrong>"},
and that result is what the model sees.
"""

import os

import httpx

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
            },
            "required": ["reference", "surname"],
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
    "bad_input": "A booking reference and surname are both needed.",
}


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
    return {
        "ok": True,
        "booking": {
            "guest": booking.get("guest"),
            "arrival": booking.get("arrival"),
            "departure": booking.get("departure"),
            "door_code": booking["door_code"],
            "code_active": booking.get("code_active"),
        },
    }
