import logging
from pathlib import Path

from telegram import InputFile

from src import config, media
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
from src.ui import config_keyboard, config_text, MediaConfig

logger = logging.getLogger(__name__)


async def handle_media(state, msg):
    user_id = msg.from_user.id if msg.from_user else 0
    lang = state.db.get_lang(user_id)

    detected = detect_media(msg)
    if detected is None:
        return
    media_type, file_id, original_name = detected

    out_name = config.safe_name(original_name, media_type)
    src_suffix = config.src_suffix(original_name, media_type)

    import uuid

    req_dir_id = uuid.uuid4().hex
    req_dir_path = TEMP_DIR / req_dir_id
    req_dir_path.mkdir(parents=True, exist_ok=True)

    try:
        tg_file = await state.bot.get_file(file_id)
    except Exception as e:
        full = f"get_file({file_id}): {e}"
        logger.error("download failed: %s", full)
        reason = brief_error(full, 200)

        async def send():
            return await state.bot.send_message(
                msg.chat.id,
                t_fmt("error_download_failed_reason", lang, [("reason", reason)]),
                message_thread_id=msg.message_thread_id,
            )

        await retry_send(send)
        return

    if tg_file.file_size and tg_file.file_size > MAX_INPUT_BYTES:
        limit_mb = MAX_INPUT_BYTES // 1024 // 1024
        size_mb = tg_file.file_size // 1024 // 1024

        async def send():
            return await state.bot.send_message(
                msg.chat.id,
                t_fmt(
                    "error_file_too_big",
                    lang,
                    [("size", str(size_mb)), ("limit", str(limit_mb))],
                ),
                message_thread_id=msg.message_thread_id,
            )

        await retry_send(send)
        return

    src_path = req_dir_path / f"source{src_suffix}"
    try:
        await fetch_file_to(state.bot, tg_file.file_path, src_path)
    except Exception as e:
        logger.error("download failed: %s", e)
        reason = brief_error(str(e), 200)

        async def send():
            return await state.bot.send_message(
                msg.chat.id,
                t_fmt("error_download_failed_reason", lang, [("reason", reason)]),
                message_thread_id=msg.message_thread_id,
            )

        await retry_send(send)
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

    sent = await retry_send(send)
    data.config_chat_id = sent.chat.id
    data.config_msg_id = sent.message_id

    logger.info(
        "handle_media: storing fsm for user=%d chat=%d msg=%d",
        user_id, sent.chat.id, sent.message_id,
    )
    state.fsm[user_id] = FsmData(state=FsmState.CONFIG, data=data)


async def handle_process(state, user_id, msg):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CONFIG:
        return
    data = fsm_entry.data

    if data.config_chat_id and data.config_msg_id:
        try:
            await state.bot.edit_message_reply_markup(
                data.config_chat_id, data.config_msg_id
            )
        except Exception:
            pass

    lang = data.lang
    file_path = Path(data.file_path)
    req_dir = Path(data.req_dir)
    media_type = data.media_type
    out_name = data.out_name

    state.fsm[user_id] = FsmData(state=FsmState.IDLE)

    if msg is None:
        return

    if not file_path.exists():
        async def send():
            return await state.bot.send_message(
                msg.chat.id, t("error_file_not_found", lang),
                message_thread_id=msg.message_thread_id,
            )
        await retry_send(send)
        return

    async def send():
        return await state.bot.send_message(
            msg.chat.id, t("processing", lang), message_thread_id=msg.message_thread_id
        )
    await retry_send(send)

    import asyncio

    data_clone = data
    media_type_str = media_type
    req_dir_clone = req_dir

    async def process_task():
        out = req_dir_clone / "result"
        if media_type_str == "photo":
            await media.process_photo(file_path, data_clone, out.with_suffix(".jpg"))
            return out.with_suffix(".jpg")
        elif media_type_str == "audio":
            await media.process_audio(file_path, data_clone, out.with_suffix(".mp3"))
            return out.with_suffix(".mp3")
        elif media_type_str == "voice":
            await media.process_audio(file_path, data_clone, out.with_suffix(".ogg"))
            return out.with_suffix(".ogg")
        elif media_type_str in ("video", "video_note"):
            is_vn = media_type_str == "video_note"
            await media.process_video(file_path, data_clone, is_vn, out.with_suffix(".mp4"))
            return out.with_suffix(".mp4")
        else:
            raise RuntimeError("unknown media type")

    try:
        result_path = await asyncio.create_task(process_task())
    except Exception as e:
        logger.error("processing failed: %s", e)
        reason = brief_error(str(e), 300)

        async def send():
            return await state.bot.send_message(
                msg.chat.id,
                t_fmt("error_processing_reason", lang, [("reason", reason)]),
                message_thread_id=msg.message_thread_id,
            )
        await retry_send(send)
        return

    if not result_path.exists():
        async def send():
            return await state.bot.send_message(
                msg.chat.id,
                t_fmt("error_processing_reason", lang, [("reason", "no output file")]),
                message_thread_id=msg.message_thread_id,
            )
        await retry_send(send)
        return

    size = result_path.stat().st_size if result_path.exists() else 0
    if size > MAX_OUTPUT_BYTES:
        limit_mb = MAX_OUTPUT_BYTES // 1024 // 1024
        size_mb = size // 1024 // 1024

        async def send():
            return await state.bot.send_message(
                msg.chat.id,
                t_fmt(
                    "error_output_too_big",
                    lang,
                    [("size", str(size_mb)), ("limit", str(limit_mb))],
                ),
                message_thread_id=msg.message_thread_id,
            )
        await retry_send(send)
        return

    caption = t_fmt("caption", lang, [("level", str(data.level))])

    async def send():
        f = open(result_path, "rb")
        try:
            if media_type == "photo":
                return await state.bot.send_photo(msg.chat.id, f, caption=caption, message_thread_id=msg.message_thread_id)
            elif media_type == "video":
                return await state.bot.send_video(msg.chat.id, f, caption=caption, message_thread_id=msg.message_thread_id)
            elif media_type == "video_note":
                await state.bot.send_video_note(msg.chat.id, f, message_thread_id=msg.message_thread_id)
                return await state.bot.send_message(msg.chat.id, caption, message_thread_id=msg.message_thread_id)
            elif media_type == "audio":
                return await state.bot.send_audio(msg.chat.id, f, caption=caption, message_thread_id=msg.message_thread_id)
            elif media_type == "voice":
                return await state.bot.send_voice(msg.chat.id, f, caption=caption, message_thread_id=msg.message_thread_id)
        finally:
            f.close()

    await retry_send(send)

    import shutil
    shutil.rmtree(req_dir, ignore_errors=True)


async def handle_preset(state, user_id, msg, preset_name):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CONFIG:
        return
    data = fsm_entry.data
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
    req_dir = Path(data.req_dir)

    if not file_path.exists():
        async def send():
            return await state.bot.send_message(
                msg.chat.id, t("error_file_not_found", lang),
                message_thread_id=msg.message_thread_id,
            )
        await retry_send(send)
        return

    if preset_name == "dumbphone":
        if data.media_type == "photo":
            out_name, ext, proc_name, send_tmpl, caption_tmpl = (
                "dumb.jpg", ".jpg", "dumbphone_photo", "{stem}.jpg",
                "\U0001f4f1 {mt} - dumbphone optimized",
            )
        elif data.media_type in ("video", "video_note"):
            out_name, ext, proc_name, send_tmpl, caption_tmpl = (
                "dumb.3gp", ".3gp", "dumbphone_video", "{stem}.3gp",
                "\U0001f4f1 {mt} - dumbphone optimized",
            )
        elif data.media_type in ("audio", "voice"):
            out_name, ext, proc_name, send_tmpl, caption_tmpl = (
                "dumb.aac", ".aac", "dumbphone_audio", "{stem}.aac",
                "\U0001f4f1 {mt} - dumbphone optimized",
            )
        else:
            raise RuntimeError("unsupported media type")
    elif preset_name == "lobit":
        if data.media_type == "photo":
            out_name, ext, proc_name, send_tmpl, caption_tmpl = (
                "lobit.jpg", ".jpg", "lobit_photo", "{stem}_lobit.jpg",
                "\U0001f480 {mt} - extreme lobit",
            )
        elif data.media_type in ("video", "video_note"):
            out_name, ext, proc_name, send_tmpl, caption_tmpl = (
                "lobit.avi", ".avi", "lobit_video", "{stem}_lobit.avi",
                "\U0001f480 {mt} - extreme lobit",
            )
        elif data.media_type in ("audio", "voice"):
            out_name, ext, proc_name, send_tmpl, caption_tmpl = (
                "lobit.mp3", ".mp3", "lobit_audio", "{stem}_lobit.mp3",
                "\U0001f480 {mt} - extreme lobit",
            )
        else:
            raise RuntimeError("unsupported media type")
    else:
        raise RuntimeError("unknown preset")

    preset_start_key = f"preset_{preset_name}_start"

    async def send():
        return await state.bot.send_message(
            msg.chat.id, t(preset_start_key, lang), message_thread_id=msg.message_thread_id
        )
    await retry_send(send)

    out_path = req_dir / out_name
    stem = Path(data.out_name).stem if data.out_name else "output"
    send_name = send_tmpl.replace("{stem}", stem)
    caption = caption_tmpl.replace("{mt}", data.media_type)

    import asyncio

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
        else:
            raise RuntimeError("unknown processor")

    try:
        await asyncio.create_task(process_task())
    except Exception as e:
        logger.error("%s processing failed: %s", preset_name, e)
        reason = brief_error(str(e), 300)

        async def send():
            return await state.bot.send_message(
                msg.chat.id,
                t_fmt("error_processing_reason", lang, [("reason", reason)]),
                message_thread_id=msg.message_thread_id,
            )
        await retry_send(send)
        return

    if not out_path.exists():
        async def send():
            return await state.bot.send_message(
                msg.chat.id,
                t_fmt("error_processing_reason", lang, [("reason", "no output file")]),
                message_thread_id=msg.message_thread_id,
            )
        await retry_send(send)
        return

    size = out_path.stat().st_size if out_path.exists() else 0
    if size > MAX_OUTPUT_BYTES:
        limit_mb = MAX_OUTPUT_BYTES // 1024 // 1024
        size_mb = size // 1024 // 1024

        async def send():
            return await state.bot.send_message(
                msg.chat.id,
                t_fmt(
                    "error_output_too_big",
                    lang,
                    [("size", str(size_mb)), ("limit", str(limit_mb))],
                ),
                message_thread_id=msg.message_thread_id,
            )
        await retry_send(send)
        return

    async def send():
        f = open(out_path, "rb")
        try:
            return await state.bot.send_document(
                msg.chat.id, f, caption=caption, message_thread_id=msg.message_thread_id
            )
        finally:
            f.close()

    await retry_send(send)

    import shutil
    shutil.rmtree(req_dir, ignore_errors=True)
