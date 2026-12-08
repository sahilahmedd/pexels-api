"""
Client for the internal Pexels web API (`https://www.pexels.com/{locale}/api/v3/`).

Reverse-engineered endpoint map
-------------------------------
    GET /{locale}/api/v3/search/photos?query=&page=&per_page=&seo_tags=true
    GET /{locale}/api/v3/search/videos?query=&page=&per_page=&seo_tags=true
    GET /{locale}/api/v3/search/suggestions/{query}
    GET /{locale}/api/v3/search/trending
    GET /{locale}/api/v3/collections/suggestions/?terms[]=a&terms[]=b
    GET /api/v3/ip-country

Envelope: { "data": [ { "id", "type", "attributes": {...} } ], "meta": {...} }

Auth model
----------
* The frontend identifies itself with a `pexels-client-id` request header plus
  `X-Client-Type: react` (observed on the live en-us deploy, 2026-12-08). Older
  deploys instead expose a per-deploy `Secret-Key` header. Either way the value
  is not a per-user credential; without it the API returns 401 with
  {"error_messages": ["Bad API credentials."]}. This library ships no credential
  — you supply your own. Capture it from a real browser session with
  `python -m pexels_unofficial.fetch_secret` (or the DevTools steps in README).
* Pass `client_id=` for the current scheme, `secret_key=` for the older one, or
  both; whichever you give is sent.
* Every path sits behind Cloudflare, which 403s a plain urllib request. To call
  it from a script you must pass a `cf_clearance` cookie AND the exact
  `User-Agent` that obtained it (fetch_secret can capture both).
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from typing import Iterator, List, Optional

from .models import Photo, Video

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class PexelsError(Exception):
    """Base error."""


class PexelsAuthError(PexelsError):
    """401 — missing/invalid Secret-Key, or a Cloudflare challenge."""


class PexelsHTTPError(PexelsError):
    def __init__(self, status: int, body: str, url: str):
        self.status = status
        self.body = body
        self.url = url
        super().__init__(f"HTTP {status} for {url}: {body[:200]}")


class SearchResult:
    """A single page of results plus helpers to walk to the next page."""

    def __init__(self, items: list, page: int, per_page: int, query: str, meta: dict):
        self.items = items
        self.page = page
        self.per_page = per_page
        self.query = query
        self.meta = meta or {}

    def __iter__(self):
        return iter(self.items)

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        return self.items[i]

    @property
    def has_more(self) -> bool:
        # The API doesn't always return a reliable total; a full page implies more.
        pag = self.meta.get("pagination") if isinstance(self.meta, dict) else None
        if isinstance(pag, dict) and "total_pages" in pag:
            try:
                return self.page < int(pag["total_pages"])
            except (TypeError, ValueError):
                pass
        return len(self.items) >= self.per_page

    def __repr__(self):
        return (
            f"SearchResult(query={self.query!r}, page={self.page}, "
            f"count={len(self.items)}, has_more={self.has_more})"
        )


class PexelsUnofficial:
    def __init__(
        self,
        client_id: str = "",
        *,
        secret_key: str = "",
        client_type: str = "react",
        locale: str = "en-us",
        cookie: Optional[str] = None,
        user_agent: str = DEFAULT_UA,
        timeout: float = 20.0,
        min_interval: float = 0.0,
    ):
        """
        :param client_id:  value of the `pexels-client-id` header — the current
                           scheme (capture it with `fetch_secret`).
        :param secret_key: value of the legacy `Secret-Key` header, for deploys
                           that still use it. Give client_id, secret_key, or both.
        :param client_type: value of `X-Client-Type` (sent only with client_id).
        :param locale:     url locale segment, e.g. "en-us".
        :param cookie:     raw Cookie header (e.g. "cf_clearance=..."); required
                           in practice because every path is behind Cloudflare.
        :param user_agent: must match the UA that obtained the cf_clearance cookie.
        :param timeout:    per-request timeout, seconds.
        :param min_interval: minimum seconds between requests (gentle self-throttle).
        """
        if not client_id and not secret_key:
            raise PexelsAuthError(
                "A credential is required: pass client_id (the 'pexels-client-id' "
                "header) and/or secret_key (the legacy 'Secret-Key' header). "
                "Capture one with `python -m pexels_unofficial.fetch_secret`."
            )
        self.client_id = client_id
        self.secret_key = secret_key
        self.client_type = client_type
        self.locale = locale.strip("/")
        self.cookie = cookie
        self.user_agent = user_agent
        self.timeout = timeout
        self.min_interval = min_interval
        self._last_request = 0.0
        self._base = "https://www.pexels.com"

    # -- transport -----------------------------------------------------------

    def _get(self, path: str, params: Optional[dict] = None, locale: bool = True) -> dict:
        """Fetch a JSON endpoint and decode it."""
        body = self._fetch_text(path, params, locale)
        try:
            return json.loads(body)
        except json.JSONDecodeError as e:
            raise PexelsError(
                f"Expected JSON but got a non-JSON body ({len(body)} bytes): "
                f"{body[:120]!r}"
            ) from e

    def _fetch_text(self, path: str, params: Optional[dict] = None, locale: bool = True) -> str:
        """Transport: GET the URL and return the raw response body as text.

        Some endpoints (e.g. ip-country) return plain text rather than JSON, so
        the JSON decode lives in _get, not here.
        """
        if self.min_interval:
            wait = self.min_interval - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)

        prefix = f"/{self.locale}" if locale and self.locale else ""
        url = f"{self._base}{prefix}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params, doseq=True)

        headers = {
            "Accept": "application/json, text/plain, */*",
            "User-Agent": self.user_agent,
            "Referer": f"{self._base}/",
        }
        if self.client_id:
            headers["pexels-client-id"] = self.client_id
            headers["X-Client-Type"] = self.client_type
        if self.secret_key:
            headers["Secret-Key"] = self.secret_key
        if self.cookie:
            headers["Cookie"] = self.cookie

        req = urllib.request.Request(url, headers=headers, method="GET")
        self._last_request = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace") if e.fp else ""
            if e.code in (401, 403):
                raise PexelsAuthError(
                    f"HTTP {e.code} from {url}. Likely an expired/invalid Secret-Key "
                    f"or a Cloudflare challenge. Body: {body[:200]}"
                ) from e
            raise PexelsHTTPError(e.code, body, url) from e
        except urllib.error.URLError as e:
            raise PexelsError(f"Network error for {url}: {e}") from e

    # -- search --------------------------------------------------------------

    def search_photos(
        self,
        query: str,
        *,
        page: int = 1,
        per_page: int = 24,
        seo_tags: bool = True,
        extra_params: Optional[dict] = None,
    ) -> SearchResult:
        params = {"query": query, "page": page, "per_page": per_page}
        if seo_tags:
            params["seo_tags"] = "true"
        if extra_params:
            params.update(extra_params)
        data = self._get("/api/v3/search/photos", params)
        items = [Photo.from_item(it) for it in data.get("data", [])]
        return SearchResult(items, page, per_page, query, data.get("meta", {}))

    def search_videos(
        self,
        query: str,
        *,
        page: int = 1,
        per_page: int = 24,
        seo_tags: bool = True,
        extra_params: Optional[dict] = None,
    ) -> SearchResult:
        params = {"query": query, "page": page, "per_page": per_page}
        if seo_tags:
            params["seo_tags"] = "true"
        if extra_params:
            params.update(extra_params)
        data = self._get("/api/v3/search/videos", params)
        items = [Video.from_item(it) for it in data.get("data", [])]
        return SearchResult(items, page, per_page, query, data.get("meta", {}))

    # -- pagination helpers --------------------------------------------------

    def iter_photos(
        self, query: str, *, per_page: int = 24, max_items: Optional[int] = None, start_page: int = 1
    ) -> Iterator[Photo]:
        yield from self._iter(self.search_photos, query, per_page, max_items, start_page)

    def iter_videos(
        self, query: str, *, per_page: int = 24, max_items: Optional[int] = None, start_page: int = 1
    ) -> Iterator:
        yield from self._iter(self.search_videos, query, per_page, max_items, start_page)

    def _iter(self, fn, query, per_page, max_items, start_page):
        count = 0
        page = start_page
        while True:
            result = fn(query, page=page, per_page=per_page)
            if not len(result):
                return
            for item in result:
                yield item
                count += 1
                if max_items is not None and count >= max_items:
                    return
            if not result.has_more:
                return
            page += 1

    # -- auxiliary endpoints -------------------------------------------------

    def search_suggestions(self, query: str) -> dict:
        return self._get("/api/v3/search/suggestions/" + urllib.parse.quote(query))

    def trending(self) -> dict:
        return self._get("/api/v3/search/trending")

    def collection_suggestions(self, terms: List[str]) -> dict:
        return self._get("/api/v3/collections/suggestions/", {"terms[]": terms})

    def ip_country(self) -> str:
        # Served without the locale prefix, and returns a bare ISO country code
        # as plain text (e.g. "IN"), not JSON.
        return self._fetch_text("/api/v3/ip-country", locale=False).strip()
