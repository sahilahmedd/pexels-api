"""
pexels_unofficial.api — a small JSON HTTP API over the internal Pexels client,
meant to be embedded in / called from other apps.

Run it
------
    python -m pexels_unofficial.api                       # 127.0.0.1:8800
    python -m pexels_unofficial.api --host 0.0.0.0 --port 8800
    python -m pexels_unofficial.api --api-key SECRET --cors "*"

Credentials
-----------
The internal API needs a `pexels-client-id` (or legacy `Secret-Key`) plus a
Cloudflare `cf_clearance` cookie and the matching User-Agent. This server gets
them in three ways, in order:

  1. a persisted creds file (default ~/.pexels_unofficial.json), reused across
     restarts;
  2. environment: PEXELS_CLIENT_ID / PEXELS_COOKIE / PEXELS_USER_AGENT /
     PEXELS_SECRET_KEY / PEXELS_CLIENT_TYPE;
  3. POST /v1/credentials/capture — drives a real browser once (Playwright) to
     grab a fresh set, then persists it.

With auto-capture on (default, when Playwright is importable) the server
transparently re-captures when Cloudflare's cookie expires, so integrators
rarely touch credentials. `cf_clearance` is IP+UA-bound and short-lived; the
long-lived `pexels-client-id` only rotates on a Pexels deploy.

Endpoints (all JSON)
--------------------
    GET  /                          api info + endpoint list
    GET  /v1/health                 {ok, ready, playwright, auto_capture}
    GET  /v1/credentials            credential status (no secret values)
    POST /v1/credentials/capture    (re)capture + persist
    GET  /v1/photos?query=&page=&per_page=[&raw=1]
    GET  /v1/videos?query=&page=&per_page=&min_height=[&raw=1]
    GET  /v1/suggest?query=
    GET  /v1/trending
    GET  /v1/ip-country

Auth: if --api-key / $PEXELS_API_KEY is set, every /v1 request must send it as
`X-API-Key: <key>` or `Authorization: Bearer <key>`.

Envelope: success is `{"ok": true, ...}`; failure is `{"ok": false, "error",
"code"}` with a matching HTTP status (400 bad request, 401 unauthorized, 404,
503 no_credentials, 502 upstream error).
"""

from __future__ import annotations

import argparse
import json
import os
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

from . import fetch_secret
from .client import DEFAULT_UA, PexelsAuthError, PexelsError, PexelsUnofficial

DEFAULT_CREDS_FILE = os.path.join(os.path.expanduser("~"), ".pexels_unofficial.json")

CRED_ENV = {
    "client_id": "PEXELS_CLIENT_ID",
    "secret_key": "PEXELS_SECRET_KEY",
    "client_type": "PEXELS_CLIENT_TYPE",
    "cookie": "PEXELS_COOKIE",
    "user_agent": "PEXELS_USER_AGENT",
}


class Config:
    host = "127.0.0.1"
    port = 8800
    api_key = ""
    cors = ""           # e.g. "*" or "https://app.example.com"; "" disables CORS
    creds_file = DEFAULT_CREDS_FILE
    auto_capture = True


CFG = Config()

_STATE = {"client": None, "creds": None}
_LOCK = threading.Lock()


# --------------------------------------------------------------------------- #
# credentials                                                                  #
# --------------------------------------------------------------------------- #

def _build_client(creds: dict) -> PexelsUnofficial:
    return PexelsUnofficial(
        creds.get("client_id") or "",
        secret_key=creds.get("secret_key") or "",
        client_type=creds.get("client_type") or "react",
        cookie=creds.get("cookie"),
        user_agent=creds.get("user_agent") or DEFAULT_UA,
        min_interval=0.3,
    )


def _has_credential(creds: Optional[dict]) -> bool:
    return bool(creds and (creds.get("client_id") or creds.get("secret_key")))


def _persist(creds: dict) -> None:
    try:
        with open(CFG.creds_file, "w", encoding="utf-8") as f:
            json.dump(creds, f)
        try:
            os.chmod(CFG.creds_file, 0o600)  # best effort (POSIX)
        except OSError:
            pass
    except OSError:
        pass  # non-fatal: creds just won't survive a restart


def _load_persisted() -> Optional[dict]:
    try:
        with open(CFG.creds_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if _has_credential(data) else None
    except (OSError, ValueError):
        return None


def _load_from_env() -> Optional[dict]:
    creds = {k: os.environ.get(env) for k, env in CRED_ENV.items()}
    creds = {k: v for k, v in creds.items() if v}
    return creds if _has_credential(creds) else None


def _capture(query: str = "nature") -> dict:
    """Run a fresh capture, install the client, and persist. Raises on failure."""
    creds = fetch_secret.capture_session(query=query, timeout=40.0)
    if not _has_credential(creds):
        raise PexelsAuthError("capture saw no credential on /api/v3 traffic")
    creds["captured_at"] = int(time.time())
    with _LOCK:
        _STATE["creds"] = creds
        _STATE["client"] = _build_client(creds)
    _persist(creds)
    return creds


def _bootstrap() -> None:
    """Load credentials at startup from the persisted file or the environment."""
    creds = _load_persisted() or _load_from_env()
    if creds:
        _STATE["creds"] = creds
        _STATE["client"] = _build_client(creds)


def _playwright_available() -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec("playwright") is not None
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# serialization                                                                #
# --------------------------------------------------------------------------- #

def _user_json(u) -> Optional[dict]:
    if not u:
        return None
    return {
        "id": u.id, "name": u.name, "username": u.username, "slug": u.slug,
        "location": u.location, "profile_url": u.profile_url, "avatar": u.avatar_medium,
    }


def _photo_json(p, raw=False) -> dict:
    out = {
        "id": p.id, "title": p.title, "slug": p.slug, "description": p.description,
        "width": p.width, "height": p.height, "aspect_ratio": p.aspect_ratio,
        "avg_color": p.avg_color, "palette": p.palette, "alt": p.alt, "tags": p.tags,
        "photographer": _user_json(p.photographer),
        "images": {"small": p.small, "medium": p.medium, "large": p.large,
                   "download": p.download_link},
        "page_url": p.page_url,
    }
    if raw:
        out["raw"] = p.raw
    return out


def _video_json(v, raw=False) -> dict:
    bf = v.best_file()
    out = {
        "id": v.id, "title": v.title, "slug": v.slug, "description": v.description,
        "width": v.width, "height": v.height, "duration": v.duration, "fps": v.fps,
        "aspect_ratio": v.aspect_ratio, "tags": v.tags,
        "user": _user_json(v.user),
        "thumbnail": v.thumbnail_large, "preview": v.preview_src,
        "best_file": ({"width": bf.width, "height": bf.height, "fps": bf.fps,
                       "link": bf.link, "download_link": bf.download_link,
                       "file_type": bf.file_type} if bf else None),
        "files": [{"width": f.width, "height": f.height, "fps": f.fps,
                   "link": f.link, "download_link": f.download_link,
                   "file_type": f.file_type}
                  for f in sorted(v.files, key=lambda f: -f.pixels)],
        "page_url": v.page_url,
    }
    if raw:
        out["raw"] = v.raw
    return out


API_INFO = {
    "name": "pexels-unofficial API",
    "version": "1.0",
    "note": "Unofficial wrapper over pexels.com internal /api/v3. Not affiliated "
            "with Pexels; prefer the official API (https://www.pexels.com/api/).",
    "endpoints": [
        "GET /v1/health", "GET /v1/credentials", "POST /v1/credentials/capture",
        "GET /v1/photos?query=&page=&per_page=", "GET /v1/videos?query=&page=&per_page=&min_height=",
        "GET /v1/suggest?query=", "GET /v1/trending", "GET /v1/ip-country",
    ],
}


# --------------------------------------------------------------------------- #
# HTTP handler                                                                 #
# --------------------------------------------------------------------------- #

class Handler(BaseHTTPRequestHandler):
    server_version = "pexels-api/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    # -- low-level responses
    def _cors_headers(self):
        if CFG.cors:
            self.send_header("Access-Control-Allow-Origin", CFG.cors)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key, Authorization")
            self.send_header("Access-Control-Max-Age", "600")

    def _json(self, obj, status=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors_headers()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _err(self, code: str, message: str, status: int):
        self._json({"ok": False, "code": code, "error": message}, status)

    # -- auth
    def _authorized(self) -> bool:
        if not CFG.api_key:
            return True
        key = self.headers.get("X-API-Key")
        if not key:
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                key = auth[7:].strip()
        return key == CFG.api_key

    def _query(self):
        return urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)

    def _qs(self, q, name, default=""):
        return (q.get(name) or [default])[0]

    # -- client access with optional auto-recapture
    def _client(self):
        return _STATE["client"]

    def _with_client(self, fn):
        """Call fn(client); on an upstream auth/Cloudflare error, auto-recapture
        once (if enabled) and retry. Returns (result, None) or (None, (code,msg,status))."""
        client = self._client()
        if client is None:
            if CFG.auto_capture and _playwright_available():
                try:
                    _capture()
                    client = self._client()
                except Exception as e:
                    return None, ("no_credentials",
                                  f"no credentials and auto-capture failed: {e}", 503)
            else:
                return None, ("no_credentials",
                              "no credentials; POST /v1/credentials/capture first", 503)
        try:
            return fn(client), None
        except PexelsAuthError as e:
            if CFG.auto_capture and _playwright_available():
                try:
                    _capture()
                    return fn(self._client()), None
                except PexelsAuthError as e2:
                    return None, ("upstream_auth", str(e2), 502)
                except Exception as e2:
                    return None, ("capture_failed", str(e2), 502)
            return None, ("upstream_auth", str(e), 502)
        except PexelsError as e:
            return None, ("upstream_error", str(e), 502)

    # -- routing
    def do_OPTIONS(self):
        self.send_response(204)
        self._cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            return self._json({"ok": True, **API_INFO})
        if path == "/v1/health":
            return self._json({
                "ok": True,
                "ready": _has_credential(_STATE["creds"]),
                "playwright": _playwright_available(),
                "auto_capture": CFG.auto_capture and _playwright_available(),
            })
        if not path.startswith("/v1/"):
            return self._err("not_found", "no such route", 404)
        if not self._authorized():
            return self._err("unauthorized", "missing or invalid API key", 401)

        if path == "/v1/credentials":
            return self._json({"ok": True, **_credentials_status()})
        if path == "/v1/photos":
            return self._search("photos")
        if path == "/v1/videos":
            return self._search("videos")
        if path == "/v1/suggest":
            return self._simple(lambda c: {"suggestions": _suggestions(c, self._qs(self._query(), "query"))})
        if path == "/v1/trending":
            return self._simple(lambda c: {"trending": c.trending()})
        if path == "/v1/ip-country":
            return self._simple(lambda c: {"country": c.ip_country()})
        return self._err("not_found", "no such route", 404)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if not path.startswith("/v1/"):
            return self._err("not_found", "no such route", 404)
        if not self._authorized():
            return self._err("unauthorized", "missing or invalid API key", 401)
        if path == "/v1/credentials/capture":
            if not _playwright_available():
                return self._err("playwright_missing",
                                 "Playwright not installed: pip install playwright && "
                                 "python -m playwright install chromium", 503)
            q = self._query()
            try:
                _capture(query=self._qs(q, "query", "nature"))
            except fetch_secret.SetupError as e:
                return self._err("playwright_missing", str(e), 503)
            except Exception as e:
                return self._err("capture_failed", f"{type(e).__name__}: {e}", 502)
            return self._json({"ok": True, **_credentials_status()})
        return self._err("not_found", "no such route", 404)

    # -- endpoint impls
    def _search(self, kind: str):
        q = self._query()
        query = self._qs(q, "query").strip()
        if not query:
            return self._err("bad_request", "missing 'query' parameter", 400)
        try:
            page = max(1, int(self._qs(q, "page", "1")))
        except ValueError:
            page = 1
        try:
            per_page = max(1, min(80, int(self._qs(q, "per_page", "24"))))
        except ValueError:
            per_page = 24
        raw = self._qs(q, "raw") in ("1", "true", "yes")

        def run(c):
            if kind == "photos":
                res = c.search_photos(query, page=page, per_page=per_page)
                items = [_photo_json(p, raw) for p in res]
            else:
                res = c.search_videos(query, page=page, per_page=per_page)
                items = [_video_json(v, raw) for v in res]
            return res, items

        result, err = self._with_client(run)
        if err:
            return self._err(*err)
        res, items = result
        return self._json({
            "ok": True, "kind": kind, "query": query, "page": page,
            "per_page": per_page, "count": len(items), "has_more": res.has_more,
            "items": items,
        })

    def _simple(self, fn):
        result, err = self._with_client(fn)
        if err:
            return self._err(*err)
        return self._json({"ok": True, **result})


def _suggestions(client, query):
    query = (query or "").strip()
    if not query:
        return []
    raw = client.search_suggestions(query)
    return (((raw or {}).get("data") or {}).get("attributes") or {}).get("suggestions") or []


def _credentials_status() -> dict:
    creds = _STATE["creds"] or {}
    cid = creds.get("client_id") or ""
    return {
        "ready": _has_credential(creds),
        "client_id_preview": (cid[:6] + "…") if cid else None,
        "client_type": creds.get("client_type"),
        "has_secret_key": bool(creds.get("secret_key")),
        "has_cf_clearance": bool(creds.get("cookie")),
        "user_agent": creds.get("user_agent"),
        "captured_at": creds.get("captured_at"),
        "source_file": CFG.creds_file,
    }


def serve() -> None:
    _bootstrap()
    httpd = ThreadingHTTPServer((CFG.host, CFG.port), Handler)
    url = f"http://{CFG.host}:{CFG.port}"
    ready = _has_credential(_STATE["creds"])
    print(f"pexels API on {url}  (Ctrl-C to stop)")
    print(f"  credentials: {'loaded' if ready else 'none yet'} "
          f"| auto-capture: {CFG.auto_capture and _playwright_available()} "
          f"| api-key: {'on' if CFG.api_key else 'off'} "
          f"| cors: {CFG.cors or 'off'}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping…")
    finally:
        httpd.server_close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pexels_unofficial.api")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PEXELS_API_PORT", "8800")))
    ap.add_argument("--api-key", default=os.environ.get("PEXELS_API_KEY", ""),
                    help="require this key on /v1 requests (X-API-Key / Bearer)")
    ap.add_argument("--cors", default=os.environ.get("PEXELS_API_CORS", ""),
                    help="Access-Control-Allow-Origin value, e.g. '*' (default: off)")
    ap.add_argument("--creds-file", default=os.environ.get("PEXELS_CREDS_FILE", DEFAULT_CREDS_FILE))
    ap.add_argument("--no-auto-capture", action="store_true",
                    help="do not transparently re-capture on cookie expiry")
    args = ap.parse_args(argv)

    CFG.host = args.host
    CFG.port = args.port
    CFG.api_key = args.api_key
    CFG.cors = args.cors
    CFG.creds_file = args.creds_file
    CFG.auto_capture = not args.no_auto_capture

    serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
