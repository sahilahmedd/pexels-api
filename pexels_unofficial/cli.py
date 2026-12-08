"""
Command-line interface.

    set PEXELS_CLIENT_ID=<your pexels-client-id>
    set PEXELS_COOKIE=cf_clearance=<...>
    python -m pexels_unofficial photos "mountains" --per-page 10
    python -m pexels_unofficial videos "ocean" --max 15 --min-height 1080
    python -m pexels_unofficial suggest "nature"

The credential comes from PEXELS_CLIENT_ID (or --client-id) for the current
scheme, or PEXELS_SECRET_KEY (or --secret-key) for the legacy one. Because every
path is behind Cloudflare, you almost always also need a cf_clearance cookie
from PEXELS_COOKIE (or --cookie) and the matching UA from PEXELS_USER_AGENT (or
--user-agent). Capture all of these with:
    python -m pexels_unofficial.fetch_secret
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from .client import PexelsUnofficial, PexelsError


def _client(args) -> PexelsUnofficial:
    client_id = args.client_id or os.environ.get("PEXELS_CLIENT_ID", "")
    key = args.secret_key or os.environ.get("PEXELS_SECRET_KEY", "")
    cookie = args.cookie or os.environ.get("PEXELS_COOKIE")
    ua = args.user_agent or os.environ.get("PEXELS_USER_AGENT")
    kwargs = {"secret_key": key, "cookie": cookie, "min_interval": args.min_interval}
    if ua:
        kwargs["user_agent"] = ua
    return PexelsUnofficial(client_id, **kwargs)


def cmd_photos(args):
    c = _client(args)
    out = []
    for p in c.iter_photos(args.query, per_page=args.per_page, max_items=args.max):
        out.append(
            {
                "id": p.id,
                "title": p.title,
                "size": f"{p.width}x{p.height}",
                "by": p.photographer.name if p.photographer else None,
                "page_url": p.page_url,
                "download": p.download_link,
            }
        )
    _emit(out, args)


def cmd_videos(args):
    c = _client(args)
    out = []
    for v in c.iter_videos(args.query, per_page=args.per_page, max_items=args.max):
        f = v.file_at_most(args.min_height) if args.min_height else v.best_file()
        out.append(
            {
                "id": v.id,
                "title": v.title,
                "duration_s": v.duration,
                "by": v.user.name if v.user else None,
                "page_url": v.page_url,
                "file": {"size": f"{f.width}x{f.height}", "link": f.link} if f else None,
            }
        )
    _emit(out, args)


def cmd_suggest(args):
    _emit(_client(args).search_suggestions(args.query), args)


def cmd_trending(args):
    _emit(_client(args).trending(), args)


def _emit(data, args):
    if args.json:
        json.dump(data, sys.stdout, indent=2, ensure_ascii=False)
        print()
    elif isinstance(data, list):
        for row in data:
            if "file" in row:
                f = row.get("file") or {}
                print(f"[{row['id']}] {row['title']} ({row.get('duration_s')}s) "
                      f"{f.get('size','?')}  {f.get('link','')}")
            else:
                print(f"[{row['id']}] {row['title']} {row['size']}  {row['download']}")
        print(f"\n{len(data)} result(s).", file=sys.stderr)
    else:
        json.dump(data, sys.stdout, indent=2, ensure_ascii=False)
        print()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pexels_unofficial", description=__doc__)
    p.add_argument("--client-id", help="pexels-client-id header value (or $PEXELS_CLIENT_ID)")
    p.add_argument("--secret-key", help="legacy Secret-Key header value (or $PEXELS_SECRET_KEY)")
    p.add_argument("--cookie", help="Cookie header, e.g. cf_clearance=... (or $PEXELS_COOKIE)")
    p.add_argument("--user-agent", help="User-Agent; must match the cf_clearance cookie (or $PEXELS_USER_AGENT)")
    p.add_argument("--min-interval", type=float, default=0.5,
                   help="minimum seconds between requests (default 0.5)")
    p.add_argument("--json", action="store_true", help="emit raw JSON")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("photos", help="search photos")
    sp.add_argument("query")
    sp.add_argument("--per-page", type=int, default=24)
    sp.add_argument("--max", type=int, default=24, help="max items across pages")
    sp.set_defaults(func=cmd_photos)

    sv = sub.add_parser("videos", help="search videos")
    sv.add_argument("query")
    sv.add_argument("--per-page", type=int, default=24)
    sv.add_argument("--max", type=int, default=24)
    sv.add_argument("--min-height", type=int, default=0,
                    help="pick largest rendition up to this height")
    sv.set_defaults(func=cmd_videos)

    ss = sub.add_parser("suggest", help="search suggestions")
    ss.add_argument("query")
    ss.set_defaults(func=cmd_suggest)

    st = sub.add_parser("trending", help="trending searches")
    st.set_defaults(func=cmd_trending)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except PexelsError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
