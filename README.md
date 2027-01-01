# Ask the house

A guest assistant for **Casa Amendoeira**, a made-up holiday rental near Tavira in the Algarve.
Guests message at 11pm asking for the Wi-Fi password, how the AC works, or their door code.
This repo builds an assistant that answers them, one AI-engineering skill at a time.

**Try it:** [demo-guest-assistant.kamranthomas.com](https://demo-guest-assistant.kamranthomas.com)

The company, the house and the guest guide are fictional. No real guest data is used.

The page shows the chat next to the guest guide. When an answer uses the guide, the guide opens at
that page with the exact sentence highlighted. The "Test the assistant" buttons show a door code from
a booking, a booking system that is down, and a question the guide does not cover.

## The five steps

| Step | Skill | Tag | Status |
|---|---|---|---|
| 1 | Call the model from the backend without exposing the API key | `step-1-backend-key` | ✅ |
| 2 | RAG that answers from the guest guide and cites the exact page | `step-2-rag-citations` | ✅ |
| 3 | Make a tool call fail on purpose, and make sure the agent doesn't lie | `step-3-honest-failure` | ✅ |
| 4 | A 10-question eval, run before and after a change | `step-4-eval` | ✅ 21/30 → 30/30 |
| 5 | Deploy, then use a trace to find the slowest step of a slow request | `step-5-tracing` | ✅ live, slowest step found |

Each step has a short write-up in [`docs/`](docs/).

## Run it

Needs Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env        # once only; then put your OpenRouter key in .env
uv sync
uv run uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000.

## Tests and eval

```bash
uv run pytest                              # fast, no API calls
uv run python evals/run.py my-change       # 10 real questions x 3 runs, a fraction of a cent
uv run python evals/compare.py before my-change
```

The tests never call the real API: the model client is swapped for a fake.

## Stack

Python, FastAPI, the OpenAI Python SDK pointed at [OpenRouter](https://openrouter.ai), pypdf, and plain HTML and JavaScript.
Any OpenRouter model works: set `MODEL` in `.env`. The default, `openai/gpt-oss-20b`, is the cheapest
model that passed the step 3 tool scenarios (see [docs/step-3](docs/step-3-honest-failure.md)).
The booking system is an n8n workflow: see [`n8n/`](n8n/).

To compare models on the step 3 scenarios (costs a fraction of a cent):

```bash
uv run python scripts/try_models.py openai/gpt-oss-20b upstage/solar-mini-4-5
```
Retrieval is BM25 keyword search written in plain Python: no embeddings or vector database.

To rebuild the guest guide PDF after editing `scripts/guide_content.py`:

```bash
cd scripts && uv run --group tools python make_guide.py
```
