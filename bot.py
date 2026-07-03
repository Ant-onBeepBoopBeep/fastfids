import asyncio
import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from telegram import Update, InlineQueryResultVideo, InputMediaPhoto
from telegram.constants import ChatAction, ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    InlineQueryHandler,
    ContextTypes,
    filters,
)

from downloader import VideoDownloader, DownloadResult, extract_url, is_supported_url
from file_server import FileServer

load_dotenv()

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
SERVER_URL = os.getenv("SERVER_URL", "").rstrip("/")
SERVER_PORT = int(os.getenv("SERVER_PORT", "8080"))

TEMP_DIR = Path("temp_videos")
TEMP_DIR.mkdir(exist_ok=True)

downloader = VideoDownloader(temp_dir=TEMP_DIR)

CAPTION = "@fastvidsbot"


# --------------------------------------------------------------------------- #
# Handlers                                                                     #
# --------------------------------------------------------------------------- #

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "Привет! Отправь ссылку из TikTok или YouTube Shorts — "
        "скачаю в оригинальном качестве.\n\n"
        "В любом чате можно вызвать через @fastvidsbot."
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text or ""
    url = extract_url(text)
    if not url or not is_supported_url(url):
        return

    await update.message.chat.send_action(ChatAction.UPLOAD_VIDEO)

    result: DownloadResult | None = None
    try:
        result = await asyncio.get_event_loop().run_in_executor(
            None, downloader.download, url
        )

        if result.media_type == "photos":
            await _send_photos(update, result, url)
        else:
            await _send_video(update, result)

    except Exception as e:
        logger.error("Download failed for %s: %s", url, e)
        await update.message.reply_text(
            "Не удалось скачать. Проверь ссылку или попробуй позже."
        )
    finally:
        if result:
            result.cleanup()


async def _send_photos(
    update: Update, result: DownloadResult, original_url: str
) -> None:
    paths = result.photo_paths
    files = [open(p, "rb") for p in paths]
    try:
        media = []
        for i, fh in enumerate(files):
            if i == 0:
                cap = f'{CAPTION}\n<a href="{original_url}">Original</a>'
                pm = ParseMode.HTML
            else:
                cap = None
                pm = None
            media.append(InputMediaPhoto(media=fh, caption=cap, parse_mode=pm))

        await update.message.reply_media_group(
            media=media,
            write_timeout=60,
            read_timeout=60,
        )
    finally:
        for fh in files:
            fh.close()


async def _send_video(update: Update, result: DownloadResult) -> None:
    with open(result.video_path, "rb") as fh:
        await update.message.reply_video(
            video=fh,
            caption=CAPTION,
            duration=result.duration,
            width=result.width,
            height=result.height,
            supports_streaming=True,
            write_timeout=180,
            read_timeout=60,
        )


async def handle_inline(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.inline_query.query.strip()
    if not query:
        return

    url = extract_url(query)
    if not url or not is_supported_url(url):
        return

    if not SERVER_URL:
        await update.inline_query.answer(
            results=[],
            switch_pm_text="Отправь ссылку в личку — скачаю без потери качества",
            switch_pm_parameter="from_inline",
            cache_time=0,
        )
        return

    result: DownloadResult | None = None
    try:
        result = await asyncio.get_event_loop().run_in_executor(
            None, downloader.download, url
        )

        video_ext = Path(result.video_path).suffix.lstrip(".")
        video_url = f"{SERVER_URL}/video/{result.uid}.{video_ext}"
        thumb_url = video_url

        inline_result = InlineQueryResultVideo(
            id=result.uid,
            video_url=video_url,
            mime_type="video/mp4",
            thumbnail_url=thumb_url,
            title="Видео",
            caption=CAPTION,
            video_duration=result.duration,
            video_width=result.width,
            video_height=result.height,
        )

        await update.inline_query.answer(results=[inline_result], cache_time=0)
        asyncio.get_event_loop().call_later(600, result.cleanup)
        result = None

    except Exception as e:
        logger.error("Inline failed for %s: %s", url, e)
        await update.inline_query.answer(
            results=[],
            switch_pm_text="Ошибка — попробуй в личке",
            switch_pm_parameter="inline_error",
            cache_time=0,
        )
    finally:
        if result:
            result.cleanup()


async def handle_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.error("Unhandled exception", exc_info=context.error)


# --------------------------------------------------------------------------- #
# Entry point                                                                  #
# --------------------------------------------------------------------------- #

async def run() -> None:
    if not BOT_TOKEN:
        raise ValueError("BOT_TOKEN не задан в .env")

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .connect_timeout(30)
        .read_timeout(120)
        .write_timeout(180)
        .build()
    )

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_handler(InlineQueryHandler(handle_inline))
    app.add_error_handler(handle_error)

    file_server: FileServer | None = None
    if SERVER_URL:
        file_server = FileServer(temp_dir=TEMP_DIR, port=SERVER_PORT)
        await file_server.start()
        logger.info("Inline mode ON — public URL: %s", SERVER_URL)
    else:
        logger.info("SERVER_URL not set — inline redirects to DM")

    async with app:
        await app.start()
        await app.updater.start_polling(allowed_updates=Update.ALL_TYPES)
        logger.info("Bot started")

        stop_event = asyncio.Event()
        loop = asyncio.get_event_loop()
        for sig_name in ("SIGINT", "SIGTERM"):
            try:
                import signal
                loop.add_signal_handler(getattr(signal, sig_name), stop_event.set)
            except (NotImplementedError, AttributeError):
                pass

        try:
            await stop_event.wait()
        except (KeyboardInterrupt, SystemExit):
            pass
        finally:
            await app.updater.stop()
            await app.stop()
            if file_server:
                await file_server.stop()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
