# TG Video Bot

Telegram-бот для скачивания видео из TikTok, Instagram Reels и YouTube Shorts в оригинальном качестве.

## Требования

- Python 3.11+
- FFmpeg (обязательно — нужен для слияния видео и аудио без перекодирования)

## Установка FFmpeg

**Windows:**
```
winget install ffmpeg
```
или скачать с https://ffmpeg.org/download.html и добавить в PATH.

**Ubuntu/Debian:**
```
sudo apt install ffmpeg
```

## Установка и запуск

```bash
# 1. Клонируй репозиторий / перейди в папку
cd tg_video_bot

# 2. Создай виртуальное окружение
python -m venv venv
venv\Scripts\activate      # Windows
# source venv/bin/activate  # Linux/Mac

# 3. Установи зависимости
pip install -r requirements.txt

# 4. Настрой токен
copy .env.example .env
# Открой .env и вставь токен от @BotFather

# 5. Запусти бота
python bot.py
```

## Включение Inline Mode

1. Открой @BotFather → /mybots → выбери своего бота
2. Bot Settings → Inline Mode → Turn On
3. Теперь в любом чате пиши `@имя_бота <ссылка>` — бот предложит перейти в личку для скачивания

## Ограничения

- Telegram Bot API принимает файлы до **50 МБ**. Для более тяжёлых видео бот автоматически выберет лучшее доступное качество в пределах лимита.
- Если нужно снять лимит — разверни бот с [Local Bot API Server](https://github.com/tdlib/telegram-bot-api) (поднимает лимит до 2 ГБ).
