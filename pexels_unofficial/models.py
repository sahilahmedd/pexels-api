"""Typed wrappers over the raw `attributes` objects the Pexels v3 API returns.

Every model keeps the full decoded payload on `.raw`, so anything not surfaced
as an attribute is still reachable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


def _rgb_to_hex(rgb: Any) -> Optional[str]:
    if isinstance(rgb, (list, tuple)) and len(rgb) == 3:
        try:
            return "#%02x%02x%02x" % tuple(int(c) for c in rgb)
        except (ValueError, TypeError):
            return None
    return None


@dataclass
class User:
    id: Optional[int]
    name: str
    slug: Optional[str]
    username: Optional[str]
    location: Optional[str]
    avatar_medium: Optional[str]
    raw: dict = field(default_factory=dict, repr=False)

    @classmethod
    def from_attrs(cls, u: dict) -> "User":
        u = u or {}
        first = (u.get("first_name") or "").strip()
        last = (u.get("last_name") or "").strip()
        name = " ".join(p for p in (first, last) if p) or (u.get("username") or "Unknown")
        avatar = (u.get("avatar") or {}).get("medium")
        return cls(
            id=u.get("id"),
            name=name,
            slug=u.get("slug"),
            username=u.get("username"),
            location=u.get("location") or None,
            avatar_medium=avatar,
            raw=u,
        )

    @property
    def profile_url(self) -> Optional[str]:
        return f"https://www.pexels.com/@{self.slug}/" if self.slug else None


@dataclass
class Photo:
    id: int
    title: str
    slug: Optional[str]
    description: Optional[str]
    width: int
    height: int
    aspect_ratio: Optional[float]
    avg_color: Optional[str]
    palette: list = field(default_factory=list)
    photographer: Optional[User] = None
    # direct image CDN urls
    small: Optional[str] = None
    medium: Optional[str] = None
    large: Optional[str] = None
    download_link: Optional[str] = None
    alt: Optional[str] = None
    tags: list = field(default_factory=list)
    raw: dict = field(default_factory=dict, repr=False)

    @classmethod
    def from_item(cls, item: dict) -> "Photo":
        a = item.get("attributes", item) or {}
        img = a.get("image") or {}
        return cls(
            id=int(a.get("id") or item.get("id")),
            title=a.get("title") or "",
            slug=a.get("slug"),
            description=a.get("description"),
            width=a.get("width") or 0,
            height=a.get("height") or 0,
            aspect_ratio=a.get("aspect_ratio"),
            avg_color=_rgb_to_hex(a.get("main_color")),
            palette=a.get("colors") or [],
            photographer=User.from_attrs(a.get("user") or {}),
            small=img.get("small"),
            medium=img.get("medium"),
            large=img.get("large"),
            download_link=img.get("download_link") or img.get("download"),
            alt=a.get("alt"),
            tags=[t.get("name") for t in (a.get("tags") or []) if t.get("name")],
            raw=a,
        )

    @property
    def page_url(self) -> str:
        if self.slug:
            return f"https://www.pexels.com/photo/{self.slug}-{self.id}/"
        return f"https://www.pexels.com/photo/{self.id}/"


@dataclass
class VideoFile:
    width: Optional[int]
    height: Optional[int]
    fps: Optional[float]
    quality: Optional[str]
    link: str
    download_link: Optional[str]
    file_type: Optional[str] = None

    @classmethod
    def from_dict(cls, d: dict) -> "VideoFile":
        return cls(
            width=d.get("width"),
            height=d.get("height"),
            fps=d.get("fps"),
            quality=d.get("quality"),
            link=d.get("link"),
            download_link=d.get("download_link"),
            file_type=d.get("file_type"),
        )

    @property
    def pixels(self) -> int:
        return (self.width or 0) * (self.height or 0)


@dataclass
class Video:
    id: int
    title: str
    slug: Optional[str]
    description: Optional[str]
    width: int
    height: int
    duration: Optional[int]
    fps: Optional[float]
    aspect_ratio: Optional[float]
    user: Optional[User] = None
    thumbnail_large: Optional[str] = None
    preview_src: Optional[str] = None
    files: list = field(default_factory=list)  # list[VideoFile]
    tags: list = field(default_factory=list)
    raw: dict = field(default_factory=dict, repr=False)

    @classmethod
    def from_item(cls, item: dict) -> "Video":
        a = item.get("attributes", item) or {}
        v = a.get("video") or {}
        thumb = v.get("thumbnail") or {}
        files = [VideoFile.from_dict(f) for f in (v.get("video_files") or [])]
        return cls(
            id=int(a.get("id") or item.get("id")),
            title=a.get("title") or "",
            slug=a.get("slug"),
            description=a.get("description"),
            width=a.get("width") or 0,
            height=a.get("height") or 0,
            duration=a.get("duration"),
            fps=a.get("fps"),
            aspect_ratio=a.get("aspect_ratio"),
            user=User.from_attrs(a.get("user") or {}),
            thumbnail_large=thumb.get("large"),
            preview_src=v.get("preview_src"),
            files=files,
            tags=[t.get("name") for t in (a.get("tags") or []) if t.get("name")],
            raw=a,
        )

    @property
    def page_url(self) -> str:
        if self.slug:
            return f"https://www.pexels.com/video/{self.slug}-{self.id}/"
        return f"https://www.pexels.com/video/{self.id}/"

    def best_file(self) -> Optional[VideoFile]:
        """Highest-resolution rendition."""
        return max(self.files, key=lambda f: f.pixels, default=None)

    def file_at_most(self, max_height: int) -> Optional[VideoFile]:
        """Largest rendition whose height does not exceed `max_height`."""
        candidates = [f for f in self.files if (f.height or 0) <= max_height]
        return max(candidates, key=lambda f: f.pixels, default=None) or self.best_file()
