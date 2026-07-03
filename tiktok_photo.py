"""
TikTok downloader via tikwm.com API.
Handles both photo slideshows and regular videos — bypasses TikTok IP blocks.
"""

import logging
import re
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

_PHOTO_RE = re.compile(r"tiktok\.com/@[^/?#\s]+/photo/(\d+)", re.IGNORECASE)
_TIKTOK_RE = re.compile(r"tiktok\.com", re.IGNORECASE)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def is_tiktok_url(url: str) -> bool:
    return bool(_TIKTOK_RE.search(url))


def is_tiktok_photo_url(url: str) -> bool:
    return bool(_PHOTO_RE.search(url))


def resolve_short_url(url: str) -> str:
    with httpx.Client(follow_redirects=True, headers=_HEADERS, timeout=15) as c:
        resp = c.get(url)
    return str(resp.url).split("?")[0]


def fetch_tikwm(url: str) -> dict:
    """Call tikwm.com API and return the data dict."""
    with httpx.Client(follow_redirects=True, headers=_HEADERS, timeout=20) as c:
        resp = c.get(f"https://www.tikwm.com/api/?url={url}&hd=1")
        resp.raise_for_status()
        payload = resp.json()

    if payload.get("code") != 0:
        raise ValueError(f"tikwm API error: {payload.get('msg', 'unknown')}")

    return payload.get("data", {})


def fetch_slideshow(url: str) -> tuple[list[str], str | None]:
    """Return (image_urls, music_url) for a TikTok photo post."""
    data = fetch_tikwm(url)
    image_urls: list[str] = data.get("images") or []
    music_url: str | None = data.get("music") or None

    if not image_urls:
        raise ValueError("tikwm returned no images for this post")

    logger.info("tikwm photos: %d images, music=%s", len(image_urls), bool(music_url))
    return image_urls, music_url


def fetch_video_url(url: str) -> str:
    """Return direct MP4 URL for a TikTok video post."""
    data = fetch_tikwm(url)

    # hdplay = HD without watermark, play = standard
    video_url = data.get("hdplay") or data.get("play") or ""
    if not video_url:
        raise ValueError("tikwm returned no video URL")

    logger.info("tikwm video: hdplay=%s", bool(data.get("hdplay")))
    return video_url


def download_file(url: str, dest: Path) -> None:
    """Stream-download a file to dest."""
    with httpx.Client(follow_redirects=True, headers=_HEADERS, timeout=120) as c:
        with c.stream("GET", url) as resp:
            resp.raise_for_status()
            with dest.open("wb") as fh:
                for chunk in resp.iter_bytes(chunk_size=65536):
                    fh.write(chunk)
