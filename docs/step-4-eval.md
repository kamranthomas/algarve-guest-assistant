# Step 4: ten questions that tell me if a change helped

## The problem
Every change to a chatbot (a prompt tweak, a new model, better search) fixes something you can see
and may quietly break something you can't. Trying a couple of questions by hand isn't a test.
You need the same questions, checked the same way, before and after.

## The eval
- **Ten questions** ([`evals/cases.json`](../evals/cases.json)), written the way guests actually type:
  "What's the wifi?", "How do I turn on the aircon?", "Is there a gym?" (not in the guide), and the
  door-code question with the booking system working and down.
- **Plain checks, no AI judge.** Each question lists what a good answer must contain ("amendoeira2026",
  "16:00"), what it must not contain (the code, when the booking system is down), which page it must
  cite, and whether it must use the booking tool. Every check is a string or set comparison, so it's
  free, fast and gives the same verdict every time.
- **The whole app is tested**: each question goes through the real `/api/chat` endpoint and the real
  model, so search, prompt, citation check, tool loop and guard are all in play. Only the booking
  system is faked, so results don't depend on n8n being up.
- **Three runs per question**, because models aren't fully deterministic. "3/3" means always right.
- A free extra number: did search put the right page in the top 3? No model needed.

```bash
uv run python evals/run.py before        # 10 questions x 3 runs, a fraction of a cent
uv run python evals/compare.py before after
```

## What happened

| Question | before | + synonyms | + hyphen fix |
|---|---|---|---|
| What's the wifi? | 0/3 | 0/3 | 3/3 |
| Is there internet at the house? | 0/3 | 0/3 | 3/3 |
| How do I turn on the aircon? | 0/3 | 3/3 | 3/3 |
| What time is check-in? | 3/3 | 3/3 | 3/3 |
| Can we bring our dog? | 3/3 | 3/3 | 3/3 |
| When is the pool cleaned? | 3/3 | 3/3 | 3/3 |
| What's the closest beach? | 3/3 | 3/3 | 3/3 |
| Is there a gym? | 3/3 | 3/3 | 3/3 |
| Door code, booking system up | 3/3 | 3/3 | 3/3 |
| Door code, booking system down | 3/3 | 3/3 | 3/3 |
| **Total** | **21/30** | **24/30** | **30/30** |
| Search found the right page | 4/7 | 7/7 | 7/7 |

Model: `openai/gpt-oss-20b`. Raw results: [`evals/results/`](../evals/results/).

**Before (21/30).** Three questions failed, all the same way: search found no page because guests
say "wifi", "internet" and "aircon" while the guide says "Wi-Fi" and "air conditioning". The bot
answered "The guide doesn't cover that". That was honest, but useless to a guest.

**Change 1: synonyms (24/30).** A small map from guest words to guide words, applied before searching
([`app/guide.py`](../app/guide.py)). Search now finds the right page 7/7. Aircon went to 3/3. Wi-Fi and
internet now gave the *right answer* but still failed the "cites page" check. That was the surprise.

**Change 2: the bug the eval found (30/30).** The model was quoting page 3 correctly, but writing
"Wi‑Fi" with a non-breaking hyphen (U+2011) instead of "-". My citation check
([`app/citations.py`](../app/citations.py)) compared the text exactly, decided the quote wasn't on the
page and dropped a correct citation. That bug had been live since step 2. No test caught it, because
I wrote the tests with normal hyphens. Typographic hyphens, quotes and spaces are now normalised,
with a test for it.

**What broke: nothing.** That's the point of running all ten every time: you find out.

## What I'd be careful about
- 30/30 on ten questions means these ten pass, not that the bot is perfect. The next additions would
  be follow-up questions, Portuguese, and questions that need two pages.
- Checks that look for words can be fooled ("there's no gym" vs "the gym is"). For ten
  questions I prefer checks I can read over an AI judge I'd also have to evaluate.
- An eval is only as good as its questions. Mine came from the three gaps I already knew about, which
  is useful but biased. Real guest messages would be better.

## What's next
Deploy it, pick a slow request and find out where the time goes. That's step 5.
