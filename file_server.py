"""
Lightweight aiohttp file server used for Inline Mode.

Telegram InlineQueryResultVideo requires a public HTTPS URL to the video file.
This server exposes temp_dir over HTTP so the bot can pass those URLs to Telegram.
Run it behind nginx/caddy with a TLS certificate on your server.

Routes:
  GET /video/{filename}   — serve a file from TEMP_DIR
  GET /health             — simple health check

Files are automatically deleted after FILE_TTL_SECONDS (default 10 min).
"""

import asyncio
import logging
import time
from pathlib import Path

from aiohttp import web

logger = logging.getLogger(__name__)

# Seconds a file lives before cleanup
FILE_TTL_SECONDS = 600
# How often to run cleanup
CLEANUP_INTERVAL_SECONDS = 120


class FileServer:
    def __init__(self, temp_dir: Path, port: int = 8080) -> None:
        self.temp_dir = temp_dir
        self.port = port
        self._app = web.Application()
        self._app.router.add_get("/video/{filename}", self._handle_video)
        self._app.router.add_get("/health", self._handle_health)
        self._runner: web.AppRunner | None = None
        self._cleanup_task: asyncio.Task | None = None

    # ------------------------------------------------------------------ #
    # Public API                                                           #
    # ------------------------------------------------------------------ #

    async def start(self) -> None:
        self._runner = web.AppRunner(self._app, access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "0.0.0.0", self.port)
        await site.start()
        self._cleanup_task = asyncio.create_task(self._cleanup_loop())
        logger.info("File server listening on :%d", self.port)

    async def stop(self) -> None:
        if self._cleanup_task:
            self._cleanup_task.cancel()
        if self._runner:
            await self._runner.cleanup()

    # ------------------------------------------------------------------ #
    # Handlers                                                             #
    # ------------------------------------------------------------------ #

    async def _handle_video(self, request: web.Request) -> web.Response:
        filename = request.match_info["filename"]
        # Prevent directory traversal
        if "/" in filename or "\\" in filename or ".." in filename:
            raise web.HTTPForbidden()

        filepath = self.temp_dir / filename
        if not filepath.exists():
            raise web.HTTPNotFound()

        return web.FileResponse(
            filepath,
            headers={
                "Content-Disposition": f'inline; filename="{filename}"',
                "Cache-Control": "no-cache",
            },
        )

    async def _handle_health(self, request: web.Request) -> web.Response:
        return web.Response(text="ok")

    # ------------------------------------------------------------------ #
    # Cleanup                                                              #
    # ------------------------------------------------------------------ #

    async def _cleanup_loop(self) -> None:
        while True:
            await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)
            try:
                self._cleanup_old_files()
            except Exception:
                logger.exception("Error during file cleanup")

    def _cleanup_old_files(self) -> None:
        now = time.time()
        for filepath in self.temp_dir.iterdir():
            if not filepath.is_file():
                continue
            age = now - filepath.stat().st_mtime
            if age > FILE_TTL_SECONDS:
                filepath.unlink(missing_ok=True)
                logger.debug("Deleted expired file: %s", filepath.name)
