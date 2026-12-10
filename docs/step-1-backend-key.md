# Step 1: the API key stays on the server

## The mistake
The quickest way to add a chatbot to a page is to call the model straight from the browser:

```js
// DON'T: anyone can open dev tools and copy this key
fetch("https://api.anthropic.com/v1/messages", {
  headers: { "x-api-key": "sk-ant-...", ... },
  ...
});
```

Anything the browser downloads, the visitor can read. The key shows up in the page source and
in the Network tab of dev tools. Whoever copies it can run up your bill.

## The fix
- The browser only calls our own endpoint, `POST /api/chat` ([`static/chat.js`](../static/chat.js)).
- The server holds the key in `.env` (gitignored) and calls Claude ([`app/main.py`](../app/main.py)).
- Putting a backend in front isn't enough on its own, because anyone can now call *your* endpoint for free. So:
  - a rate limit per visitor IP (10 a minute by default, [`app/rate_limit.py`](../app/rate_limit.py))
  - caps on message length (2,000 characters), history length (20 messages) and reply length (`max_tokens=1024`)
  - upstream errors are turned into plain messages, so nothing about the key or the provider leaks back
- Set a monthly spend limit in the Anthropic Console too. It's the last line of defence.

## Proof
[`tests/test_step1.py`](../tests/test_step1.py) checks that:
- nothing the browser downloads contains the key, `sk-ant` or the Anthropic API URL
- the 11th request in a minute gets a `429`
- oversized messages are rejected, and errors don't leak details

## What it doesn't do yet
It doesn't know anything about the house, and it's told not to guess. That's step 2.
