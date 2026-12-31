import asyncio
import logging
import shutil
import uuid
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src import config, media
from src.codecs import get_codec
from src.config import MAX_INPUT_BYTES, MAX_OUTPUT_BYTES, TEMP_DIR
from src.handlers import (
    brief_error,
    detect_media,
    fetch_file_to,
    retry_send,
    FsmState,
    FsmData,
)
from src.i18n import t, t_fmt
from src.media.workpool import run as run_in_pool
from src.ui import config_keyboard, config_text, MediaConfig

logger = logging.getLogger(__name__)


async def _send_text(state, chat_id, text, thread_id=None):
    async def send():
        return await state.bot.send_message(
            chat_id, text, message_thread_id=thread_id
        )

    return await retry_send(send)


def _caption(data):
    caption = t_fmt("caption", data.lang, [("level", str(data.level))])
    if data.media_type in ("video", "video_note"):
        caption += " · " + get_codec(data.codec)["short"]
    if data.glitch:
        caption += " · 👾"
    if data.chew:
        caption += " · 🗜"
    if getattr(data, "vol5000", False):
        caption += " · 📢"
    if getattr(data, "aac_flanger", False):
        caption += " · 🧪"
    if getattr(data, "dtunizer", False):
        caption += " · 💜"
    if getattr(data, "sstv", False):
        caption += " · 📺"
    if getattr(data, "sstv_arthouse", False):
        caption += " · 🎨"
    return caption


def _result_keyboard(lang, cached):
    rows = []
    if cached.get("orig_path"):
        rows.append([
            InlineKeyboardButton(t("btn_reopen", lang), callback_data="reopen_orig")
        ])
    if cached.get("out_path"):
        rows.append([
            InlineKeyboardButton(t("btn_reshakal", lang), callback_data="reshakal_out")
        ])
    return InlineKeyboardMarkup(rows) if rows else None


def _cache_dest(cache_dir, user_id, kind, path):
    return cache_dir / f"{user_id}_{kind}{path.suffix.lower()}"


def _store_cache(state, user_id, data, result_path, result_media_type):
    cache_dir = config.CACHE_DIR
    source = Path(data.file_path)
    result_path = Path(result_path)
    orig_dst = _cache_dest(cache_dir, user_id, "orig", source)
    out_dst = _cache_dest(cache_dir, user_id, "out", result_path)

    protected = {source.resolve()} if source.is_file() else set()
    for old in cache_dir.glob(f"{user_id}_*"):
        try:
            if old.resolve() in protected:
                continue
            old.unlink()
        except OSError:
            pass

    entry = {
        "orig_path": None,
        "out_path": None,
        "media_type": data.media_type,
        "out_media_type": result_media_type,
        "orig_name": data.out_name or Path(data.file_path).name,
    }

    if source.is_file() and source.stat().st_size <= config.CACHE_MAX_BYTES:
        if source.resolve() == orig_dst.resolve():
            entry["orig_path"] = str(source)
        else:
            shutil.copy2(source, orig_dst)
            entry["orig_path"] = str(orig_dst)

    if result_path.is_file() and result_path.stat().st_size <= config.CACHE_MAX_BYTES:
        if result_path.resolve() == out_dst.resolve():
            entry["out_path"] = str(result_path)
        else:
            shutil.copy2(result_path, out_dst)
            entry["out_path"] = str(out_dst)

    state.last_results[user_id] = entry
    return entry


async def handle_media(state, msg):
    user_id = msg.from_user.id if msg.from_user else 0
    lang = state.db.get_lang(user_id)

    detected = detect_media(msg)
    if detected is None:
        return
    media_type, file_id, original_name = detected

    previous = state.fsm.get(user_id)

    out_name = config.safe_name(original_name, media_type)
    suffix = config.src_suffix(original_name, media_type)

    req_dir_path = TEMP_DIR / uuid.uuid4().hex
    req_dir_path.mkdir(parents=True, exist_ok=True)

    async def cleanup():
        # Deleting a request dir holds the downloaded media; over
        # virtio-fs that blocked the event loop when done inline.
        await run_in_pool(shutil.rmtree, req_dir_path, True)

    tg_file = None
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            tg_file = await state.bot.get_file(file_id)
            break
        except Exception as e:
            last_exc = e
            logger.warning("get_file attempt %d failed: %s", attempt + 1, e)
            if attempt < 2:
                await asyncio.sleep(3 * (attempt + 1))
    if tg_file is None:
        e = last_exc
        full = f"get_file({file_id}): {e}"
        logger.error("download failed: %s", full)
        await _send_text(
            state,
            msg.chat.id,
            t_fmt(
                "error_download_failed_reason",
                lang,
                [("reason", brief_error(full, 200))],
            ),
            msg.message_thread_id,
        )
        await cleanup()
        return

    if tg_file.file_size and tg_file.file_size > MAX_INPUT_BYTES:
        limit_mb = MAX_INPUT_BYTES // 1024 // 1024
        size_mb = tg_file.file_size // 1024 // 1024
        await _send_text(
            state,
            msg.chat.id,
            t_fmt(
                "error_file_too_big",
                lang,
                [("size", str(size_mb)), ("limit", str(limit_mb))],
            ),
            msg.message_thread_id,
        )
        await cleanup()
        return

    src_path = req_dir_path / f"source{suffix}"
    try:
        await fetch_file_to(state.bot, tg_file, file_id, src_path)
    except Exception as e:
        logger.error("download failed: %s", e)
        await _send_text(
            state,
            msg.chat.id,
            t_fmt(
                "error_download_failed_reason",
                lang,
                [("reason", brief_error(str(e), 200))],
            ),
            msg.message_thread_id,
        )
        await cleanup()
        return

    data = MediaConfig(
        str(src_path), media_type, str(req_dir_path), out_name
    )
    data.lang = lang
    data.hifi = state.db.get_hifi_effect(user_id)

    text = config_text(data, lang)
    kb = config_keyboard(data, lang)

    async def send():
        return await state.bot.send_message(
            msg.chat.id, text, reply_markup=kb, message_thread_id=msg.message_thread_id
        )

    try:
        sent = await retry_send(send)
    except Exception:
        await cleanup()
        raise

    data.config_chat_id = sent.chat.id
    data.config_msg_id = sent.message_id

    logger.info(
        "handle_media: storing fsm for user=%d chat=%d msg=%d",
        user_id, sent.chat.id, sent.message_id,
    )
    state.fsm[user_id] = FsmData(state=FsmState.CONFIG, data=data)
    if previous and previous.data and previous.data.req_dir:
        await run_in_pool(shutil.rmtree, previous.data.req_dir, True)


def _log_active_job(user_id, active):
    if active is None:
        logger.warning("rejecting user=%d but no active job was found", user_id)
        return
    logger.info(
        "already processing: user=%d label=%s age=%.1fs",
        user_id, active["label"], active["age"],
    )


def _preset_audio_extension(data, preset_name):
    if preset_name == "dumbphone":
        return "aac"
    if preset_name == "ultra" and (data.media_type == "voice" or getattr(data, "aac_flanger", False)):
        return "ogg"
    return "mp3"


async def handle_process(state, user_id, msg, prepare=None):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CONFIG or fsm_entry.data is None:
        return

    token = state.processing.begin(user_id, "process")
    if token is None:
        _log_active_job(user_id, state.processing.active(user_id))
        if msg is not None:
            await _send_text(
                state,
                msg.chat.id,
                t("already_processing", fsm_entry.data.lang),
                msg.message_thread_id,
            )
        return

    data = fsm_entry.data
    if prepare is not None:
        prepare(data)
    req_dir = Path(data.req_dir) if data.req_dir else None

    try:
        if data.config_chat_id and data.config_msg_id:
            try:
                await state.bot.edit_message_reply_markup(
                    data.config_chat_id, data.config_msg_id
                )
            except Exception:
                pass

        lang = data.lang
        file_path = Path(data.file_path)
        media_type = data.media_type

        state.fsm[user_id] = FsmData(state=FsmState.IDLE)

        if msg is None:
            return

        if not file_path.exists():
            await _send_text(
                state, msg.chat.id, t("error_file_not_found", lang),
                msg.message_thread_id,
            )
            return

        await _send_text(
            state, msg.chat.id, t("processing", lang), msg.message_thread_id
        )

        out = req_dir / "result" if req_dir else file_path.with_name("result")

        async def process_task():
            if media_type == "photo":
                await media.process_photo(file_path, data, out.with_suffix(".jpg"))
                return out.with_suffix(".jpg")
            elif media_type == "audio":
                suffix = ".ogg" if getattr(data, "aac_flanger", False) else ".mp3"
                result = out.with_suffix(suffix)
                await media.process_audio(file_path, data, result)
                return result
            elif media_type == "voice":
                await media.process_audio(file_path, data, out.with_suffix(".ogg"))
                return out.with_suffix(".ogg")
            elif media_type in ("video", "video_note"):
                is_vn = media_type == "video_note"
                suffix = get_codec(data.codec)["ext"]
                result = out.with_suffix(suffix)
                await media.process_video(file_path, data, is_vn, result)
                return result
            else:
                raise RuntimeError("unknown media type")

        try:
            result_path = await process_task()
        except Exception as e:
            logger.exception("processing failed: %s", e)
            await _send_text(
                state,
                msg.chat.id,
                t_fmt(
                    "error_processing_reason",
                    lang,
                    [("reason", brief_error(str(e), 300))],
                ),
                msg.message_thread_id,
            )
            return

        if not result_path.exists():
            await _send_text(
                state,
                msg.chat.id,
                t_fmt(
                    "error_processing_reason",
                    lang,
                    [("reason", "no output file")],
                ),
                msg.message_thread_id,
            )
            return

        size = result_path.stat().st_size
        if size > MAX_OUTPUT_BYTES:
            limit_mb = MAX_OUTPUT_BYTES // 1024 // 1024
            size_mb = size // 1024 // 1024
            await _send_text(
                state,
                msg.chat.id,
                t_fmt(
                    "error_output_too_big",
                    lang,
                    [("size", str(size_mb)), ("limit", str(limit_mb))],
                ),
                msg.message_thread_id,
            )
            return

        caption = _caption(data)
        # Copying original + result into the cache can be hundreds of
        # MB over virtio-fs; keep it off the event loop.
        cached = await run_in_pool(
            _store_cache, state, user_id, data, result_path, media_type
        )
        kb_after = _result_keyboard(lang, cached)
        suffix = result_path.suffix.lower()

        async def send():
            f = open(result_path, "rb")
            try:
                if media_type == "photo":
                    return await state.bot.send_photo(
                        msg.chat.id, f, caption=caption, reply_markup=kb_after,
                        message_thread_id=msg.message_thread_id,
                    )
                elif media_type in ("video", "video_note") and suffix == ".mp4":
                    if media_type == "video_note":
                        await state.bot.send_video_note(
                            msg.chat.id, f, reply_markup=kb_after,
                            message_thread_id=msg.message_thread_id,
                        )
                        return await state.bot.send_message(
                            msg.chat.id, caption, reply_markup=kb_after,
                            message_thread_id=msg.message_thread_id,
                        )
                    return await state.bot.send_video(
                        msg.chat.id, f, caption=caption, reply_markup=kb_after,
                        message_thread_id=msg.message_thread_id,
                    )
                elif media_type in ("video", "video_note"):
                    return await state.bot.send_document(
                        msg.chat.id, f, caption=caption, reply_markup=kb_after,
                        visible_file_name=f"shakal{suffix}",
                        message_thread_id=msg.message_thread_id,
                    )
                elif media_type == "audio":
                    return await state.bot.send_audio(
                        msg.chat.id, f, caption=caption, reply_markup=kb_after,
                        message_thread_id=msg.message_thread_id,
                    )
                elif media_type == "voice":
                    return await state.bot.send_voice(
                        msg.chat.id, f, caption=caption, reply_markup=kb_after,
                        message_thread_id=msg.message_thread_id,
                    )
            finally:
                f.close()

        await retry_send(send)
    finally:
        state.processing.finish(user_id, token)
        if req_dir is not None:
            await run_in_pool(shutil.rmtree, req_dir, True)


async def handle_msvideo_glitch(state, user_id, msg):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CONFIG or fsm_entry.data is None:
        return
    data = fsm_entry.data
    if data.media_type not in ("video", "video_note"):
        return

    def prepare(target):
        target.codec = "msvideo1_mp4"
        target.glitch = True
        target.level = max(target.level, 6)

    await handle_process(state, user_id, msg, prepare=prepare)


async def handle_aac_flanger(state, user_id, msg):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CONFIG or fsm_entry.data is None:
        return
    data = fsm_entry.data
    if data.media_type != "audio":
        return

    def prepare(target):
        target.aac_flanger = True

    await handle_process(state, user_id, msg, prepare=prepare)


async def handle_dtunizer(state, user_id, msg):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CONFIG or fsm_entry.data is None:
        return
    data = fsm_entry.data
    if data.media_type not in ("photo", "video", "video_note"):
        return

    def prepare(target):
        target.dtunizer = True

    await handle_process(state, user_id, msg, prepare=prepare)


async def handle_sstv(state, user_id, msg):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CONFIG or fsm_entry.data is None:
        return
    data = fsm_entry.data
    if data.media_type not in ("photo", "video", "video_note"):
        return

    def prepare(target):
        target.sstv = True
        target.sstv_arthouse = False

    await handle_process(state, user_id, msg, prepare=prepare)


async def handle_sstv_arthouse(state, user_id, msg):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CONFIG or fsm_entry.data is None:
        return
    data = fsm_entry.data
    if data.media_type not in ("photo", "video", "video_note"):
        return

    def prepare(target):
        target.sstv = False
        target.sstv_arthouse = True

    await handle_process(state, user_id, msg, prepare=prepare)


async def handle_reopen(state, user_id, msg, action):
    if msg is None:
        return

    cached = state.last_results.get(user_id)
    if not cached:
        await _send_text(
            state, msg.chat.id, t("error_cache_missing", state.db.get_lang(user_id)),
            msg.message_thread_id,
        )
        return

    key = "orig_path" if action == "reopen_orig" else "out_path"
    source = cached.get(key)
    if not source or not Path(source).is_file():
        await _send_text(
            state, msg.chat.id, t("error_cache_missing", state.db.get_lang(user_id)),
            msg.message_thread_id,
        )
        return

    if state.processing.active(user_id) is not None:
        _log_active_job(user_id, state.processing.active(user_id))
        await _send_text(
            state, msg.chat.id, t("already_processing", state.db.get_lang(user_id)),
            msg.message_thread_id,
        )
        return

    lang = state.db.get_lang(user_id)
    media_type = cached["media_type"] if action == "reopen_orig" else cached["out_media_type"]
    orig_name = cached.get("orig_name") or Path(source).name

    req_dir = TEMP_DIR / uuid.uuid4().hex
    req_dir.mkdir(parents=True, exist_ok=True)

    data = MediaConfig(
        str(source), media_type, str(req_dir), config.safe_name(orig_name, media_type)
    )
    data.lang = lang
    data.hifi = state.db.get_hifi_effect(user_id)

    async def send():
        return await state.bot.send_message(
            msg.chat.id,
            config_text(data, lang),
            reply_markup=config_keyboard(data, lang),
            message_thread_id=msg.message_thread_id,
        )

    try:
        sent = await retry_send(send)
    except Exception:
        await run_in_pool(shutil.rmtree, req_dir, True)
        raise

    data.config_chat_id = sent.chat.id
    data.config_msg_id = sent.message_id
    state.fsm[user_id] = FsmData(state=FsmState.CONFIG, data=data)


async def handle_preset(state, user_id, msg, preset_name):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CONFIG or fsm_entry.data is None:
        return

    token = state.processing.begin(user_id, preset_name)
    if token is None:
        _log_active_job(user_id, state.processing.active(user_id))
        if msg is not None:
            await _send_text(
                state,
                msg.chat.id,
                t("already_processing", fsm_entry.data.lang),
                msg.message_thread_id,
            )
        return

    data = fsm_entry.data
    req_dir = Path(data.req_dir) if data.req_dir else None

    try:
        lang = data.lang
        state.fsm[user_id] = FsmData(state=FsmState.IDLE)

        if msg is None:
            return

        if data.config_chat_id and data.config_msg_id:
            try:
                await state.bot.edit_message_reply_markup(
                    data.config_chat_id, data.config_msg_id
                )
            except Exception:
                pass

        file_path = Path(data.file_path)
        if not file_path.exists():
            await _send_text(
                state, msg.chat.id, t("error_file_not_found", lang),
                msg.message_thread_id,
            )
            return

        if preset_name == "ultra" and data.media_type in ("video", "video_note"):
            video_ext = "mp4"
        else:
            video_ext = "3gp" if preset_name == "dumbphone" else "avi"

        if data.media_type == "photo":
            kind = ("photo", "jpg")
        elif data.media_type in ("video", "video_note"):
            kind = ("video", video_ext)
        elif data.media_type in ("audio", "voice"):
            kind = ("audio", _preset_audio_extension(data, preset_name))
        else:
            raise RuntimeError("unsupported media type")

        if preset_name == "dumbphone":
            proc_name = f"dumbphone_{kind[0]}"
            emoji = "\U0001f4f1"
            label = "dumbphone optimized"
        elif preset_name == "lobit":
            proc_name = f"lobit_{kind[0]}"
            emoji = "\U0001f480"
            label = "extreme lobit"
        elif preset_name == "ultra":
            proc_name = f"process_{kind[0]}"
            emoji = "\U0001f525"
            label = "ultra shakal"
            data.level = 5
            data.crf = 45
            data.qscale = 27
            data.scale_w = 360
            data.scale_h = -2
            data.fps = 10
            data.vbitrate = "100k"
            data.abitrate = "12k"
            data.audio_rate = 8000
        else:
            raise RuntimeError("unknown preset")

        out_name = f"{preset_name}.{kind[1]}"
        preset_start_key = f"preset_{preset_name}_start"
        await _send_text(
            state, msg.chat.id, t(preset_start_key, lang), msg.message_thread_id
        )

        out_path = req_dir / out_name if req_dir else file_path.with_name(out_name)
        caption = f"{emoji} {t(f'media_{data.media_type}', lang)} - {label}"

        async def process_task():
            if proc_name == "dumbphone_photo":
                await media.dumbphone_photo(file_path, out_path, data)
            elif proc_name == "dumbphone_video":
                await media.dumbphone_video(file_path, out_path, data)
            elif proc_name == "dumbphone_audio":
                await media.dumbphone_audio(file_path, out_path, data)
            elif proc_name == "lobit_photo":
                await media.lobit_photo(file_path, out_path, data)
            elif proc_name == "lobit_video":
                await media.lobit_video(file_path, out_path, data)
            elif proc_name == "lobit_audio":
                await media.lobit_audio(file_path, out_path, data)
            elif proc_name == "process_photo":
                await media.process_photo(file_path, data, out_path)
            elif proc_name == "process_video":
                await media.process_video(
                    file_path, data, data.media_type == "video_note", out_path
                )
            elif proc_name == "process_audio":
                await media.process_audio(file_path, data, out_path)
            else:
                raise RuntimeError("unknown processor")

        try:
            await process_task()
        except Exception as e:
            logger.exception("%s processing failed: %s", preset_name, e)
            await _send_text(
                state,
                msg.chat.id,
                t_fmt(
                    "error_processing_reason",
                    lang,
                    [("reason", brief_error(str(e), 300))],
                ),
                msg.message_thread_id,
            )
            return

        if not out_path.exists():
            await _send_text(
                state,
                msg.chat.id,
                t_fmt(
                    "error_processing_reason",
                    lang,
                    [("reason", "no output file")],
                ),
                msg.message_thread_id,
            )
            return

        size = out_path.stat().st_size
        if size > MAX_OUTPUT_BYTES:
            limit_mb = MAX_OUTPUT_BYTES // 1024 // 1024
            size_mb = size // 1024 // 1024
            await _send_text(
                state,
                msg.chat.id,
                t_fmt(
                    "error_output_too_big",
                    lang,
                    [("size", str(size_mb)), ("limit", str(limit_mb))],
                ),
                msg.message_thread_id,
            )
            return

        async def send():
            f = open(out_path, "rb")
            try:
                return await state.bot.send_document(
                    msg.chat.id, f, caption=caption,
                    message_thread_id=msg.message_thread_id,
                )
            finally:
                f.close()

        await retry_send(send)
    finally:
        state.processing.finish(user_id, token)
        if req_dir is not None:
            await run_in_pool(shutil.rmtree, req_dir, True)
