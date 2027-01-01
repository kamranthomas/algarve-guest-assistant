"""Step 2: find the guide pages that answer a question.

The guide is 12 short pages, so each page is one chunk. Pages are ranked with
BM25, the classic keyword-search formula: a page scores higher when it contains
the question's words, especially rare ones, and long pages don't win just for
being long. No embeddings, no vector database: for one small document that's enough.
The known weakness: it only matches words, not meaning ("internet" won't find "Wi-Fi").
Step 4 measured that with the eval and fixed it with a small synonym map (below):
guests' words are translated into the guide's words before searching.
"""

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

GUIDE_PDF = Path(__file__).parent.parent / "data" / "guest-guide.pdf"
FOOTER = re.compile(r"^Casa Amendoeira guest guide \(fictional, for a demo\) Page \d+\s*$", re.M)

STOPWORDS = set(
    """a an and are as at be but by can do does for from has have how i if in is it its
    me my of on or our so that the their there this to was we what when where which who
    why will with you your yours please there any some get""".split()
)


# Guest word -> the words the guide uses. Added because of the step 4 eval: these
# questions found no page at all before. Keep it small and driven by real misses.
SYNONYMS = {
    "wifi": "wi-fi network password",
    "internet": "wi-fi network password",
    "wlan": "wi-fi network password",
    "aircon": "air conditioning",
    "ac": "air conditioning",
    "trash": "rubbish bin",
    "garbage": "rubbish bin",
    "checkout": "check-out",
    "checkin": "check-in",
}


def expand_query(query: str) -> str:
    extra = [SYNONYMS[t] for t in re.findall(r"[a-z0-9]+", query.lower()) if t in SYNONYMS]
    return " ".join([query, *extra])


@dataclass(frozen=True)
class Page:
    number: int  # 1-based, as printed on the page
    title: str
    text: str


def tokenize(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))  # águas -> aguas
    words = re.findall(r"[a-z0-9]+", text)
    return [w.removesuffix("s") if len(w) > 3 else w for w in words if w not in STOPWORDS]


def load_pages(pdf_path: Path = GUIDE_PDF) -> list[Page]:
    pages = []
    for number, pdf_page in enumerate(PdfReader(pdf_path).pages, start=1):
        text = FOOTER.sub("", pdf_page.extract_text()).strip()
        title = text.splitlines()[0] if text else f"Page {number}"
        pages.append(Page(number=number, title=title, text=text))
    return pages


def paragraphs(page: Page) -> list[str]:
    """The page's text without its title, with the PDF's wrapped lines joined back together."""
    result: list[str] = []
    for line in page.text.splitlines()[1:]:
        if result and not result[-1].endswith((".", "!", "?", ":", ")")):
            result[-1] += f" {line}"
        else:
            result.append(line)
    return result


class BM25:
    def __init__(self, pages: list[Page], k1: float = 1.5, b: float = 0.75):
        self.pages = pages
        self.k1, self.b = k1, b
        self.docs = [Counter(tokenize(p.text)) for p in pages]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.avg_len = sum(self.lengths) / len(self.lengths)
        n = len(pages)
        df = Counter(term for d in self.docs for term in d)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def score(self, query: str) -> list[tuple[Page, float]]:
        terms = tokenize(expand_query(query))
        results = []
        for page, doc, length in zip(self.pages, self.docs, self.lengths):
            s = 0.0
            for t in terms:
                tf = doc.get(t, 0)
                if tf:
                    s += self.idf[t] * tf * (self.k1 + 1) / (
                        tf + self.k1 * (1 - self.b + self.b * length / self.avg_len)
                    )
            results.append((page, s))
        return sorted(results, key=lambda r: r[1], reverse=True)

    def search(self, query: str, k: int = 3) -> list[Page]:
        return [page for page, s in self.score(query)[:k] if s > 0]
