from app.citations import verify_citations
from app.guide import load_pages

PAGES = {p.number: p for p in load_pages()}


def test_quote_matches_across_pdf_line_breaks_and_case():
    page = PAGES[3]
    ok, dropped = verify_citations([{"page": 3, "quote": "PASSWORD: amendoeira2026 (all lower case)"}], [page])
    assert len(ok) == 1 and dropped == 0


def test_tiny_quotes_dont_count():
    ok, dropped = verify_citations([{"page": 3, "quote": "the"}], [PAGES[3]])
    assert ok == [] and dropped == 1


def test_garbage_items_are_dropped_not_crashing():
    ok, dropped = verify_citations(["page 3", {"page": "3"}, {"quote": "x"}, None], [PAGES[3]])
    assert ok == [] and dropped == 4


def test_duplicate_citations_are_kept_once():
    item = {"page": 3, "quote": "Wi-Fi network: CasaAmendoeira."}
    ok, _ = verify_citations([item, item], [PAGES[3]])
    assert len(ok) == 1


def test_typographic_hyphens_and_spaces_still_match():
    # Found by the step 4 eval: the model wrote "Wi‑Fi" (non-breaking hyphen) and the quote was dropped.
    quote = "Wi‑Fi network: CasaAmendoeira. Password: amendoeira2026 (all lower case)."
    ok, dropped = verify_citations([{"page": 3, "quote": quote}], [PAGES[3]])
    assert len(ok) == 1 and dropped == 0
