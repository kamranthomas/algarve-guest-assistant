"""Step 1: call Claude from the backend, never from the browser.

The browser only ever talks to /api/chat on this server. The API key lives in
the server's environment (.env) and is read by the Anthropic client here.
Nothing the browser downloads contains it.
"""

import os
from pathlib import Path
from typing import Literal

import anthropic
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.rate_limit import RateLimiter

load_dotenv()

MODEL = os.getenv("MODEL", "claude-haiku-5-5")
STATIC_DIR = Path(__file__).parent.parent / "static"

SYSTEM_PROMPT = """You are "Ask the house", the guest assistant for Casa Amendoeira, \
a holiday rental near Tavira in the Algarve, Portugal.

Answer guests in short, friendly plain text, in the language they write in.
You do not have the house guide yet, so you don't know house-specific details \
(Wi-Fi, door codes, check-in times, appliances, rules). If a guest asks about \
one, say you don't have that information and that the host will reply. \
Never guess or make up house details."""

app = FastAPI(title="Ask the house")
limiter = RateLimiter(max_requests=int(os.getenv("RATE_LIMIT_PER_MINUTE", "10")))


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    # Caps keep one visitor from sending a novel and running up the bill.
    content: str = Field(min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)


class ChatResponse(BaseModel):
    reply: str


def get_client() -> anthropic.AsyncAnthropic:
    # Reads ANTHROPIC_API_KEY from the environment. Overridden in tests.
    return anthropic.AsyncAnthropic()


def client_ip(request: Request) -> str:
    # Behind Cloudflare the real visitor IP is in this header.
    return request.headers.get("cf-connecting-ip") or (
        request.client.host if request.client else "unknown"
    )


@app.post("/api/chat", response_model=ChatResponse)
async def chat(
    body: ChatRequest,
    request: Request,
    client: anthropic.AsyncAnthropic = Depends(get_client),
) -> ChatResponse:
    if not limiter.allow(client_ip(request)):
        raise HTTPException(429, "Too many messages. Try again in a minute.")
    if body.messages[-1].role != "user":
        raise HTTPException(422, "The last message must be from the guest.")

    try:
        response = await client.messages.create(
            model=MODEL,
            max_tokens=1024,  # short chat replies; also a cost cap per request
            system=SYSTEM_PROMPT,
            output_config={"effort": "low"},  # simple chat doesn't need deep thinking
            messages=[m.model_dump() for m in body.messages],
        )
    except anthropic.RateLimitError:
        raise HTTPException(503, "The assistant is busy. Try again shortly.")
    except (anthropic.APIStatusError, anthropic.APIConnectionError):
        # Don't leak upstream error details (or anything about the key) to the browser.
        raise HTTPException(502, "The assistant is unavailable right now.")

    if response.stop_reason == "refusal":
        return ChatResponse(reply="Sorry, I can't help with that one. The host will get back to you.")

    reply = "".join(b.text for b in response.content if b.type == "text").strip()
    return ChatResponse(reply=reply or "Sorry, I didn't get that. Could you rephrase?")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
