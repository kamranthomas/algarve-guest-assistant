# Step 5: deploy it, then let a trace say where the time goes

## The problem
Door-code questions on the live demo felt slow. The tempting move is to guess (the n8n lookup? the
Raspberry Pi?) and start optimising. A trace replaces the guess with a measurement.

## What I built
- **Deployed** at [demo-guest-assistant.kamranthomas.com](https://demo-guest-assistant.kamranthomas.com): Docker on my Raspberry Pi,
  next to my website, published through the same Cloudflare tunnel ([deploy notes](deploy-pi.md)).
- **Tracing with Langfuse** ([`app/tracing.py`](../app/tracing.py)): every request is one trace,
  with a timed child for each step: `search`, each `model` call (with token counts), each `get_booking`
  lookup, the `citation check` and the `guard`. Traces are sent in the background, so they don't
  slow replies down. Without Langfuse keys, tracing is off and nothing changes.
- Every reply carries an `X-Trace-Id` header, so a specific slow request can be found in Langfuse.
- The chat page says questions are logged, because now they are.

## What the traces showed
Eight real questions against the live site (10 Dec 2026, `openai/gpt-oss-20b`):

| Question | Total | Search | Model #1 | n8n lookup | Model #2 | Checks |
|---|---|---|---|---|---|---|
| What time is check-in? | 1.1 s | 0 ms | 1.1 s | | | 1 ms |
| What's the wifi? | 1.0 s | 1 ms | 1.0 s | | | 1 ms |
| Can we bring our dog? | 1.9 s | 0 ms | 1.9 s | | | 1 ms |
| Is there a gym? | 0.7 s | 1 ms | 0.7 s | | | 1 ms |
| Where's the nearest beach? | 1.3 s | 0 ms | 1.3 s | | | 1 ms |
| Door code, valid booking | **8.0 s** | 0 ms | 0.9 s | 0.5 s | **6.6 s** | 2 ms |
| Door code, wrong surname | 5.2 s | 0 ms | 0.3 s | 0.4 s | 4.5 s | 1 ms |
| Door code, booking system error | 3.2 s | 1 ms | 1.4 s | 0.3 s | 1.5 s | 1 ms |

**The slowest step is the second model call**, the one that writes the answer after the booking
lookup. In the slowest request it took 6.6 of 8 seconds and produced **549 output tokens to say
"Your door code is 4817."** gpt-oss-20b is a reasoning model: most of those tokens are hidden
thinking (300–400 reasoning tokens in my follow-up runs).

What the trace ruled out is just as useful:
- **n8n isn't the problem**: 0.3–0.5 s per lookup.
- **My own code isn't either**: search, citation check and guard add up to about 2 ms.
- **The Pi isn't**: all the slow time is spent waiting on the model API.

## The obvious fix, measured
OpenRouter lets you ask a reasoning model to think less (`reasoning.effort`). I added a
`REASONING_EFFORT` setting and measured it:

| Effort | Door-code reply (median) | Eval (step 4) | Failures in ~30 extra requests |
|---|---|---|---|
| default | 3.3 s | 30/30 | none seen |
| medium | 3.7 s | 30/30 | none seen |
| low | **1.9 s** | 30/30 | **2**: one empty reply, and one call to a tool named "JSON" that doesn't exist, which the provider rejected |

`low` is almost twice as fast and passes the eval, but it breaks in ways ten questions didn't catch.
A guest getting an error is worse than a guest waiting three seconds, so **the live demo stays on the
default**. The setting is there to switch on once those failures are handled (for example by retrying
at default effort when a call fails).

## Lessons
- Measure first. My guesses were n8n and the Pi. Both were wrong.
- Token counts in the trace explained the time: a short answer that's slow means hidden thinking.
- A passing eval is necessary, not sufficient. 30 runs didn't catch a failure that happens about
  once in 15. More runs, or a check that the reply isn't empty, would have.
- I also had to fix my eval: it marked "the guide pages don't cover that" as a failure because I
  hadn't listed "don't cover" as an accepted phrasing. Graders need testing too.
