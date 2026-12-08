# pexels-unofficial

An unofficial Python client for **Pexels' internal web API** — the private
`/api/v3/` endpoints that `pexels.com`'s own Next.js frontend calls — mapped by
reverse-engineering live network traffic on 2026-12-08.

> ⚠️ **Read this first.** Pexels publishes a **free, official, supported API**
> at <https://www.pexels.com/api/> that exposes the same photos, videos,
> curated feeds and collections — with a documented schema, a stable contract,
> and a simple API key. It is strictly easier and more reliable than this.
> This project targets the *internal* endpoints instead, which:
> - require a secret the site rotates on every deploy,
> - sit behind Cloudflare,
> - are undocumented and can change without notice,
> - and are **not** covered by Pexels' API terms.
>
> Use this only when you specifically need the internal endpoints. For anything
> normal, use the official API.

---

## 1. Reverse-engineering findings

### Architecture
- `pexels.com` is a **Next.js** app. Search landing pages are server-rendered
  (first ~24 results are in the HTML); **infinite scroll** then calls a JSON API.
- That JSON API lives under `https://www.pexels.com/{locale}/api/v3/`
  (observed locale segment: `en-us`). A few utility endpoints omit the locale.
- Static assets + JS bundles are served from `static.pexels.com`; media from
  `images.pexels.com` (photos/thumbnails) and `videos.pexels.com` (mp4 files).

### Endpoint map

| Method & path | Purpose | Key params |
|---|---|---|
| `GET /{locale}/api/v3/search/photos` | photo search (paginated) | `query`, `page`, `per_page`, `seo_tags=true` |
| `GET /{locale}/api/v3/search/videos` | video search (paginated) | `query`, `page`, `per_page`, `seo_tags=true` |
| `GET /{locale}/api/v3/search/suggestions/{query}` | autocomplete suggestions | — |
| `GET /{locale}/api/v3/search/trending` | trending searches | — |
| `GET /{locale}/api/v3/collections/suggestions/` | related collections | `terms[]=a&terms[]=b` |
| `GET /{locale}/api/v3/getty-media/photos/{query}` | sponsored Getty photos | `number`, `page` |
| `GET /{locale}/api/v3/getty-media/videos/{query}` | sponsored Getty videos | `number`, `page` |
| `GET /api/v3/ip-country` | geo of caller (no locale; returns a bare text code like `IN`, not JSON) | — |
| `GET /{locale}/api/v2/me` | current user (401 if logged out) | — |

Default page size used by the frontend: `per_page=24`.

### Auth model (the important part)
The scheme changed between deploys, so the client supports both:

- **Current deploy** (observed 2026-12-08): the frontend identifies itself with
  a **`pexels-client-id`** request header plus **`X-Client-Type: react`**. The
  older client-side `Secret-Key` header is **no longer sent** by the browser —
  requests go to a Next.js proxy path (`/{locale}/api/v3/…`) that injects any
  real backend secret server-side, out of the browser's reach.
- **Older deploys**: a per-deploy **`Secret-Key`** header baked into the JS
  bundle.

Either way it is **not a per-user credential** — every visitor shares the same
value for a given deploy. Without a valid one:

```json
HTTP 401  {"error_messages": ["Bad API credentials."]}
```

**Every** `/api/v3/` path also sits behind Cloudflare, which answers a plain
`urllib`/`requests` call with **HTTP 403** before it reaches the app. So from a
script you must also pass a **`cf_clearance`** cookie *and* the exact
**User-Agent** that obtained it (both tied to your IP).

**This library intentionally does not scrape, embed, or distribute any
credential.** You supply your own — capture it in ~15s with the bundled
`fetch_secret` tool (below), which keeps the value as *your* session's, robust
to rotation, not a hardcoded one.

### Response envelope

```jsonc
{
  "data": [
    { "id": "32162196", "type": "photo", "attributes": { /* ... */ },
      "meta": { "searchable": true, "policy": { /* ... */ } } }
  ],
  "meta": { /* pagination, when present */ }
}
```

**Photo `attributes`** (selected): `id, slug, title, description, width, height,
aspect_ratio, main_color [r,g,b], colors [hex…], alt, tags [{name, search_term}],
user {id, first_name, last_name, slug, username, location, avatar{small,medium}},
image {small, medium, large, download, download_link}`.

**Video `attributes`** (selected): `id, slug, title, description, width, height,
duration, fps, aspect_ratio, user{…}, tags[…], video {preview_src,
thumbnail{small,medium,large}, download, video_files[{file_type, width, height,
fps, link, download_link}]}`.

Image CDN resizing is query-driven, e.g.
`…/pexels-photo-32162196.jpeg?auto=compress&cs=tinysrgb&w=1440`.

---

## 2. Install / layout

Pure standard library (`urllib`) — no dependencies.

```
pexels_unofficial/
  __init__.py      # public exports
  client.py        # PexelsUnofficial + errors + SearchResult
  models.py        # Photo, Video, VideoFile, User
  cli.py           # `python -m pexels_unofficial ...`
  fetch_secret.py  # capture the live credential from a real browser session
tests/
  test_parsing.py  # verifies models against real captured responses
```

## 3. Getting your credential (one-time, ~15 seconds)

### Automated (recommended)

`fetch_secret` drives a real browser (Playwright/Chromium — it passes
Cloudflare), loads pexels.com, and prints the auth header(s) the frontend
actually sends. It only *observes* real traffic; it forges and brute-forces
nothing.

```bash
pip install playwright && python -m playwright install chromium   # one-time
python -m pexels_unofficial.fetch_secret            # human-readable
python -m pexels_unofficial.fetch_secret --export   # ready-to-paste export lines
```

Typical output on the current deploy:

```bash
export PEXELS_CLIENT_ID="4faffa81915014bbd90c420f22898950"
export PEXELS_CLIENT_TYPE="react"
```

You still need a Cloudflare `cf_clearance` cookie + matching User-Agent to call
the API from a script (see the Auth model). Grab those from the same browser
session (DevTools → Application → Cookies, and the request's User-Agent).

### Manual (DevTools)

1. Open <https://www.pexels.com/search/nature/> in your browser.
2. Open DevTools → **Network**, filter for `api/v3`.
3. Scroll the page so a `search/photos?...` request fires.
4. Click it → **Headers** → **Request Headers** → copy `pexels-client-id`
   (or `Secret-Key` on an older deploy).
5. Copy your `cf_clearance` cookie and your exact `User-Agent` from the same
   request.

```bash
export PEXELS_CLIENT_ID="<the pexels-client-id value>"
export PEXELS_COOKIE="cf_clearance=...."
export PEXELS_USER_AGENT="<the exact UA from that request>"
# legacy deploys instead: export PEXELS_SECRET_KEY="<value>"
```

## 4. Usage

### Library

```python
from pexels_unofficial import PexelsUnofficial

px = PexelsUnofficial(
    client_id="<pexels-client-id>",       # or secret_key="<key>" on old deploys
    cookie="cf_clearance=...",             # required in practice (Cloudflare)
    user_agent="<exact UA for that cookie>",
    min_interval=0.5,                      # be gentle
)

# one page
res = px.search_photos("mountains", per_page=24, page=1)
for photo in res:
    print(photo.id, photo.title, f"{photo.width}x{photo.height}", photo.download_link)
print("more pages?", res.has_more)

# auto-paginate up to N items
for photo in px.iter_photos("autumn forest", max_items=120):
    print(photo.page_url)

# videos — pick a rendition
for v in px.iter_videos("ocean", max_items=30):
    f = v.file_at_most(1080)      # largest rendition <= 1080p
    print(v.title, v.duration, f.width, "x", f.height, f.link)

px.search_suggestions("nature")
px.trending()
px.ip_country()
```

### CLI

```bash
python -m pexels_unofficial photos "mountains" --max 20
python -m pexels_unofficial videos "ocean" --max 15 --min-height 1080
python -m pexels_unofficial photos "sunset" --json > sunset.json
python -m pexels_unofficial suggest "nature"
```

## 5. Behave

- A built-in `min_interval` self-throttle (default 0.5s in the CLI). Keep it on.
- The internal API has no published rate limits; hammering it will get your IP
  Cloudflare-blocked. The official API gives you 200 req/h + 20k/month for free
  with none of this fragility.
- Respect the Pexels [license](https://www.pexels.com/license/) and attribute
  photographers (`photo.photographer`, `photo.photographer.profile_url`).

## 6. Tests

```bash
python tests/test_parsing.py
```

Validates `Photo`/`Video` parsing against trimmed copies of **real** captured
`/api/v3/search/{photos,videos}` responses.
