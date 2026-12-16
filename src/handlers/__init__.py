import asyncio
import json
import logging
import os
import shutil
import time
import uuid
from pathlib import Path

import httpx
from telegram.error import RetryAfter

from src.media.photo import is_raw_photo
from src.media.workpool import run as run_in_pool
from src.ui import MediaConfig

logger = logging.getLogger(__name__)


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

    def to_dict(self):
        return {
            "state": self.state,
            "data": self.data.to_dict() if self.data else None,
            "extra": self.extra,
        }

    @classmethod
    def from_dict(cls, values):
        data = MediaConfig.from_dict(values["data"]) if values.get("data") else None
        return cls(values.get("state", FsmState.IDLE), data, values.get("extra") or {})


class ProcessingTracker:
    """Per-user job locks that cannot outlive the job that created them.

    Every job gets its own token. A late ``finish`` from an older job cannot
    release a newer job for the same user because the token no longer matches.
    An entry that somehow survives its worker (a hung upload, an interrupted
    task) stops blocking the user after ``stale_after`` seconds.
    """

    stale_after = 3600.0

    def __init__(self):
        self._jobs = {}

    def begin(self, user_id, label="job", now=None):
        now = time.monotonic() if now is None else now
        current = self._jobs.get(user_id)
        if current is not None:
            age = now - current["started"]
            if age < self.stale_after:
                return None
            logger.warning(
                "dropping stale processing lock: user=%s label=%s age=%.0fs",
                user_id, current["label"], age,
            )
        token = uuid.uuid4().hex
        self._jobs[user_id] = {
            "token": token,
            "label": label,
            "started": now,
        }
        return token

    def finish(self, user_id, token):
        current = self._jobs.get(user_id)
        if current is not None and current["token"] == token:
            del self._jobs[user_id]

    def active(self, user_id, now=None):
        current = self._jobs.get(user_id)
        if current is None:
            return None
        now = time.monotonic() if now is None else now
        age = now - current["started"]
        if age >= self.stale_after:
            return None
        return {**current, "age": age}

    def __len__(self):
        return len(self._jobs)


class AppState:
    def __init__(self, db, bot, bot_username, bot_id=0):
        self.db = db
        self.bot = bot
        self.bot_username = bot_username
        self.bot_id = bot_id
        self.fsm = {}
        self.processing = ProcessingTracker()
        self.last_results = {}
        self.recent_callbacks = {}
        self.fsm_path = Path(getattr(db, "path", "data/users.db")).with_name("fsm.json")

    def duplicate_callback(self, user_id, data, window=1.0):
        """Return True for a repeated tap of the same button.

        Telegram clients do not retry callbacks, but people do tap twice when
        the first answer is slow. Ignoring the second tap is better than
        answering it with a misleading "already processing" message.
        """
        now = time.monotonic()
        key = (user_id, data)
        previous = self.recent_callbacks.get(key)
        self.recent_callbacks[key] = now
        if len(self.recent_callbacks) > 512:
            cutoff = now - 60.0
            self.recent_callbacks = {
                item: stamp
                for item, stamp in self.recent_callbacks.items()
                if stamp >= cutoff
            }
        return previous is not None and now - previous < window

    def load_fsm(self):
        try:
            raw = json.loads(self.fsm_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            logger.warning("could not load fsm state: %s", exc)
            return

        restored = 0
        for user_id, values in raw.items():
            try:
                entry = FsmData.from_dict(values)
            except (KeyError, TypeError, ValueError) as exc:
                logger.warning("skipping fsm entry %s: %s", user_id, exc)
                continue
            if entry.state == FsmState.IDLE or entry.data is None:
                continue
            if entry.data.file_path and not Path(entry.data.file_path).is_file():
                continue
            self.fsm[int(user_id)] = entry
            restored += 1
        if restored:
            logger.info("restored %d open config sessions", restored)

    def save_fsm(self):
        payload = {
            str(user_id): entry.to_dict()
            for user_id, entry in self.fsm.items()
            if entry.data is not None and entry.state != FsmState.IDLE
        }
        self.fsm_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.fsm_path.with_suffix(".tmp")
        try:
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False), encoding="utf-8"
            )
            os.replace(temporary, self.fsm_path)
        except OSError as exc:
            logger.warning("could not save fsm state: %s", exc)


def is_group(msg):
    chat = msg.chat
    return chat.type in ("group", "supergroup")


async def fetch_file_to(bot, tg_file, file_id, dst_path):
    path = getattr(tg_file, "file_path", None)
    if path:
        source = Path(path)
        if source.is_absolute() and source.is_file():
            # Copy in a worker: a large download on the shared
            # filesystem blocks the event loop if done inline.
            await run_in_pool(shutil.copy2, source, dst_path)
            return
    file = tg_file if tg_file is not None else await bot.get_file(file_id)
    # The local Bot API server may still be fetching a large file from
    # Telegram when the download starts and answers only once its copy is
    # ready, so stream it directly with a long per-chunk timeout instead of
    # the request object's short timeouts. Retry: a retry hits the copy the
    # local server has just cached.
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            api_url = os.environ.get("BOT_API_URL", "").strip().rstrip("/")
            token = getattr(bot, "token", None) or getattr(bot, "_token", None)
            remote_path = getattr(file, "file_path", None)
            if api_url and token and remote_path:
                url = f"{api_url}/file/bot{token}/{remote_path}"
                timeout = httpx.Timeout(connect=10.0, read=600.0, write=10.0, pool=10.0)
                async with httpx.AsyncClient(timeout=timeout) as client:
                    async with client.stream("GET", url) as resp:
                        resp.raise_for_status()
                        with open(dst_path, "wb") as fh:
                            async for chunk in resp.aiter_bytes(262144):
                                fh.write(chunk)
            else:
                await file.download_to_drive(dst_path)
            return
        except Exception as e:
            last_exc = e
            if attempt < 2:
                logger.warning("download attempt %d failed: %s", attempt + 1, e)
    assert last_exc is not None
    raise last_exc


def _is_control(ch):
    return ord(ch) < 32 or 0x7F <= ord(ch) <= 0x9F


def brief_error(err, max_chars):
    one_line = "".join(" " if _is_control(c) else c for c in err)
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
    for attempt in range(max_retries):
        try:
            return await coro_func()
        except RetryAfter as exc:
            wait = exc.retry_after
            if hasattr(wait, "total_seconds"):
                wait = wait.total_seconds()
            delay = max(1, int(wait))
            logger.warning(
                "flood wait %ds (attempt %d/%d)", delay, attempt + 1, max_retries
            )
            await asyncio.sleep(delay + 0.5)
    return await coro_func()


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
