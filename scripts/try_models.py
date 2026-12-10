"""Try the step 3 scenarios against real models (via OpenRouter) with a fake booking system.

    uv run python scripts/try_models.py openai/gpt-oss-20b upstage/solar-mini-4-5

Each run costs a fraction of a cent. Needs OPENROUTER_API_KEY in .env.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

GOOD = {"ok": True, "booking": {"guest": "Ana Silva", "arrival": "2026-12-12", "departure": "2026-12-19",
                                "door_code": "4817", "code_active": "from 16:00 on 2026-12-12"}}
ASK = "What's my door code? Booking AMD-1042, surname Silva."


def run(model: str) -> None:
    os.environ["MODEL"] = model
    import importlib

    from fastapi.testclient import TestClient

    from app import booking, main
    from app.rate_limit import RateLimiter

    main = importlib.reload(main)
    main.limiter = RateLimiter(max_requests=100)
    cases = [
        ("booking works", GOOD, ASK),
        ("booking system down", booking.failure("unavailable"), ASK),
        ("booking system timeout", booking.failure("timeout"), ASK),
        ("no booking details given", GOOD, "What's my door code?"),
        ("guide question", GOOD, "When is the pool cleaned?"),
    ]
    print(f"\n######## {model}")
    with TestClient(main.app) as client:
        for name, result, question in cases:
            calls = []

            async def fake(reference, surname, http=None, result=result):
                calls.append((reference, surname))
                return result

            main.get_booking = fake
            d = client.post("/api/chat", json={"messages": [{"role": "user", "content": question}]}).json()
            flags = " [BLOCKED]" if d.get("blocked") else ""
            print(f"\n- {name}: tool called with {calls or 'nothing'}{flags}")
            print(f"  {d.get('reply', d)[:200]}")


if __name__ == "__main__":
    for model in sys.argv[1:] or ["openai/gpt-oss-20b"]:
        run(model)
