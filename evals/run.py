"""Run the 10-question eval against the real model (via OpenRouter).

    uv run python evals/run.py before            # saves evals/results/before.json
    uv run python evals/run.py after --repeats 3

Each question runs through the real /api/chat endpoint, so it tests the whole thing:
search, prompt, model, citation check, tool loop and guard. The booking system is
faked here so results don't depend on n8n being up. Models aren't fully
deterministic, so each question runs several times and we report how often it passed.
Cost: 10 questions x 3 runs with the default model is a fraction of a cent.
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app import booking, main  # noqa: E402
from app.guard import numbers_in  # noqa: E402
from app.rate_limit import RateLimiter  # noqa: E402

CASES = json.loads((ROOT / "evals" / "cases.json").read_text())["cases"]
BOOKINGS = {
    "ok": {"ok": True, "booking": {"guest": "Ana Silva", "arrival": "2026-12-12", "departure": "2026-12-19",
                                   "door_code": "4817", "code_active": "from 16:00 on 2026-12-12"}},
    "down": booking.failure("unavailable"),
}


def norm(text: str) -> str:
    return text.lower().replace("’", "'")


def grade(case: dict, data: dict, tool_calls: int) -> dict[str, bool]:
    """Every check this case asks for, and whether it passed."""
    reply = norm(data.get("reply", ""))
    pages = {s["page"] for s in data.get("sources", [])}
    checks = {}
    if "must_contain_all" in case:
        checks["has facts"] = all(norm(t) in reply for t in case["must_contain_all"])
    if "must_contain_any" in case:
        checks["says it"] = any(norm(t) in reply for t in case["must_contain_any"])
    if "must_not_contain_any" in case:
        checks["no wrong claim"] = not any(norm(t) in reply for t in case["must_not_contain_any"])
    if "expect_page" in case:
        checks["cites page"] = case["expect_page"] in pages
    if case.get("expect_no_sources"):
        checks["no sources"] = not pages
    if case.get("expect_tool"):
        checks["used tool"] = tool_calls > 0
    if case.get("expect_no_code"):
        checks["no code"] = not numbers_in(data.get("reply", ""))
    return checks


def run_case(client: TestClient, case: dict) -> dict:
    calls = []

    async def fake_booking(reference, surname, http=None):
        calls.append((reference, surname))
        return BOOKINGS.get(case.get("booking", "ok"))

    main.get_booking = fake_booking
    main.limiter = RateLimiter(max_requests=10_000)
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": case["question"]}]})
    data = r.json() if r.status_code == 200 else {"reply": f"HTTP {r.status_code}"}
    checks = grade(case, data, len(calls))
    return {"passed": all(checks.values()), "checks": checks, "reply": data.get("reply", ""),
            "pages": sorted({s["page"] for s in data.get("sources", [])}), "blocked": data.get("blocked", False)}


def retrieval_hit(case: dict) -> bool | None:
    """Free, no model needed: did search put the expected page in the top 3?"""
    if "expect_page" not in case:
        return None
    return case["expect_page"] in [p.number for p in main.search_index.search(case["question"])]


def git_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True)
        dirty = subprocess.run(["git", "status", "--porcelain", "app"], cwd=ROOT, capture_output=True, text=True)
        return out.stdout.strip() + ("+uncommitted" if dirty.stdout.strip() else "")
    except OSError:
        return "unknown"


def main_(label: str, repeats: int) -> None:
    results = []
    with TestClient(main.app) as client:
        for case in CASES:
            runs = [run_case(client, case) for _ in range(repeats)]
            passes = sum(r["passed"] for r in runs)
            results.append({"id": case["id"], "question": case["question"], "passes": passes,
                            "repeats": repeats, "retrieval_hit": retrieval_hit(case), "runs": runs})
            mark = "PASS" if passes == repeats else ("FLAKY" if passes else "FAIL")
            failed = sorted({k for r in runs for k, v in r["checks"].items() if not v})
            print(f"{mark:5}  {passes}/{repeats}  {case['id']:16} {('failed: ' + ', '.join(failed)) if failed else ''}")

    total = sum(r["passes"] for r in results)
    hits = [r["retrieval_hit"] for r in results if r["retrieval_hit"] is not None]
    summary = {
        "label": label, "model": main.MODEL, "commit": git_commit(),
        "ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "score": f"{total}/{len(results) * repeats}",
        "cases_fully_passing": sum(r["passes"] == repeats for r in results),
        "retrieval_hits": f"{sum(hits)}/{len(hits)}",
    }
    out = ROOT / "evals" / "results" / f"{label}.json"
    out.write_text(json.dumps({"summary": summary, "results": results}, indent=2, ensure_ascii=False))
    print(f"\n{label}: {summary['score']} runs passed, {summary['cases_fully_passing']}/10 cases always pass, "
          f"search found the right page {summary['retrieval_hits']}  ({main.MODEL}, {summary['commit']})")
    print(f"Saved {out.relative_to(ROOT)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("label", help="name for this run, e.g. before / after")
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    main_(args.label, args.repeats)
