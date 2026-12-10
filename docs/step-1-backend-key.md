# Step 1: the API key stays on the server

## The mistake
The quickest way to add a chatbot to a page is to call the model straight from the browser:

```js
// DON'T: anyone can open dev tools and copy this key
fetch("https://openrouter.ai/api/v1/chat/completions", {
  headers: { "Authorization": "Bearer sk-or-...", ... },
  ...
});
```

Anything the browser downloads, the visitor can read. The key shows up in the page source and
in the Network tab of dev tools. Whoever copies it can run up your bill.

## The fix
- The browser only calls our own endpoint, `POST /api/chat` ([`static/chat.js`](../static/chat.js)).
- The server holds the key in `.env` (gitignored) and calls the model through OpenRouter ([`app/main.py`](../app/main.py)).
- Putting a backend in front isn't enough on its own, because anyone can now call *your* endpoint for free. So:
  - a rate limit per visitor IP (10 a minute by default, [`app/rate_limit.py`](../app/rate_limit.py))
  - caps on message length (2,000 characters), history length (20 messages) and reply length (`max_tokens=1024`)
  - upstream errors are turned into plain messages, so nothing about the key or the provider leaks back
- Set a credit limit on the OpenRouter key too. It's the last line of defence.
- A missing or rejected key gives the visitor a plain "not set up yet" message and the server log says what to fix.

## Proof
[`tests/test_step1.py`](../tests/test_step1.py) checks that:
- nothing the browser downloads contains the key, `sk-or` or the OpenRouter URL
- the 11th request in a minute gets a `429`
- oversized messages are rejected, errors don't leak details, and a missing key doesn't crash the server

## What it doesn't do yet
It doesn't know anything about the house, and it's told not to guess. That's step 2.
