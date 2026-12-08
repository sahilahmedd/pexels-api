"""
Capture the live auth header(s) the Pexels frontend uses for `/api/v3/`.

Why a script like this has to drive a real browser
--------------------------------------------------
The internal endpoints sit behind Cloudflare. A plain ``urllib``/``requests``
call is answered with ``HTTP 403`` before it ever reaches the app, so you
cannot just download a page and regex a token out of it. The credential is
also **not** a static string sitting in the JS bundle on the current deploy
(scanning every ``_next/static/*.js`` chunk finds no ``Secret-Key`` literal) --
it is attached at request time by the frontend code.

So the only robust, deploy-proof way to obtain it programmatically is to do
exactly what the README tells you to do by hand, but automated: open
pexels.com in a real browser that clears Cloudflare, let it make its normal
``/api/v3/`` calls, and read the request headers it actually sends.

This is purely *observational*. It opens the public site, scrolls it the way a
visitor would to trigger infinite-scroll, and records the headers the site
itself emits. It does not forge, guess, brute-force, replay, or otherwise probe
authentication, and it embeds no secret.

What it reports
---------------
Every auth-relevant header seen on real ``/api/v3/`` requests, e.g.:

* ``Secret-Key``        -- deploys that expose a per-deploy key client-side
* ``pexels-client-id``  -- the header the current ``en-us`` proxy path uses
* ``X-Client-Type``     -- usually ``react`` (often sent alongside the id)
* ``Authorization`` / ``X-Api-Key`` -- captured if a deploy ever uses them

Whatever the current build actually sends is what you get -- which is the whole
point of capturing instead of hardcoding.

Dependency
----------
Playwright (Chromium). One-time setup::

    pip install playwright
    python -m playwright install chromium

Usage
-----
    python -m pexels_unofficial.fetch_secret                # human-readable
    python -m pexels_unofficial.fetch_secret --json         # JSON to stdout
    python -m pexels_unofficial.fetch_secret --export       # shell `export` lines
    python -m pexels_unofficial.fetch_secret --query sunset # different search term
    python -m pexels_unofficial.fetch_secret --headful      # watch the browser
    python -m pexels_unofficial.fetch_secret --timeout 45   # seconds to observe

Exit codes: 0 = captured at least one auth header, 2 = none seen, 3 = setup
error (Playwright missing / browser not installed).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Dict, List

# Headers we treat as "auth-relevant" and will report (case-insensitive).
AUTH_HEADERS = (
    "secret-key",
    "pexels-client-id",
    "x-client-type",
    "authorization",
    "x-api-key",
)

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

SEARCH_URL = "https://www.pexels.com/search/{query}/"
API_MARKER = "/api/v3/"


class SetupError(RuntimeError):
    """Playwright not installed, or its browser is missing."""


def capture(
    query: str = "nature",
    *,
    timeout: float = 30.0,
    headful: bool = False,
    locale_hint: str = "en-US",
    user_agent: str = DEFAULT_UA,
    verbose: bool = True,
) -> Dict[str, object]:
    """
    Drive a real Chromium, load a Pexels search page, scroll to trigger the
    frontend's own `/api/v3/` calls, and collect the auth headers it sends.

    Returns a dict:
        {
          "auth_headers": { "pexels-client-id": ["<value>"], ... },
          "requests": [ {"url":..., "auth": {...}}, ... ],
          "seen": <int total /api/v3 requests observed>,
        }
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:  # pragma: no cover - environment dependent
        raise SetupError(
            "Playwright is not installed. Run:\n"
            "    pip install playwright\n"
            "    python -m playwright install chromium"
        ) from e

    collected: List[dict] = []
    # ordered de-dup: header name -> list of distinct values (first seen first)
    auth_headers: Dict[str, List[str]] = {}

    def note(request) -> None:
        url = request.url
        if API_MARKER not in url:
            return
        try:
            headers = request.headers  # already lower-cased keys in Playwright
        except Exception:
            headers = {}
        found = {}
        for name in AUTH_HEADERS:
            val = headers.get(name)
            if val:
                found[name] = val
                bucket = auth_headers.setdefault(name, [])
                if val not in bucket:
                    bucket.append(val)
        collected.append({"url": url, "auth": found})

    def _log(msg: str) -> None:
        if verbose:
            print(msg, file=sys.stderr)

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(headless=not headful)
        except Exception as e:  # browser binary not installed
            raise SetupError(
                "Could not launch Chromium. Install it with:\n"
                "    python -m playwright install chromium\n"
                f"(underlying error: {e})"
            ) from e

        context = browser.new_context(user_agent=user_agent, locale=locale_hint)
        page = context.new_page()
        page.on("request", note)

        url = SEARCH_URL.format(query=query)
        _log(f"[fetch_secret] opening {url}")
        page.goto(url, wait_until="domcontentloaded", timeout=int(timeout * 1000))

        # Nudge the page the way a visitor would so infinite-scroll fires the
        # JSON API. Stop early once we already have an auth header.
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if auth_headers:
                # give it one extra beat to catch siblings, then stop
                page.wait_for_timeout(800)
                break
            try:
                page.mouse.wheel(0, 4000)
            except Exception:
                pass
            page.wait_for_timeout(700)

        _log(f"[fetch_secret] observed {len(collected)} /api/v3 request(s)")
        context.close()
        browser.close()

    return {"auth_headers": auth_headers, "requests": collected, "seen": len(collected)}


def capture_session(
    query: str = "nature",
    *,
    timeout: float = 40.0,
    headful: bool = False,
    user_agent: str = DEFAULT_UA,
) -> Dict[str, object]:
    """
    Capture everything a script needs to actually *call* the API, not just the
    auth header: the ``pexels-client-id`` (and ``X-Client-Type``, and a legacy
    ``Secret-Key`` if the deploy sends one) **plus** the Cloudflare
    ``cf_clearance`` cookie and the matching User-Agent.

    Returns a dict ready to splat into ``PexelsUnofficial``::

        {"client_id", "client_type", "secret_key", "cookie", "user_agent",
         "captured_cf": bool, "seen": int}
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:  # pragma: no cover
        raise SetupError(
            "Playwright is not installed. Run:\n"
            "    pip install playwright\n"
            "    python -m playwright install chromium"
        ) from e

    found = {"client_id": None, "client_type": None, "secret_key": None}
    seen = 0

    def note(request) -> None:
        nonlocal seen
        if API_MARKER not in request.url:
            return
        seen += 1
        try:
            h = request.headers
        except Exception:
            return
        if h.get("pexels-client-id") and not found["client_id"]:
            found["client_id"] = h["pexels-client-id"]
        if h.get("x-client-type") and not found["client_type"]:
            found["client_type"] = h["x-client-type"]
        if h.get("secret-key") and not found["secret_key"]:
            found["secret_key"] = h["secret-key"]

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(headless=not headful)
        except Exception as e:
            raise SetupError(
                "Could not launch Chromium. Install it with:\n"
                "    python -m playwright install chromium\n"
                f"(underlying error: {e})"
            ) from e
        context = browser.new_context(user_agent=user_agent, locale="en-US")
        page = context.new_page()
        page.on("request", note)
        page.goto(
            SEARCH_URL.format(query=query),
            wait_until="domcontentloaded",
            timeout=int(timeout * 1000),
        )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not found["client_id"]:
            try:
                page.mouse.wheel(0, 4000)
            except Exception:
                pass
            page.wait_for_timeout(700)
        cookies = context.cookies("https://www.pexels.com")
        cf = next((c for c in cookies if c["name"] == "cf_clearance"), None)
        context.close()
        browser.close()

    return {
        "client_id": found["client_id"],
        "client_type": found["client_type"] or "react",
        "secret_key": found["secret_key"],
        "cookie": f"cf_clearance={cf['value']}" if cf else None,
        "user_agent": user_agent,
        "captured_cf": bool(cf),
        "seen": seen,
    }


# --------------------------------------------------------------------------- #
# Rendering                                                                    #
# --------------------------------------------------------------------------- #

_ENV_MAP = {
    "secret-key": "PEXELS_SECRET_KEY",
    "pexels-client-id": "PEXELS_CLIENT_ID",
    "x-client-type": "PEXELS_CLIENT_TYPE",
    "authorization": "PEXELS_AUTHORIZATION",
    "x-api-key": "PEXELS_API_KEY",
}


def render_human(result: Dict[str, object]) -> str:
    ah: Dict[str, List[str]] = result["auth_headers"]  # type: ignore[assignment]
    lines = []
    if not ah:
        lines.append(
            "No auth headers seen on /api/v3 requests. The page may not have "
            "triggered an API call (try a different --query or --headful), or "
            "Cloudflare blocked the browser. Fall back to the manual DevTools "
            "step in the README."
        )
        return "\n".join(lines)
    lines.append(f"Captured from {result['seen']} /api/v3 request(s):\n")
    for name, vals in ah.items():
        for v in vals:
            lines.append(f"  {name}: {v}")
    lines.append("")
    lines.append("Note: this deploy's auth header is above. If you see "
                 "`pexels-client-id` (and no `Secret-Key`), the client.py "
                 "default header scheme may need updating to match.")
    return "\n".join(lines)


def render_export(result: Dict[str, object]) -> str:
    ah: Dict[str, List[str]] = result["auth_headers"]  # type: ignore[assignment]
    lines = []
    for name, vals in ah.items():
        env = _ENV_MAP.get(name, "PEXELS_" + name.upper().replace("-", "_"))
        # first distinct value wins for the export form
        lines.append(f'export {env}="{vals[0]}"')
    return "\n".join(lines) if lines else "# nothing captured"


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m pexels_unofficial.fetch_secret",
        description="Capture the live auth header(s) the Pexels frontend uses.",
    )
    ap.add_argument("--query", default="nature", help="search term to load (default: nature)")
    ap.add_argument("--timeout", type=float, default=30.0, help="seconds to observe (default: 30)")
    ap.add_argument("--headful", action="store_true", help="show the browser window")
    ap.add_argument("--json", action="store_true", help="emit JSON to stdout")
    ap.add_argument("--export", action="store_true", help="emit shell `export` lines")
    ap.add_argument("--user-agent", default=DEFAULT_UA, help="override the User-Agent")
    args = ap.parse_args(argv)

    try:
        result = capture(
            args.query,
            timeout=args.timeout,
            headful=args.headful,
            user_agent=args.user_agent,
            verbose=not args.json,
        )
    except SetupError as e:
        print(str(e), file=sys.stderr)
        return 3

    if args.json:
        print(json.dumps(result, indent=2))
    elif args.export:
        print(render_export(result))
    else:
        print(render_human(result))

    return 0 if result["auth_headers"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
