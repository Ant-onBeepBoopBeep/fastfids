import logging
import re
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import yt_dlp

import tiktok_photo

_FFMPEG = bool(shutil.which("ffmpeg"))

logger = logging.getLogger(__name__)

SUPPORTED_PATTERNS = [
    r"https?://(www\.|vm\.|vt\.)?tiktok\.com/\S+",
    r"https?://(www\.|m\.)?youtube\.com/shorts/\S+",
    r"https?://youtu\.be/\S+",
    r"https?://(www\.|m\.)?youtube\.com/watch\S+",
]

_COMBINED = re.compile("|".join(SUPPORTED_PATTERNS), re.IGNORECASE)


def extract_url(text: str) -> str | None:
    match = _COMBINED.search(text)
    return match.group(0).rstrip(".,)>\"'") if match else None


def is_supported_url(url: str) -> bool:
    return bool(_COMBINED.match(url))


@dataclass
class DownloadResult:
    media_type: str          # "video" | "photos"
    video_path: str | None
    photo_paths: list[str]
    uid: str
    width: int | None = None
    height: int | None = None
    duration: int | None = None
    _cleanup_paths: list[str] = field(default_factory=list, repr=False)

    def cleanup(self) -> None:
        targets = (self.photo_paths or []) + ([self.video_path] if self.video_path else [])
        for p in targets + self._cleanup_paths:
            if p:
                Path(p).unlink(missing_ok=True)


class VideoDownloader:
    def __init__(self, temp_dir: Path) -> None:
        self.temp_dir = temp_dir

    def download(self, url: str) -> DownloadResult:
        uid = uuid.uuid4().hex
        resolved = self._maybe_resolve_short(url)

        # All TikTok content goes through tikwm API (bypasses IP blocks)
        if tiktok_photo.is_tiktok_url(resolved):
            if tiktok_photo.is_tiktok_photo_url(resolved):
                logger.info("TikTok photo: %s", resolved)
                return self._download_tiktok_photos(uid, url)
            else:
                logger.info("TikTok video via tikwm: %s", resolved)
                return self._download_tiktok_video(uid, url)

        # YouTube → yt-dlp (no IP block issues)
        logger.info("YouTube via yt-dlp: %s", url)
        return self._download_youtube(uid, url)

    # ------------------------------------------------------------------ #
    # TikTok photo slideshow                                               #
    # ------------------------------------------------------------------ #

    def _download_tiktok_photos(self, uid: str, url: str) -> DownloadResult:
        image_urls, _music_url = tiktok_photo.fetch_slideshow(url)
        if not image_urls:
            raise RuntimeError("tikwm returned no images")

        photo_paths: list[str] = []
        for i, img_url in enumerate(image_urls[:10]):
            ext = self._guess_ext(img_url, default="jpg")
            dest = self.temp_dir / f"{uid}_img{i:03d}.{ext}"
            try:
                tiktok_photo.download_file(img_url, dest)
                photo_paths.append(str(dest))
                logger.info("Image %d/%d downloaded", i + 1, len(image_urls))
            except Exception as exc:
                logger.warning("Image %d failed: %s", i, exc)

        if not photo_paths:
            raise RuntimeError("All image downloads failed")

        return DownloadResult(
            media_type="photos",
            video_path=None,
            photo_paths=photo_paths,
            uid=uid,
        )

    # ------------------------------------------------------------------ #
    # TikTok video via tikwm                                               #
    # ------------------------------------------------------------------ #

    def _download_tiktok_video(self, uid: str, url: str) -> DownloadResult:
        video_url = tiktok_photo.fetch_video_url(url)
        dest = self.temp_dir / f"{uid}.mp4"
        tiktok_photo.download_file(video_url, dest)

        return DownloadResult(
            media_type="video",
            video_path=str(dest),
            photo_paths=[],
            uid=uid,
        )

    # ------------------------------------------------------------------ #
    # YouTube via yt-dlp                                                   #
    # ------------------------------------------------------------------ #

    def _download_youtube(self, uid: str, url: str) -> DownloadResult:
        out_tpl = str(self.temp_dir / f"{uid}.%(ext)s")

        if _FFMPEG:
            # Best quality: separate video+audio streams merged by FFmpeg
            fmt = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best"
        else:
            # No FFmpeg: pre-merged stream only (max 720p on YouTube)
            fmt = "best[ext=mp4]/best"
            logger.warning("ffmpeg not found — YouTube quality limited to 720p")

        opts = {
            "format": fmt,
            "merge_output_format": "mp4",
            "outtmpl": out_tpl,
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "http_headers": self._ua_headers(),
        }

        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            raw = ydl.prepare_filename(info)

        video_path = self._resolve_video(raw, uid)

        return DownloadResult(
            media_type="video",
            video_path=video_path,
            photo_paths=[],
            uid=uid,
            width=info.get("width"),
            height=info.get("height"),
            duration=info.get("duration"),
        )

    # ------------------------------------------------------------------ #
    # Helpers                                                              #
    # ------------------------------------------------------------------ #

    def _maybe_resolve_short(self, url: str) -> str:
        if re.search(r"(vm|vt)\.tiktok\.com/", url, re.IGNORECASE):
            try:
                return tiktok_photo.resolve_short_url(url)
            except Exception as exc:
                logger.warning("Short URL resolve failed: %s", exc)
        return url

    def _resolve_video(self, raw: str, uid: str) -> str:
        path = Path(raw)
        if path.exists():
            return str(path)
        mp4 = path.with_suffix(".mp4")
        if mp4.exists():
            return str(mp4)
        video_exts = {".mp4", ".mkv", ".webm", ".mov"}
        candidates = [p for p in self.temp_dir.glob(f"{uid}.*") if p.suffix.lower() in video_exts]
        if candidates:
            return str(candidates[0])
        raise FileNotFoundError(f"Video not found (uid={uid})")

    def _guess_ext(self, url: str, default: str) -> str:
        m = re.search(r"\.(jpg|jpeg|png|webp|mp3|m4a|aac)", url, re.IGNORECASE)
        return m.group(1).lower() if m else default

    def _ua_headers(self) -> dict:
        return {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/125.0.0.0 Safari/537.36"
            )
        }
