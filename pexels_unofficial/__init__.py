"""
pexels_unofficial — an unofficial client for the internal Pexels web API.

This talks to the SAME private `/api/v3/` endpoints that pexels.com's own
Next.js frontend uses (reverse-engineered from live network traffic), NOT the
official public API at api.pexels.com.

Auth: the frontend identifies itself with a `pexels-client-id` header (plus
`X-Client-Type: react`) on the current deploy, or a legacy per-deploy
`Secret-Key` header on older ones. This library does NOT scrape or ship any
credential — you supply your own, captured from a real browser session with
`python -m pexels_unofficial.fetch_secret` (or DevTools — see README). Every
path is behind Cloudflare, so you also need a `cf_clearance` cookie and a
matching User-Agent.

For most use cases the official free API (https://www.pexels.com/api/) is the
better, supported, ToS-compliant choice. Use this only when you specifically
need the internal endpoints.
"""

from .client import (
    PexelsUnofficial,
    PexelsError,
    PexelsAuthError,
    PexelsHTTPError,
    SearchResult,
)
from .models import Photo, Video, VideoFile, User

__all__ = [
    "PexelsUnofficial",
    "PexelsError",
    "PexelsAuthError",
    "PexelsHTTPError",
    "SearchResult",
    "Photo",
    "Video",
    "VideoFile",
    "User",
]

__version__ = "0.1.0"
