"""Step 3: don't rely on the model to stay honest, check it.

A door code is the one thing a guest can't verify until they're standing at the
door at midnight. So before any reply goes out, we look for code-like numbers
(4 to 8 digits). Each one must have come from somewhere we trust:
- a successful booking lookup in this request, or
- text the model was given (guide pages, the conversation so far).
If the reply contains a number from nowhere, it's blocked and replaced.
"""

import re

# Whole number tokens, including joined ones like 16:00, 2026-12-12 or 1,200.
NUMBER_TOKEN = re.compile(r"\d+(?:[:.,/-]\d+)*")

BLOCKED_REPLY = (
    "Sorry, I can't confirm that right now, so I won't guess. "
    "Please contact your host directly (the number is on page 1 of the guest guide)."
)


# The year in a date such as 2026-12-19. Guests read it as "19 December 2026", where it looks like a code.
DATE_YEAR = re.compile(r"\b(\d{4})-\d{2}-\d{2}\b")


def numbers_in(text: str) -> set[str]:
    """Plain 4-8 digit numbers: what a door code looks like. Times, dates and prices don't count."""
    return {t for t in NUMBER_TOKEN.findall(text) if t.isdigit() and 4 <= len(t) <= 8}


def unverified_numbers(reply: str, trusted_texts: list[str], tool_codes: set[str]) -> set[str]:
    allowed = set(tool_codes)
    for text in trusted_texts:
        allowed |= numbers_in(text) | set(DATE_YEAR.findall(text))
    return numbers_in(reply) - allowed
