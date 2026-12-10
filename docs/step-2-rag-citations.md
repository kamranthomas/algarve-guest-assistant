# Step 2: answers from the guest guide, with the exact page

## The problem
A chatbot that says "check-in is from 3pm" sounds just as sure when it's wrong. A guest can't
tell the difference, and neither can the host reading the logs. If the answer comes from a
document, it should say where, so anyone can check it.

But asking the model "which page did you use?" isn't enough either. A model can make up a
citation as easily as it makes up an answer. So the page number has to be checked.

## How it works
1. **The document**: a 12-page guest guide PDF ([`data/guest-guide.pdf`](../data/guest-guide.pdf),
   built from [`scripts/guide_content.py`](../scripts/guide_content.py)). It's made up. Each page
   covers one topic, so a page is the natural chunk.
2. **Retrieval** ([`app/guide.py`](../app/guide.py)): BM25 keyword search over the pages, about
   40 lines of Python. It searches with the guest's last two messages, so a follow-up like
   "and how do I turn it on?" still finds the page. Top 3 pages with any match go forward.
3. **Answer plus quotes** ([`app/main.py`](../app/main.py)): the pages are sent to the model, each
   wrapped in `<page number="6" title="Pool and garden">`. The model has to reply in JSON: the
   answer, and for each page it used, the page number and the exact sentence it relied on.
4. **Check every citation** ([`app/citations.py`](../app/citations.py)): a citation is shown only if
   - the page was one we actually sent, and
   - the quote really appears on that page (ignoring case, curly quotes and PDF line breaks).

   Anything else is dropped and counted (`dropped_citations` in the response, and in the log).
   A made-up page or a paraphrase dressed up as a quote never reaches the guest.
5. **In the chat**: the answer gets `p. 6` links that open the PDF on that page, and "Sources" shows
   the verified quotes.

## Why this works with any model
The app runs through OpenRouter, using the cheapest model that supports JSON output and tools. Some
providers have a built-in citations feature, but checking the quote ourselves works with every model.
It also gives us a number to track: how often the model cites something that isn't there. A cheap
model will get that wrong more often, and that's fine, because the check catches it.

## Why no embeddings or vector database?
For one 12-page document, keyword search finds the right page for almost every question
(see the tests). It's simpler, free and easy to explain. Its weakness is that it matches
words, not meaning: "internet" doesn't find "Wi-Fi", and "wifi" doesn't match "Wi-Fi" unless the
question also says "password". That's a deliberate gap to measure in step 4.

## When the guide doesn't know
If no page matches ("Is there a gym?"), the model is told no pages matched, and the system prompt
tells it to say the guide doesn't cover it and the host will reply. No guessing.

## Proof
[`tests/test_step2.py`](../tests/test_step2.py) and [`tests/test_citations.py`](../tests/test_citations.py) check that:
- the right page comes first for 11 typical guest questions, and an unrelated question retrieves nothing
- a correct quote becomes a page link
- a wrong quote, or a quote "from" a page that wasn't sent, is dropped
- a reply that isn't valid JSON is still shown, just without sources

## What it doesn't do yet
It can't look up a booking, so it can't give a door code. That's step 3.
