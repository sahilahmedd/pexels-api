# pexels-unofficial

[![Python](https://img.shields.io/badge/python-3.8%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Dependencies](https://img.shields.io/badge/deps-stdlib%20only-brightgreen.svg)](#whats-inside)
[![Status](https://img.shields.io/badge/status-working-success.svg)](#)

A tiny, dependency-free Python client for Pexels' internal web API — the same
`/api/v3/` endpoints that power the search and infinite-scroll on
[pexels.com](https://www.pexels.com). It comes with a clean library, a CLI, a
local **web UI** to click around in, and a small **JSON API** you can drop into
other apps.

> Unofficial side project, not affiliated with Pexels. For anything serious,
> use the excellent [official Pexels API](https://www.pexels.com/api/) — it's
> free, documented and supported. This one just pokes at the site's own
> frontend endpoints for fun.

---

## Features

- 🔎 **Search photos & videos** with pagination, plus suggestions, trending and geo.
- 🧱 **Typed models** — `Photo` / `Video` / `VideoFile` / `User` with handy helpers
  (`best_file()`, `file_at_most(1080)`, `page_url`, average colour, …).
- 🖥️ **Web UI** — a local page to search and preview results while you tinker.
- 🔌 **JSON API** — a versioned HTTP server to integrate into your own apps.
- 🔑 **One-click credentials** — a helper grabs what the API needs from a real
  browser session; the API server can even refresh them automatically.
- 🪶 **No dependencies** — pure standard library. (Playwright is optional, only
  for capturing credentials.)

## What's inside

```
pexels_unofficial/
  client.py        # PexelsUnofficial + SearchResult + errors
  models.py        # Photo, Video, VideoFile, User
  cli.py           # python -m pexels_unofficial ...
  fetch_secret.py  # capture credentials from a real browser session
  webui.py         # local web UI (python -m pexels_unofficial.webui)
  api.py           # local JSON API (python -m pexels_unofficial.api)
  static/          # the web UI page
tests/
  test_parsing.py  # model parsing checks against captured responses
```

## Quick start

```bash
git clone https://github.com/sahilahmedd/pexels-api.git
cd pexels-api

# optional, only for automatic credential capture:
pip install playwright && python -m playwright install chromium
```

Grab a credential once (opens a browser, reads the site's own request headers):

```bash
python -m pexels_unofficial.fetch_secret --export
# ->  export PEXELS_CLIENT_ID="..."
#     export PEXELS_CLIENT_TYPE="react"
```

You'll also want a Cloudflare `cf_clearance` cookie + matching User-Agent (every
`/api/v3/` path is behind Cloudflare). The easiest path is to just use the web
UI or API server below, which capture everything for you.

## Usage

### Library

```python
from pexels_unofficial import PexelsUnofficial

px = PexelsUnofficial(
    client_id="<pexels-client-id>",
    cookie="cf_clearance=...",
    user_agent="<matching UA>",
    min_interval=0.5,              # be gentle
)

for photo in px.iter_photos("autumn forest", max_items=60):
    print(photo.id, photo.title, f"{photo.width}x{photo.height}", photo.download_link)

for v in px.iter_videos("ocean", max_items=20):
    f = v.file_at_most(1080)       # largest rendition <= 1080p
    print(v.title, v.duration, f"{f.width}x{f.height}", f.link)

px.search_suggestions("nature")
px.trending()
px.ip_country()                    # -> "US"
```

### CLI

```bash
python -m pexels_unofficial photos "mountains" --max 20
python -m pexels_unofficial videos "ocean" --max 15 --min-height 1080
python -m pexels_unofficial photos "sunset" --json > sunset.json
python -m pexels_unofficial suggest "nature"
```

Credentials come from `--client-id` / `--cookie` / `--user-agent` or the
matching `PEXELS_*` env vars.

### Web UI

A local page to search and preview results — great for a quick sanity check.

```bash
python -m pexels_unofficial.webui --port 8799
# open http://127.0.0.1:8799  ->  "Capture credentials"  ->  search
```

### JSON API

A small HTTP API to call from your own apps.

```bash
python -m pexels_unofficial.api --port 8800 --cors "*"
```

```bash
curl "http://127.0.0.1:8800/v1/photos?query=ocean&per_page=12"
```

| Method | Endpoint |
|---|---|
| `GET`  | `/v1/health` |
| `GET`  | `/v1/photos?query=&page=&per_page=[&raw=1]` |
| `GET`  | `/v1/videos?query=&page=&per_page=&min_height=[&raw=1]` |
| `GET`  | `/v1/suggest?query=` |
| `GET`  | `/v1/trending` · `/v1/ip-country` |
| `GET`  | `/v1/credentials` · `POST /v1/credentials/capture` |

Responses use a simple envelope: `{"ok": true, ...}` on success, or
`{"ok": false, "code", "error"}` with a matching HTTP status on failure.
Optional `--api-key` (sent as `X-API-Key` or `Authorization: Bearer`) and
`--cors` make it safe to call from a browser app.

## About credentials

The frontend identifies itself with a **`pexels-client-id`** header (older
builds used a `Secret-Key`), and every path sits behind Cloudflare, so you also
need a **`cf_clearance`** cookie and the **User-Agent** that earned it.

- `pexels-client-id` is shared across all visitors and only changes when Pexels
  ships a new build — capture it once and reuse it.
- `cf_clearance` is short-lived and tied to your IP + User-Agent, so it needs an
  occasional refresh.

The **API server** handles this for you: it persists captured credentials to
`~/.pexels_unofficial.json` (reused across restarts) and transparently
re-captures when the cookie expires. Nothing is ever hardcoded or scraped from
the bundle — the capture step only observes the site's own traffic.

## Tests

```bash
python tests/test_parsing.py
```

## Notes

- Not affiliated with or endorsed by Pexels. The internal endpoints are
  undocumented and can change at any time — the official API is the stable,
  supported option.
- Please respect the [Pexels License](https://www.pexels.com/license/) and
  credit photographers (`photo.photographer`, `photo.photographer.profile_url`).
- Keep the built-in `min_interval` throttle on; don't hammer the endpoints.

## License

[MIT](LICENSE) © Sahil Ahmed
