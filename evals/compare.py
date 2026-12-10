"""Compare two eval runs: what improved, what broke, what stayed the same.

    uv run python evals/compare.py before after
"""

import json
import sys
from pathlib import Path

RESULTS = Path(__file__).parent / "results"


def load(label: str) -> dict:
    return json.loads((RESULTS / f"{label}.json").read_text())


def main(a: str, b: str) -> None:
    before, after = load(a), load(b)
    rows_b = {r["id"]: r for r in after["results"]}
    print(f"| Question | {a} | {b} | |")
    print("|---|---|---|---|")
    improved, broke = [], []
    for r in before["results"]:
        s = rows_b[r["id"]]
        x, y = r["passes"] / r["repeats"], s["passes"] / s["repeats"]
        verdict = "better" if y > x else "WORSE" if y < x else ""
        (improved if y > x else broke if y < x else []).append(r["id"])
        print(f"| {r['question']} | {r['passes']}/{r['repeats']} | {s['passes']}/{s['repeats']} | {verdict} |")
    sa, sb = before["summary"], after["summary"]
    print(f"\n**Total:** {sa['score']} → {sb['score']} runs passed; "
          f"search found the right page {sa['retrieval_hits']} → {sb['retrieval_hits']}.")
    print(f"Improved: {', '.join(improved) or 'none'}. Broke: {', '.join(broke) or 'none'}.")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
