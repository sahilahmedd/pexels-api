"""
Local web UI for manually testing the unofficial Pexels client.

A static page can't talk to the internal API directly (CORS + Cloudflare + the
credential lives server-side), so this is a tiny stdlib HTTP server that wraps
``PexelsUnofficial`` and serves a frontend which calls *this* server.

Run it:

    python -m pexels_unofficial.webui              # http://127.0.0.1:8799
    python -m pexels_unofficial.webui --port 9000
    python -m pexels_unofficial.webui --open        # also print the URL

Then in the page click **Capture credentials** (drives a real browser once via
Playwright to grab a fresh pexels-client-id + cf_clearance + UA), and search.

No web framework — only the standard library. Playwright is needed only for the
credential-capture step (same dependency the CLI's fetch_secret uses).
"""

from __future__ import annotations

import argparse
import json
import os
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

from . import fetch_secret
from .client import DEFAULT_UA, PexelsError, PexelsUnofficial

_HTML_PATH = os.path.join(os.path.dirname(__file__), "static", "index.html")

# Server-wide state: the live client + the creds it was built from.
_STATE = {"client": None, "creds": None}
_LOCK = threading.Lock()


def _build_client(creds: dict) -> PexelsUnofficial:
    return PexelsUnofficial(
        creds.get("client_id") or "",
        secret_key=creds.get("secret_key") or "",
        client_type=creds.get("client_type") or "react",
        cookie=creds.get("cookie"),
        user_agent=creds.get("user_agent") or DEFAULT_UA,
        min_interval=0.4,
    )


# -- serialization ---------------------------------------------------------- #

def _photo_json(p) -> dict:
    return {
        "id": p.id,
        "title": p.title or "(untitled)",
        "width": p.width,
        "height": p.height,
        "avg_color": p.avg_color,
        "photographer": p.photographer.name if p.photographer else None,
        "photographer_url": p.photographer.profile_url if p.photographer else None,
        "thumb": p.medium or p.small or p.large,
        "large": p.large,
        "download": p.download_link,
        "page_url": p.page_url,
        "tags": (p.tags or [])[:6],
    }


def _video_json(v) -> dict:
    bf = v.best_file()
    return {
        "id": v.id,
        "title": v.title or "(untitled)",
        "duration": v.duration,
        "fps": v.fps,
        "width": v.width,
        "height": v.height,
        "user": v.user.name if v.user else None,
        "thumb": v.thumbnail_large,
        "preview": v.preview_src,
        "best": (
            {"w": bf.width, "h": bf.height, "link": bf.link, "download": bf.download_link}
            if bf else None
        ),
        "renditions": [
            {"w": f.width, "h": f.height, "fps": f.fps, "link": f.link}
            for f in sorted(v.files, key=lambda f: -f.pixels)
        ],
        "page_url": v.page_url,
    }


def _status_payload() -> dict:
    creds = _STATE["creds"]
    ready = _STATE["client"] is not None
    out = {
        "ready": ready,
        "client_id_preview": None,
        "client_type": None,
        "captured_cf": None,
        "user_agent": None,
    }
    if creds:
        cid = creds.get("client_id") or ""
        out["client_id_preview"] = (cid[:6] + "…") if cid else None
        out["client_type"] = creds.get("client_type")
        out["captured_cf"] = creds.get("captured_cf")
        out["user_agent"] = creds.get("user_agent")
    return out


# -- request handler --------------------------------------------------------- #

class Handler(BaseHTTPRequestHandler):
    server_version = "pexels-webui/1.0"

    def log_message(self, fmt, *args):  # quieter console
        pass

    # helpers
    def _send_json(self, obj, status=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self):
        try:
            with open(_HTML_PATH, "rb") as f:
                body = f.read()
        except FileNotFoundError:
            self._send_json({"error": "index.html missing"}, 500)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _query(self):
        return urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)

    def _client_or_error(self) -> Optional[PexelsUnofficial]:
        c = _STATE["client"]
        if c is None:
            self._send_json(
                {"ok": False, "error": "No credentials yet. Click "
                 "“Capture credentials” first."}, 200)
            return None
        return c

    # routing
    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self._send_html()
        if path == "/api/status":
            payload = _status_payload()
            if payload["ready"]:
                try:
                    payload["ip_country"] = _STATE["client"].ip_country()
                except Exception as e:
                    payload["ip_country_error"] = f"{type(e).__name__}: {e}"
            return self._send_json(payload)
        if path == "/api/photos":
            return self._do_search("photos")
        if path == "/api/videos":
            return self._do_search("videos")
        if path == "/api/suggest":
            return self._do_suggest()
        return self._send_json({"error": "not found"}, 404)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/capture":
            return self._do_capture()
        return self._send_json({"error": "not found"}, 404)

    # actions
    def _do_capture(self):
        with _LOCK:
            try:
                creds = fetch_secret.capture_session(query="nature", timeout=40.0)
            except fetch_secret.SetupError as e:
                return self._send_json({"ok": False, "error": str(e)}, 200)
            except Exception as e:
                return self._send_json(
                    {"ok": False, "error": f"capture failed: {type(e).__name__}: {e}"}, 200)
            if not creds.get("client_id") and not creds.get("secret_key"):
                return self._send_json(
                    {"ok": False, "error": "No credential seen on /api/v3 traffic."}, 200)
            _STATE["creds"] = creds
            _STATE["client"] = _build_client(creds)
        payload = {"ok": True}
        payload.update(_status_payload())
        try:
            payload["ip_country"] = _STATE["client"].ip_country()
        except Exception as e:
            payload["ip_country_error"] = f"{type(e).__name__}: {e}"
        return self._send_json(payload)

    def _do_search(self, kind: str):
        c = self._client_or_error()
        if c is None:
            return
        q = self._query()
        query = (q.get("q") or [""])[0].strip()
        if not query:
            return self._send_json({"ok": False, "error": "empty query"}, 200)
        try:
            per_page = max(1, min(80, int((q.get("per_page") or ["24"])[0])))
        except ValueError:
            per_page = 24
        try:
            if kind == "photos":
                res = c.search_photos(query, per_page=per_page)
                items = [_photo_json(p) for p in res]
            else:
                res = c.search_videos(query, per_page=per_page)
                items = [_video_json(v) for v in res]
        except PexelsError as e:
            return self._send_json(
                {"ok": False, "error": str(e),
                 "hint": "Credential/cookie may have expired — re-capture."}, 200)
        except Exception as e:
            return self._send_json(
                {"ok": False, "error": f"{type(e).__name__}: {e}"}, 200)
        return self._send_json({
            "ok": True, "kind": kind, "query": query,
            "count": len(items), "has_more": res.has_more, "items": items,
        })

    def _do_suggest(self):
        c = _STATE["client"]
        q = self._query()
        query = (q.get("q") or [""])[0].strip()
        if c is None or not query:
            return self._send_json({"ok": True, "suggestions": []})
        try:
            raw = c.search_suggestions(query)
            sugg = (((raw or {}).get("data") or {}).get("attributes") or {}).get("suggestions") or []
        except Exception:
            sugg = []
        return self._send_json({"ok": True, "suggestions": sugg[:8]})


def serve(host: str = "127.0.0.1", port: int = 8799) -> None:
    httpd = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{port}"
    print(f"pexels web UI on {url}  (Ctrl-C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping…")
    finally:
        httpd.server_close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pexels_unofficial.webui")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PEXELS_WEBUI_PORT", "8799")))
    ap.add_argument("--open", action="store_true", help="print the URL prominently")
    args = ap.parse_args(argv)
    if args.open:
        print(f"==> open http://{args.host}:{args.port} <==")
    serve(args.host, args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
