"""Ask the house: the backend.

Step 1: the browser only ever talks to /api/chat on this server. The OpenRouter
API key lives in the server's environment (.env). Nothing the browser downloads
contains it.

Step 2: each question is answered from the guest guide. We find the best pages
(app/guide.py), send them to the model, and ask for an answer plus the exact
sentence it used from each page. Then we check every quote really is on the page
it claims (app/citations.py). Citations that don't check out are dropped, so a
page number shown to a guest is one we verified, not one we took on trust.

Step 3: the assistant can look up a booking (app/booking.py) through a tool.
When that tool fails, the model is told exactly how, and before any reply goes
out the server checks it for door codes that didn't come from the tool
(app/guard.py). A made-up code is blocked, whatever the model says.

Step 5: every request is traced (app/tracing.py), step by step, so a slow reply
can be taken apart: search, each model call, each booking lookup, the checks.

The model runs through OpenRouter, so any model can be swapped in with MODEL in .env.
"""

import json
import logging
import os
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from typing import Literal

import openai
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.booking import TOOL_SCHEMA, failure, get_booking
from app.citations import verify_citations
from app.guard import BLOCKED_REPLY, unverified_numbers
from app.guide import GUIDE_PDF, BM25, Page, load_pages, paragraphs
from app import tracing
from app.rate_limit import RateLimiter

load_dotenv()
log = logging.getLogger("uvicorn.error")

OPENROUTER_URL = "https://openrouter.ai/api/v1"
# Cheapest model that handled the step 3 tool tests (Dec 2026, see docs/step-3). Change in .env.
MODEL = os.getenv("MODEL", "openai/gpt-oss-20b")
STATIC_DIR = Path(__file__).parent.parent / "static"
MAX_TOOL_ROUNDS = 3  # stop a confused model from calling tools forever
# How hard a reasoning model thinks before answering (OpenRouter's unified "reasoning" setting).
# Empty = the model's default. Step 5's trace showed default thinking was the slowest step.
REASONING_EFFORT = os.getenv("REASONING_EFFORT", "")

if not os.getenv("OPENROUTER_API_KEY"):
    log.warning("OPENROUTER_API_KEY is not set. Put your key in .env and restart the server.")

SYSTEM_PROMPT = """You are "Ask the house", the guest assistant for Casa Amendoeira, \
a holiday rental near Tavira in the Algarve, Portugal.

Answer guests in short, friendly plain text, in the language they write in.
Answer only from the guest guide pages provided with the question. If those pages \
don't answer it, say the guide doesn't cover that and that the host will reply. \
Never guess or make up house details, and don't fill gaps with general knowledge.
Booking questions (door code, arrival or departure dates): use the get_booking tool. \
You need the booking reference and the guest's surname; ask for them if you don't have them. \
Use the tool only when the guest's latest message is about their booking. If it is about \
anything else, answer that and leave earlier booking questions alone. \
When get_booking finds the booking, answer from what it returned, not from the guide pages. \
Only give a door code that get_booking returned in this conversation. If it returns no door \
code because the stay has ended, say the stay has ended and the code no longer works. If the tool fails \
or finds nothing, say plainly that you couldn't check the booking, never guess a code \
or a date, and suggest contacting the host (phone on page 1 of the guest guide). \
Don't claim you've contacted the host: you can't.

Reply with JSON only, in this shape:
{"answer": "your reply to the guest",
 "citations": [{"page": 3, "quote": "the exact sentence from that page you used"}]}
Copy each quote word for word from the page. Use an empty list if no page was used."""

@asynccontextmanager
async def lifespan(_: FastAPI):
    tracing.init()
    yield
    tracing.flush()  # send any traces still queued before the server stops


app = FastAPI(title="Ask the house", lifespan=lifespan)
limiter = RateLimiter(max_requests=int(os.getenv("RATE_LIMIT_PER_MINUTE", "10")))
search_index = BM25(load_pages())


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    # Caps keep one visitor from sending a novel and running up the bill.
    content: str = Field(min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)


class Source(BaseModel):
    page: int
    title: str
    quote: str  # a sentence we checked really is on that page


class ReplyPart(BaseModel):
    text: str
    pages: list[int] = []


class ToolCheck(BaseModel):
    tool: str
    ok: bool
    error: str | None = None  # e.g. "timeout", "not_found"


class ChatResponse(BaseModel):
    reply: str
    parts: list[ReplyPart] = []
    sources: list[Source] = []
    dropped_citations: int = 0  # citations the model gave that we couldn't verify
    checks: list[ToolCheck] = []  # tool calls made for this reply, and how they went
    blocked: bool = False  # True if the guard replaced a reply containing an unverified code


@lru_cache(maxsize=1)
def _client(key: str) -> openai.AsyncOpenAI:
    # One shared client for the whole server, so connections are reused (and closed properly).
    return openai.AsyncOpenAI(base_url=OPENROUTER_URL, api_key=key)


def get_client() -> openai.AsyncOpenAI:
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        log.error("No OPENROUTER_API_KEY. Put it in .env and restart the server.")
        raise HTTPException(503, "The assistant isn't set up yet.")
    return _client(key)


def client_ip(request: Request) -> str:
    # Behind Cloudflare the real visitor IP is in this header.
    return request.headers.get("cf-connecting-ip") or (
        request.client.host if request.client else "unknown"
    )


@app.post("/api/chat", response_model=ChatResponse)
async def chat(
    body: ChatRequest,
    request: Request,
    response: Response,
    client: openai.AsyncOpenAI = Depends(get_client),
) -> ChatResponse:
    if not limiter.allow(client_ip(request)):
        raise HTTPException(429, "Too many messages. Try again in a minute.")
    if body.messages[-1].role != "user":
        raise HTTPException(422, "The last message must be from the guest.")

    with tracing.span("chat", input=body.messages[-1].content, metadata={"turns": len(body.messages)}) as trace:
        trace_id = tracing.current_trace_id()
        if trace_id:
            response.headers["X-Trace-Id"] = trace_id  # find this request in Langfuse
        result = await answer(body, client)
        trace.update(
            output=result.reply,
            metadata={"blocked": result.blocked, "checks": [c.model_dump() for c in result.checks],
                      "pages": [s.page for s in result.sources]},
        )
        return result


async def answer(body: ChatRequest, client: openai.AsyncOpenAI) -> ChatResponse:
    # Search with the last two guest messages, so follow-ups like
    # "and how do I turn it on?" still find the right page.
    guest_text = [m.content for m in body.messages if m.role == "user"][-2:]
    with tracing.span("search", as_type="retriever", input=" ".join(guest_text)) as obs:
        pages = search_index.search(" ".join(guest_text))
        obs.update(output=[p.number for p in pages])

    history = [m.model_dump() for m in body.messages[:-1]]
    question = {"role": "user", "content": build_question(body.messages[-1].content, pages)}

    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *history, question]
    checks: list[ToolCheck] = []
    tool_codes: set[str] = set()
    tool_results: list[str] = []  # successful lookups count as trusted text too
    content = None

    for _ in range(MAX_TOOL_ROUNDS + 1):
        message = await call_model(client, messages)
        tool_calls = (getattr(message, "tool_calls", None) or []) if message else []
        if not tool_calls:
            content = message.content if message else None
            break
        messages.append(
            {
                "role": "assistant",
                "content": message.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                    }
                    for tc in tool_calls
                ],
            }
        )
        for tc in tool_calls:
            with tracing.span(tc.function.name, as_type="tool", input=tc.function.arguments) as obs:
                result = await run_tool(tc.function.name, tc.function.arguments)
                obs.update(output=result, level="DEFAULT" if result["ok"] else "WARNING")
            if result.get("error") == "not_asked":
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(result)})
                continue  # no lookup was made, so there is nothing to show the guest
            checks.append(ToolCheck(tool=tc.function.name, ok=result["ok"], error=result.get("error")))
            if result["ok"]:
                if result["booking"]["door_code"]:  # empty when the stay is over
                    tool_codes.add(result["booking"]["door_code"])
                tool_results.append(json.dumps(result))
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(result)})
    else:
        log.warning("Model kept calling tools after %d rounds; giving up", MAX_TOOL_ROUNDS)

    with tracing.span("citation check", as_type="guardrail") as obs:
        response = to_chat_response(content or "", pages)
        obs.update(output={"kept": [s.page for s in response.sources], "dropped": response.dropped_citations})
    response.checks = checks

    # The guard: any code-like number must come from the tool or from text the model was given.
    trusted = [SYSTEM_PROMPT, json.dumps(TOOL_SCHEMA)] + [p.text for p in pages]
    trusted += [m.content for m in body.messages] + tool_results
    with tracing.span("guard", as_type="guardrail") as obs:
        unverified = unverified_numbers(response.reply, trusted, tool_codes)
        obs.update(output={"blocked": bool(unverified)})
    if unverified:
        log.warning("Blocked a reply containing a number that no tool or document provided")
        return ChatResponse(reply=BLOCKED_REPLY, checks=checks, blocked=True)
    return response


async def call_model(client: openai.AsyncOpenAI, messages: list[dict]):
    with tracing.span("model", as_type="generation", model=MODEL, input=messages,
                      model_parameters={"temperature": 0, "max_tokens": 1024}) as obs:
        message, usage = await _create(client, messages)
        if tracing.enabled():
            obs.update(
                output=message.model_dump(exclude_none=True) if message else None,
                usage_details={"input": usage.prompt_tokens, "output": usage.completion_tokens} if usage else None,
            )
        return message


async def _create(client: openai.AsyncOpenAI, messages: list[dict]):
    try:
        completion = await client.chat.completions.create(
            model=MODEL,
            max_tokens=1024,  # short chat replies; also a cost cap per request
            temperature=0,
            # No forced JSON mode: with it on, cheap models skip tool calls and just write JSON.
            # The prompt asks for JSON and parse_reply copes when a model doesn't comply.
            tools=[TOOL_SCHEMA],
            messages=messages,
            extra_headers={"X-Title": "Ask the house (demo)"},
            extra_body={"reasoning": {"effort": REASONING_EFFORT}} if REASONING_EFFORT else None,
        )
    except openai.AuthenticationError:
        log.error("OpenRouter rejected the API key. Check OPENROUTER_API_KEY in .env.")
        raise HTTPException(503, "The assistant isn't set up yet.")
    except openai.RateLimitError:
        raise HTTPException(503, "The assistant is busy. Try again shortly.")
    except openai.APIStatusError as e:
        # e.g. 402 = out of OpenRouter credit. Log it, but don't leak details to the browser.
        log.error("OpenRouter error %s: %s", e.status_code, e.message)
        raise HTTPException(502, "The assistant is unavailable right now.")
    except openai.APIConnectionError:
        raise HTTPException(502, "The assistant is unavailable right now.")
    message = completion.choices[0].message if completion.choices else None
    return message, getattr(completion, "usage", None)


async def run_tool(name: str, arguments: str) -> dict:
    if name != "get_booking":
        return {"ok": False, "error": "unknown_tool", "message": f"There is no tool called {name}."}
    try:
        args = json.loads(arguments or "{}")
    except json.JSONDecodeError:
        return failure("bad_input")
    if not isinstance(args, dict):
        return failure("bad_input")
    if args.get("latest_message_topic") == "other":
        return failure("not_asked")
    return await get_booking(str(args.get("reference", "")), str(args.get("surname", "")))


def build_question(text: str, pages: list[Page]) -> str:
    """The guest's question, preceded by the retrieved guide pages."""
    if not pages:
        return f"No guide pages matched this question.\n\nGuest question: {text}"
    blocks = "\n\n".join(
        f'<page number="{p.number}" title="{p.title}">\n{p.text}\n</page>' for p in pages
    )
    return f"Guest guide pages:\n\n{blocks}\n\nGuest question: {text}"


def parse_reply(content: str) -> tuple[str, list]:
    """Read the model's JSON. Cheap models sometimes wrap it in text, so find the braces."""
    start, end = content.find("{"), content.rfind("}")
    try:
        data = json.loads(content[start : end + 1]) if start != -1 else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("answer"), str):
        return content.strip(), []  # not JSON: show the text, but no sources
    citations = data.get("citations")
    return data["answer"].strip(), citations if isinstance(citations, list) else []


def to_chat_response(content: str, pages: list[Page]) -> ChatResponse:
    answer, claimed = parse_reply(content)
    if not answer:
        return ChatResponse(reply="Sorry, I didn't get that. Could you rephrase?")
    verified, dropped = verify_citations(claimed, pages)
    if dropped:
        log.info("Dropped %d unverified citation(s)", dropped)
    sources = [Source(page=c.page.number, title=c.page.title, quote=c.quote) for c in verified]
    cited_pages = sorted({s.page for s in sources})
    return ChatResponse(
        reply=answer,
        parts=[ReplyPart(text=answer, pages=cited_pages)],
        sources=sources,
        dropped_citations=dropped,
    )


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True}


@app.get("/")
async def index() -> FileResponse:
    # "no-cache" = check for a new version every time; without it browsers keep showing an old page.
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/guide")
async def guide() -> list[dict]:
    """The guide as text, so the page can open it at the sentence an answer came from."""
    return [{"number": p.number, "title": p.title, "paragraphs": paragraphs(p)} for p in search_index.pages]


@app.get("/guide.pdf")
async def guide_pdf() -> FileResponse:
    return FileResponse(GUIDE_PDF, media_type="application/pdf")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
