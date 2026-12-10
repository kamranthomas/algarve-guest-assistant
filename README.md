# Ask the house

A guest assistant for **Casa Amendoeira**, a made-up holiday rental near Tavira in the Algarve.
Guests message at 11pm asking for the Wi-Fi password, how the AC works, or their door code.
This repo builds an assistant that answers them, one AI-engineering skill at a time.

The company, the house and the guest guide are fictional. No real guest data is used.

## The five steps

| Step | Skill | Tag | Status |
|---|---|---|---|
| 1 | Call the model from the backend without exposing the API key | `step-1-backend-key` | ✅ |
| 2 | RAG that answers from the guest guide and cites the exact page | `step-2-rag-citations` | — |
| 3 | Make a tool call fail on purpose, and make sure the agent doesn't lie | `step-3-honest-failure` | — |
| 4 | A 10-question eval, run before and after a change | `step-4-eval` | — |
| 5 | Deploy, then use a trace to find the slowest step of a slow request | `step-5-tracing` | — |

Each step has a short write-up in [`docs/`](docs/).

## Run it

Needs Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env        # then put your Anthropic API key in .env
uv sync
uv run uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000.

## Tests

```bash
uv run pytest
```

The tests never call the real API: the Anthropic client is swapped for a fake.

## Stack

Python, FastAPI, the Anthropic Python SDK (Claude Haiku 5.5), and plain HTML and JavaScript.
