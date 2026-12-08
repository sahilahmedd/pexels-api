"""
Offline verification: feed real captured /api/v3 responses through the models.

These fixtures are trimmed copies of actual responses captured from
pexels.com's frontend traffic during reverse engineering, so this proves the
parsing layer matches the live schema without needing the (user-supplied,
rotating) Secret-Key.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pexels_unofficial.models import Photo, Video  # noqa: E402

PHOTO_ITEM = {
    "id": "32162196",
    "type": "photo",
    "attributes": {
        "id": 32162196,
        "slug": "tranquil-stream-in-manzanares-el-real",
        "description": "A serene stream flowing through lush greenery...",
        "width": 2259,
        "height": 4016,
        "title": "Tranquil Stream in Manzanares el Real",
        "aspect_ratio": 0.5625,
        "user": {
            "id": 716702230,
            "first_name": "Osviel",
            "last_name": "Rodriguez Valdés",
            "slug": "osviel91",
            "username": "osviel91",
            "location": "Madrid, España",
            "avatar": {"medium": "https://images.pexels.com/users/avatars/716702230/x-256.jpeg"},
        },
        "tags": [{"name": "Calm", "search_term": "calm"}, {"name": "Creek", "search_term": "creek"}],
        "main_color": [65, 68, 49],
        "image": {
            "small": "https://images.pexels.com/photos/32162196/pexels-photo-32162196.jpeg?h=130",
            "medium": "https://images.pexels.com/photos/32162196/pexels-photo-32162196.jpeg?w=750",
            "large": "https://images.pexels.com/photos/32162196/pexels-photo-32162196.jpeg?w=1440",
            "download": "https://www.pexels.com/photo/32162196/download/",
            "download_link": "https://images.pexels.com/photos/32162196/pexels-photo-32162196.jpeg?dl=x.jpg",
        },
        "alt": "A serene stream flowing through lush greenery...",
        "colors": ["#100e0a", "#575247", "#7f7f74", "#b5bcc4"],
    },
}

VIDEO_ITEM = {
    "id": "30548481",
    "type": "video",
    "attributes": {
        "id": 30548481,
        "slug": "aerial-view-of-turbulent-ocean-waves-crashing",
        "title": "Aerial View of Turbulent Ocean Waves Crashing",
        "width": 1080,
        "height": 1920,
        "aspect_ratio": 0.5625,
        "duration": 20,
        "fps": 60.0,
        "user": {"id": 1550128219, "first_name": "Artem", "last_name": "Stoliar", "slug": "artem-stoliar-1550128219"},
        "tags": [{"name": "Ocean", "search_term": "ocean"}],
        "video": {
            "preview_src": "https://videos.pexels.com/video-files/30548481/13086044_360_640_60fps.mp4",
            "thumbnail": {"large": "https://images.pexels.com/videos/30548481/oceanscape-30548481.jpeg?w=1440"},
            "video_files": [
                {"file_type": "video/mp4", "width": 360, "height": 640, "fps": 60.0,
                 "link": "https://videos.pexels.com/video-files/30548481/13086044_360_640_60fps.mp4",
                 "download_link": "https://www.pexels.com/download/video/30548481/?h=640&w=360"},
                {"file_type": "video/mp4", "width": 1080, "height": 1920, "fps": 60.0,
                 "link": "https://videos.pexels.com/video-files/30548481/13086047_1080_1920_60fps.mp4",
                 "download_link": "https://www.pexels.com/download/video/30548481/?h=1920&w=1080"},
                {"file_type": "video/mp4", "width": 720, "height": 1280, "fps": 60.0,
                 "link": "https://videos.pexels.com/video-files/30548481/13086046_720_1280_60fps.mp4",
                 "download_link": "https://www.pexels.com/download/video/30548481/?h=1280&w=720"},
            ],
        },
    },
}


def test_photo():
    p = Photo.from_item(PHOTO_ITEM)
    assert p.id == 32162196
    assert p.title == "Tranquil Stream in Manzanares el Real"
    assert p.width == 2259 and p.height == 4016
    assert p.avg_color == "#414431"
    assert p.photographer.name == "Osviel Rodriguez Valdés"
    assert p.photographer.profile_url == "https://www.pexels.com/@osviel91/"
    assert p.large.endswith("w=1440")
    assert p.download_link.endswith("dl=x.jpg")
    assert "Calm" in p.tags and "Creek" in p.tags
    assert p.page_url == "https://www.pexels.com/photo/tranquil-stream-in-manzanares-el-real-32162196/"
    print("photo OK:", p.page_url)


def test_video():
    v = Video.from_item(VIDEO_ITEM)
    assert v.id == 30548481
    assert v.duration == 20 and v.fps == 60.0
    assert v.user.name == "Artem Stoliar"
    assert len(v.files) == 3
    best = v.best_file()
    assert best.width == 1080 and best.height == 1920  # highest pixels
    capped = v.file_at_most(1280)
    assert capped.height == 1280  # largest <= 1280
    assert v.page_url.endswith("-30548481/")
    print("video OK:", best.width, "x", best.height, "->", best.link)


if __name__ == "__main__":
    test_photo()
    test_video()
    print("\nAll parsing checks passed.")
