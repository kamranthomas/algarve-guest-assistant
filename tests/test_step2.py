"""Step 2 tests: retrieval finds the right page, and only verified citations reach the guest."""

import os
import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("OPENROUTER_API_KEY", "sk-or-v1-test-not-a-real-key-123")

from app import main  # noqa: E402
from app.citations import normalize  # noqa: E402
from app.guide import BM25, load_pages  # noqa: E402
from app.rate_limit import RateLimiter  # noqa: E402
from tests.fakes import FakeClient, reply  # noqa: E402

PAGES = load_pages()


def test_guide_has_twelve_pages_without_footer():
    assert len(PAGES) == 12
    assert PAGES[2].title == "Wi-Fi, TV and work"
    assert all("fictional, for a demo" not in p.text for p in PAGES)


@pytest.mark.parametrize(
    "question, page",
    [
        ("What time is check-in?", 2),
        ("What's the wifi password?", 3),
        ("How do I use the induction hob?", 4),
        ("How do I turn on the air conditioning?", 5),
        ("When is the pool cleaned?", 6),
        ("Where do glass bottles go?", 7),
        ("Can we bring our dog?", 8),
        ("How far is Faro airport?", 9),
        ("Which beach is closest?", 10),
        ("Where is the nearest hospital?", 11),
        ("Can we have a late check-out?", 12),
    ],
)
def test_search_puts_the_right_page_first(question, page):
    assert BM25(PAGES).search(question)[0].number == page


def test_search_returns_nothing_for_unrelated_question():
    assert BM25(PAGES).search("Is there a gym?") == []


@pytest.fixture
def run_chat():
    main.limiter = RateLimiter(max_requests=100)

    def _run(question, response):
        fake = FakeClient(response)
        main.app.dependency_overrides[main.get_client] = lambda: fake
        try:
            r = TestClient(main.app).post(
                "/api/chat", json={"messages": [{"role": "user", "content": question}]}
            )
        finally:
            main.app.dependency_overrides.clear()
        return r, fake.completions.calls

    return _run


def test_retrieved_pages_are_sent_with_page_numbers(run_chat):
    r, calls = run_chat("What time is check-in?", reply("From 16:00."))
    assert r.status_code == 200
    prompt = calls[0]["messages"][-1]["content"]
    assert '<page number="2" title="Arrival and check-in">' in prompt
    assert prompt.endswith("Guest question: What time is check-in?")


def test_verified_citations_become_page_links(run_chat):
    r, _ = run_chat(
        "What time is check-in?",
        reply("Check-in is from 16:00.", [{"page": 2, "quote": "Check-in is from 16:00."}]),
    )
    data = r.json()
    assert data["parts"][0]["pages"] == [2]
    assert [(s["page"], s["quote"]) for s in data["sources"]] == [(2, "Check-in is from 16:00.")]
    assert data["dropped_citations"] == 0


def test_made_up_citations_are_dropped(run_chat):
    r, _ = run_chat(
        "What time is check-in?",
        reply(
            "Check-in is from 15:00.",
            [
                {"page": 2, "quote": "Check-in is from 15:00."},  # not what the page says
                {"page": 5, "quote": "Check-in is from 16:00."},  # page 5 wasn't sent
            ],
        ),
    )
    data = r.json()
    assert data["sources"] == []
    assert data["parts"][0]["pages"] == []
    assert data["dropped_citations"] == 2


def test_reply_that_isnt_json_is_shown_without_sources(run_chat):
    r, _ = run_chat("What time is check-in?", reply("", raw="Check-in is from 16:00."))
    data = r.json()
    assert data["reply"] == "Check-in is from 16:00."
    assert data["sources"] == []


def test_json_wrapped_in_text_still_parses(run_chat):
    raw = 'Sure! {"answer": "From 16:00.", "citations": [{"page": 2, "quote": "Check-in is from 16:00"}]}'
    r, _ = run_chat("What time is check-in?", reply("", raw=raw))
    assert r.json()["sources"][0]["page"] == 2


def test_no_matching_pages_says_so(run_chat):
    r, calls = run_chat("Is there a gym?", reply("The guide doesn't cover that."))
    assert calls[0]["messages"][-1]["content"].startswith("No guide pages matched")
    assert r.json()["sources"] == []


def test_guide_pdf_is_served():
    r = TestClient(main.app).get("/guide.pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")


def test_guide_text_matches_the_pages_the_assistant_reads():
    pages = TestClient(main.app).get("/api/guide").json()
    assert [p["number"] for p in pages] == list(range(1, 13))
    for sent, page in zip(pages, main.search_index.pages):
        assert normalize(" ".join([sent["title"], *sent["paragraphs"]])) == normalize(page.text)
    # a sentence the PDF wraps over two lines comes back whole
    assert any("wait 30 seconds and switch it on again" in p for p in pages[2]["paragraphs"])
