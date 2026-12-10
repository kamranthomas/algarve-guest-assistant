# Deploying to the Raspberry Pi (demo-guest-assistant.kamranthomas.com)

The Pi already runs kamranthomas.com in Docker Compose behind a Cloudflare tunnel. This app runs
as one more container on the same Docker network, with no ports open on the Pi.

Naming: one subdomain per demo, `demo-<project>.kamranthomas.com`. A hyphen, not a dot:
`x.demo.kamranthomas.com` is two levels deep and Cloudflare's free certificate only covers one
(browsers show ERR_SSL_VERSION_OR_CIPHER_MISMATCH).

Why a subdomain and not kamranthomas.com/demo: a separate origin keeps the demo's JavaScript away
from the site's admin session, the app needs no URL-prefix changes, and the two deploy independently.

## Steps
1. On the Pi, clone the repo next to the portfolio site and create `.env`
   (`OPENROUTER_API_KEY`, `MODEL`, `BOOKING_API_URL`). Never commit it.
2. Find the portfolio's network name and start the container:
   ```bash
   docker network ls                       # e.g. django-portfolio-website_default
   PORTFOLIO_NETWORK=<that name> docker compose up -d --build
   ```
3. In Cloudflare Zero Trust → Networks → Tunnels → the portfolio tunnel → Public hostnames, add:
   `demo-guest-assistant.kamranthomas.com` → `http://guest-assistant:8000`.
4. Check `https://demo-guest-assistant.kamranthomas.com/healthz` returns `{"ok": true}`.

## Before it's public
- Put a credit limit on the OpenRouter key (e.g. $2).
- The app rate-limits each visitor (10 a minute, using Cloudflare's `cf-connecting-ip`).
  A Cloudflare rate-limiting rule on `/api/chat` is a sensible second layer.

## Updating
Same rule as the site: change things in git, push, then on the Pi `git pull` and
`docker compose up -d --build`. Never edit files on the Pi.
