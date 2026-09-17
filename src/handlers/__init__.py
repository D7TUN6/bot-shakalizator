import logging
from collections import deque
from pathlib import Path

from src.db import Database
from src.effects import HiFiEffect
from src.media.photo import is_raw_photo
from src.ui import MediaConfig

logger = logging.getLogger(__name__)

MSG_CACHE_SIZE = 32


class CachedMessage:
    def __init__(self, message_id=0, name="", text="", time="", thumb_file_id=None, user_id=0):
        self.message_id = message_id
        self.name = name
        self.text = text
        self.time = time
        self.thumb_file_id = thumb_file_id
        self.user_id = user_id


class FsmState:
    IDLE = "idle"
    LANG_SELECT = "lang_select"
    CONFIG = "config"
    WAITING_CUSTOM_LEVEL = "waiting_custom_level"
    CUSTOM = "custom"


class FsmData:
    def __init__(self, state=FsmState.IDLE, data=None, extra=None):
        self.state = state
        self.data = data
        self.extra = extra or {}


class AppState:
    def __init__(self, db, bot, bot_username):
        self.db = db
        self.bot = bot
        self.bot_username = bot_username
        self.fsm = {}
        self.msg_cache = {}


def is_group(msg):
    chat = msg.chat
    return chat.type in ("group", "supergroup")


async def fetch_file_to(bot, tg_file_path, dst_path):
    src = Path(tg_file_path)
    if src.is_absolute() and src.is_file():
        import shutil
        shutil.copy2(src, dst_path)
        return
    file = await bot.get_file(tg_file_path)
    await file.download_to_drive(dst_path)


def brief_error(err, max_chars):
    one_line = "".join(c if not c.iscontrol() else " " for c in err)
    trimmed = one_line.strip()
    if len(trimmed) <= max_chars:
        return trimmed
    return trimmed[:max_chars] + "\u2026"


def has_media(msg):
    if msg.photo:
        return True
    if msg.video:
        return True
    if msg.video_note:
        return True
    if msg.animation:
        return True
    if msg.audio:
        return True
    if msg.voice:
        return True
    if msg.document:
        mime = msg.document.mime_type or ""
        if mime.startswith("video/") or mime.startswith("audio/") or mime.startswith("image/"):
            return True
        if msg.document.file_name and is_raw_photo(Path(msg.document.file_name)):
            return True
    return False


async def retry_send(coro_func, max_retries=3):
    import asyncio
    last_err = None
    for _ in range(max_retries):
        try:
            return await coro_func()
        except Exception as e:
            err_str = str(e)
            if "RetryAfter" in err_str or "429" in err_str:
                import re
                m = re.search(r"retry after (\d+)", err_str, re.IGNORECASE)
                wait = int(m.group(1)) if m else 5
                logger.warning("flood wait %ds", wait)
                await asyncio.sleep(wait + 0.5)
            last_err = e
    raise last_err


def detect_media(msg):
    if msg.photo:
        f = msg.photo[-1]
        return ("photo", f.file_id, "photo.jpg")
    if msg.video:
        return ("video", msg.video.file_id, msg.video.file_name)
    if msg.video_note:
        return ("video_note", msg.video_note.file_id, "video_note.mp4")
    if msg.animation:
        name = msg.animation.file_name or "animation.mp4"
        return ("video", msg.animation.file_id, name)
    if msg.audio:
        return ("audio", msg.audio.file_id, msg.audio.file_name)
    if msg.voice:
        return ("voice", msg.voice.file_id, "voice.ogg")
    if msg.document:
        mime = msg.document.mime_type or ""
        if mime.startswith("video/"):
            return ("video", msg.document.file_id, msg.document.file_name)
        if mime.startswith("audio/"):
            return ("audio", msg.document.file_id, msg.document.file_name)
        if mime.startswith("image/"):
            name = msg.document.file_name or "photo.jpg"
            return ("photo", msg.document.file_id, name)
        if msg.document.file_name and is_raw_photo(Path(msg.document.file_name)):
            return ("photo", msg.document.file_id, msg.document.file_name)
    return None


async def cache_message(state, msg):
    if msg.from_user and msg.from_user.is_bot:
        return
    chat_id = msg.chat.id
    name = msg.from_user.full_name if msg.from_user else "unknown"
    text = msg.text or msg.caption or ""
    time_str = msg.date.strftime("%H:%M") if msg.date else ""
    thumb = None
    if msg.photo:
        thumb = msg.photo[-1].file_id
    elif msg.video and msg.video.thumbnail:
        thumb = msg.video.thumbnail.file_id
    elif msg.video_note and msg.video_note.thumbnail:
        thumb = msg.video_note.thumbnail.file_id
    elif msg.animation and msg.animation.thumbnail:
        thumb = msg.animation.thumbnail.file_id

    user_id = msg.from_user.id if msg.from_user else 0

    cached = CachedMessage(
        message_id=msg.message_id,
        name=name,
        text=text,
        time=time_str,
        thumb_file_id=thumb,
        user_id=user_id,
    )

    if chat_id not in state.msg_cache:
        state.msg_cache[chat_id] = deque(maxlen=MSG_CACHE_SIZE)
    entry = state.msg_cache[chat_id]
    if len(entry) >= MSG_CACHE_SIZE:
        entry.popleft()
    entry.append(cached)
