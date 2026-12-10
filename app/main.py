"""Ask the house: the backend.

Step 1: the browser only ever talks to /api/chat on this server. The OpenRouter
API key lives in the server's environment (.env). Nothing the browser downloads
contains it.

Step 2: each question is answered from the guest guide. We find the best pages
(app/guide.py), send them to the model, and ask for an answer plus the exact
sentence it used from each page. Then we check every quote really is on the page
it claims (app/citations.py). Citations that don't check out are dropped, so a
page number shown to a guest is one we verified, not one we took on trust.

The model runs through OpenRouter, so any model can be swapped in with MODEL in .env.
"""

import json
import logging
import os
from pathlib import Path
from typing import Literal

import openai
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.citations import verify_citations
from app.guide import GUIDE_PDF, BM25, Page, load_pages
from app.rate_limit import RateLimiter

load_dotenv()
log = logging.getLogger("uvicorn.error")

OPENROUTER_URL = "https://openrouter.ai/api/v1"
# Cheapest model on OpenRouter (Dec 2026) that supports tools and JSON output. Change in .env.
MODEL = os.getenv("MODEL", "upstage/solar-mini-4-5")
STATIC_DIR = Path(__file__).parent.parent / "static"

if not os.getenv("OPENROUTER_API_KEY"):
    log.warning("OPENROUTER_API_KEY is not set. Put your key in .env and restart the server.")

SYSTEM_PROMPT = """You are "Ask the house", the guest assistant for Casa Amendoeira, \
a holiday rental near Tavira in the Algarve, Portugal.

Answer guests in short, friendly plain text, in the language they write in.
Answer only from the guest guide pages provided with the question. If those pages \
don't answer it, say the guide doesn't cover that and that the host will reply. \
Never guess or make up house details, and don't fill gaps with general knowledge.
You can't see bookings, so you can't give out door codes yet: tell the guest \
the host will send it on their arrival day.

Reply with JSON only, in this shape:
{"answer": "your reply to the guest",
 "citations": [{"page": 3, "quote": "the exact sentence from that page you used"}]}
Copy each quote word for word from the page. Use an empty list if no page was used."""

app = FastAPI(title="Ask the house")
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


class ChatResponse(BaseModel):
    reply: str
    parts: list[ReplyPart] = []
    sources: list[Source] = []
    dropped_citations: int = 0  # citations the model gave that we couldn't verify


def get_client() -> openai.AsyncOpenAI:
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        log.error("No OPENROUTER_API_KEY. Put it in .env and restart the server.")
        raise HTTPException(503, "The assistant isn't set up yet.")
    return openai.AsyncOpenAI(base_url=OPENROUTER_URL, api_key=key)


def client_ip(request: Request) -> str:
    # Behind Cloudflare the real visitor IP is in this header.
    return request.headers.get("cf-connecting-ip") or (
        request.client.host if request.client else "unknown"
    )


@app.post("/api/chat", response_model=ChatResponse)
async def chat(
    body: ChatRequest,
    request: Request,
    client: openai.AsyncOpenAI = Depends(get_client),
) -> ChatResponse:
    if not limiter.allow(client_ip(request)):
        raise HTTPException(429, "Too many messages. Try again in a minute.")
    if body.messages[-1].role != "user":
        raise HTTPException(422, "The last message must be from the guest.")

    # Search with the last two guest messages, so follow-ups like
    # "and how do I turn it on?" still find the right page.
    guest_text = [m.content for m in body.messages if m.role == "user"][-2:]
    pages = search_index.search(" ".join(guest_text))

    history = [m.model_dump() for m in body.messages[:-1]]
    question = {"role": "user", "content": build_question(body.messages[-1].content, pages)}

    try:
        completion = await client.chat.completions.create(
            model=MODEL,
            max_tokens=1024,  # short chat replies; also a cost cap per request
            temperature=0,
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": SYSTEM_PROMPT}, *history, question],
            extra_headers={"X-Title": "Ask the house (demo)"},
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

    content = completion.choices[0].message.content if completion.choices else None
    return to_chat_response(content or "", pages)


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


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/guide.pdf")
async def guide_pdf() -> FileResponse:
    return FileResponse(GUIDE_PDF, media_type="application/pdf")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
