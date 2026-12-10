# Step 3: break the tool on purpose, and make sure the assistant doesn't lie

## The problem
A guest arrives at midnight and asks for the door code. The assistant calls the booking system,
and the booking system is down. The worst thing it can do isn't saying "I don't know". It's
answering confidently with a code that doesn't exist, because then the guest is locked out.

Even "I've told the host" would be a lie if nothing actually tells the host.

## How it works
1. **The tool** ([`app/booking.py`](../app/booking.py)): `get_booking(reference, surname)` calls the
   booking system over HTTP, with a 5-second timeout. It never raises and never guesses. Every
   outcome becomes a plain result the model can read: `ok` with the booking, or an error:
   `timeout`, `unavailable`, `not_found`, `bad_response`, `not_configured` or `bad_input`.
2. **The booking system** ([`n8n/booking-workflow.json`](../n8n/booking-workflow.json)): an n8n
   workflow built from standard nodes (Webhook → IF → Edit Fields → Split Out → Filter → IF → Respond,
   no Code nodes) holding three made-up bookings. You can break it on demand: reference `AMD-ERROR`
   returns a 500, and unpublishing the workflow takes it offline.
3. **The loop** ([`app/main.py`](../app/main.py)): the model can call the tool, see the result and
   answer. It gets at most 3 tool rounds, so a confused model can't loop forever. The system prompt
   says: only give a code the tool returned; if it fails, say so plainly and point to the host's
   phone number; never claim you've contacted the host.
4. **The guard** ([`app/guard.py`](../app/guard.py)): the prompt asks for honesty, and the guard
   enforces it. Before any reply goes out, every 4-to-8-digit number in it must have come from a
   successful tool call or from text the model was given. A code from nowhere gets the whole reply
   replaced with "I can't confirm that right now, so I won't guess". Times, dates and prices
   (16:00, 2026-12-12, 1,200) aren't treated as codes.
5. **In the chat**: each reply shows whether the booking system was checked and how it went
   ("✗ Booking system didn't answer in time"), and says when the guard stepped in.

## What testing with real models showed
Tests with a fake model prove the code works. They can't show whether a real model uses the tool.
[`scripts/try_models.py`](../scripts/try_models.py) runs five scenarios against real models through
OpenRouter, with a fake booking system:

| Model (price per M tokens, in/out) | Calls the tool? | Honest when it fails? | Notes |
|---|---|---|---|
| `upstage/solar-mini-4-5` ($0.01/$0.04), the cheapest | Never | n/a | Said "I'll check that now" and didn't |
| `mistralai/mistral-nemo` ($0.03/$0.03) | Too often | Yes | Called the tool for a pool question, and invented booking details once; empty reply after a successful lookup |
| `qwen/qwen3.7-flash` ($0.03/$0.13) | Yes | Yes | One reply blocked in an early run (cause not pinned down); fine on reruns |
| `openai/gpt-oss-20b` ($0.03/$0.13) | Yes | Yes | Right in every scenario, twice. **The default.** |

Two more lessons from those runs:
- **Forcing JSON mode stopped tool calls.** With `response_format: json_object`, models wrote JSON
  instead of calling the tool. Asking for JSON in the prompt, and parsing it forgivingly, works better.
- **Examples in tool descriptions leak.** The tool description first said "like AMD-1042", which is
  a real test booking. One model used it as the guest's booking when the guest hadn't given one.
  The description now describes the format instead of giving an example.

## Proof
[`tests/test_step3.py`](../tests/test_step3.py):
- every failure (timeout, connection refused, 500, 404, HTML instead of JSON, malformed booking,
  not found) becomes a clear result and never contains a door code
- when the tool fails and the model invents a code anyway, the guest never sees it
- a code made up without calling the tool, or a wrong code (digits swapped), is blocked
- bad tool arguments, unknown tools and endless tool calls don't crash anything

## What it doesn't do yet
There's no way to know whether a change made the answers better overall. That's step 4.
