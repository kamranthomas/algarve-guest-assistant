"""Step 2: don't trust the model's citations, check them.

The model says "page 3: 'Password: amendoeira2026'". We only show that to the guest
if page 3 was one of the pages we sent AND that quote really appears on page 3.
Anything else (a made-up page, a paraphrase dressed up as a quote) is dropped and counted.
"""

import re
from dataclasses import dataclass

from app.guide import Page

MIN_QUOTE_CHARS = 8  # "the" appears on every page; a real citation needs more than that


@dataclass(frozen=True)
class Citation:
    page: Page
    quote: str


# Models often write typographic punctuation: "Wi‑Fi" with a non-breaking hyphen (U+2011),
# curly quotes, non-breaking spaces. The step 4 eval caught correct quotes being rejected for this.
PUNCTUATION = str.maketrans({
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u00a0": " ", "\u202f": " ",
})


def normalize(text: str) -> str:
    """Lower case, plain punctuation, single spaces: PDF text wraps lines and models tidy punctuation."""
    text = text.lower().translate(PUNCTUATION)
    text = re.sub(r"\s+", " ", text)
    return text.strip(" .\"'")


def verify_citations(claimed: list, pages: list[Page]) -> tuple[list[Citation], int]:
    by_number = {p.number: p for p in pages}
    verified: list[Citation] = []
    seen: set[tuple[int, str]] = set()
    dropped = 0
    for item in claimed:
        page = by_number.get(item.get("page")) if isinstance(item, dict) else None
        quote = item.get("quote") if isinstance(item, dict) else None
        if (
            page is None
            or not isinstance(quote, str)
            or len(normalize(quote)) < MIN_QUOTE_CHARS
            or normalize(quote) not in normalize(page.text)
        ):
            dropped += 1
            continue
        key = (page.number, normalize(quote))
        if key not in seen:
            seen.add(key)
            verified.append(Citation(page=page, quote=quote.strip()))
    verified.sort(key=lambda c: c.page.number)
    return verified, dropped
