import asyncio
import logging
import os
import signal
import sys
from pathlib import Path

from telegram import Bot, BotCommand, Update
from telegram.request import HTTPXRequest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    from botcommon import FORCE_REPLY, stats_message  # noqa: E402
except ImportError:
    FORCE_REPLY = "мяу!"

    def stats_message(name):
        return f"{name}: host stats unavailable (botcommon.py not found)"

from src.config import BOT_TOKEN, cleanup_cache, cleanup_stale_temp, is_admin, self_check  # noqa: E402
from src.db import Database  # noqa: E402
from src.handlers import AppState, FsmState, detect_media, is_group  # noqa: E402
from src.handlers import config_flow, media_in, process as process_handler, settings as settings_handler  # noqa: E402
from src.handlers import start as start_handler  # noqa: E402
from src.i18n import t  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

MAX_CONCURRENT_UPDATES = max(
    2, int(os.environ.get("SHAKALIZATOR_MAX_CONCURRENT_UPDATES", "8"))
)

COMMANDS = [
    ("start", "start"),
    ("settings", "settings"),
    ("force", "все боты пишут мяу"),
    ("stats", "статистика бота"),
]


def strip_bot_suffix(text, bot_username):
    trimmed = text.strip()
    if not trimmed.startswith("/"):
        return (trimmed, True)
    at_pos = trimmed.find("@")
    if at_pos == -1:
        return (trimmed, True)
    after = trimmed[at_pos + 1:]
    if after.lower() == bot_username.lower() and " " not in after:
        return (trimmed[:at_pos], True)
    return (trimmed, False)


async def handle_message(state, msg):
    text = (msg.text or "").strip()
    user_id = msg.from_user.id if msg.from_user else 0

    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is not None:
        if fsm_entry.state == FsmState.WAITING_CUSTOM_LEVEL:
            await config_flow.handle_waiting_custom_level(state, msg)
            return
        if fsm_entry.state == FsmState.CUSTOM:
            await config_flow.handle_custom_step(state, msg)
            return

    if text.startswith("/"):
        clean_text, is_targeted = strip_bot_suffix(text, state.bot_username)
        if not is_targeted:
            return
        cmd = clean_text.split()[0].lower() if clean_text.split() else ""
        if cmd == "/start":
            await start_handler.handle_start(state, msg)
        elif cmd == "/settings":
            await settings_handler.handle_settings(state, msg)
        elif cmd == "/force":
            await msg.reply_text(FORCE_REPLY)
        elif cmd == "/stats":
            if is_admin(msg.from_user):
                await msg.reply_text(stats_message("shakalizator"))
            else:
                await msg.reply_text(
                    t("stats_admin_only", state.db.get_lang(user_id))
                )
        return

    if detect_media(msg) is not None:
        await media_in.on_media(state, msg)
        return

    if is_group(msg):
        await media_in.on_text_group(state, msg)


async def handle_callback(state, data, user_id, chat_id, msg_id, msg):
    thread_id = msg.message_thread_id if msg else None

    if data == "process":
        await process_handler.handle_process(state, user_id, msg)
    elif data in ("dumbphone", "lobit", "ultra"):
        await process_handler.handle_preset(state, user_id, msg, data)
    elif data == "msvideo_glitch":
        await process_handler.handle_msvideo_glitch(state, user_id, msg)
    elif data == "aacflanger":
        await process_handler.handle_aac_flanger(state, user_id, msg)
    elif data == "dtunizer":
        await process_handler.handle_dtunizer(state, user_id, msg)
    elif data == "sstv":
        await process_handler.handle_sstv(state, user_id, msg)
    elif data == "sstv_arthouse":
        await process_handler.handle_sstv_arthouse(state, user_id, msg)
    elif data in ("reopen_orig", "reshakal_out"):
        await process_handler.handle_reopen(state, user_id, msg, data)
    elif data == "codec_menu":
        await config_flow.handle_codec_menu(state, user_id, chat_id, thread_id)
    elif data.startswith("codec:"):
        await config_flow.handle_codec_set(state, user_id, data[len("codec:"):])
    elif data == "codec_back":
        await config_flow.handle_codec_back(state, user_id)
    elif data.startswith("level:"):
        level_str = data[len("level:"):]
        try:
            await config_flow.handle_level(state, user_id, int(level_str))
        except ValueError:
            pass
    elif data == "more":
        await config_flow.handle_more(state, user_id, chat_id, thread_id)
    elif data in ("toggle_bass", "toggle_dist", "toggle_pix", "toggle_glitch", "toggle_chew", "toggle_vol5000"):
        await config_flow.handle_toggle(state, user_id, data[len("toggle_"):])
    elif data == "custom":
        await config_flow.handle_custom(state, user_id, chat_id, thread_id)
    elif data in ("custom_back", "custom_fwd"):
        direction = "back" if data == "custom_back" else "fwd"
        await config_flow.handle_custom_nav(state, user_id, chat_id, msg_id, direction)
    elif data in ("custom_cancel", "back"):
        await config_flow.handle_back(state, user_id, chat_id, msg_id)
    elif data.startswith("lang:"):
        lang = data[len("lang:"):]
        await start_handler.handle_lang_select(
            state, user_id, chat_id, msg_id, lang, thread_id
        )
    elif data == "settings:lang":
        await settings_handler.handle_settings_lang(state, user_id, chat_id, thread_id)
    elif data.startswith("settings:setlang:"):
        lang = data[len("settings:setlang:"):]
        await settings_handler.handle_settings_set_lang(
            state, user_id, chat_id, msg_id, lang
        )
    elif data == "settings:vpn":
        await settings_handler.handle_settings_vpn(state, user_id, chat_id, msg_id)
    elif data == "settings:hifi":
        await settings_handler.handle_settings_hifi(state, user_id, chat_id, msg_id)
    elif data == "settings:back":
        await settings_handler.handle_settings_back(state, user_id, chat_id, msg_id)
    elif data.startswith("settings:hifi:mode:"):
        mode = data[len("settings:hifi:mode:"):]
        await settings_handler.handle_settings_hifi_mode(
            state, user_id, chat_id, msg_id, mode
        )
    elif data.startswith("settings:hifi:param:"):
        parts = data[len("settings:hifi:param:"):].split(":")
        if len(parts) == 2:
            await settings_handler.handle_settings_hifi_param(
                state, user_id, chat_id, msg_id, parts[0], _direction(parts[1])
            )
    elif data.startswith("hifi:param:"):
        parts = data[len("hifi:param:"):].split(":")
        if len(parts) == 2:
            await config_flow.handle_hifi_param(
                state, user_id, parts[0], _direction(parts[1])
            )
    elif data.startswith("hifi:"):
        mode = data[len("hifi:"):]
        if mode in ("auto", "manual", "off"):
            await config_flow.handle_hifi_mode(state, user_id, mode)


def _direction(action):
    return {"plus": 1, "minus": -1}.get(action, 0)


async def process_update(state, update: Update):
    try:
        if update.message or update.edited_message:
            await handle_message(state, update.message or update.edited_message)
        elif update.callback_query:
            cq = update.callback_query
            user_id = cq.from_user.id if cq.from_user else 0
            chat_id = cq.message.chat.id if cq.message else 0
            msg_id = cq.message.message_id if cq.message else 0
            data = cq.data or ""

            # Answer first to stop the spinner; a second tap is a
            # duplicate callback, not a new job.
            try:
                await cq.answer()
            except Exception as exc:
                logger.debug("callback answer failed: %s", exc)

            if state.duplicate_callback(user_id, data):
                logger.info(
                    "ignoring duplicate callback: data=%s user=%d chat=%d",
                    data, user_id, chat_id,
                )
                return

            logger.info(
                "callback: data=%s user=%d chat=%d msg=%d",
                data, user_id, chat_id, msg_id,
            )
            await handle_callback(
                state, data, user_id, chat_id, msg_id, cq.message
            )
    finally:
        state.save_fsm()


async def run_bot():
    self_check()
    cleanup_stale_temp()
    cleanup_cache()

    db = Database()

    # The local Bot API server may still be downloading or uploading a
    # large file when these calls run; its timeouts need minutes, not seconds.
    request = HTTPXRequest(
        read_timeout=300.0,
        write_timeout=120.0,
        connect_timeout=10.0,
        pool_timeout=10.0,
        media_write_timeout=300.0,
    )
    api_url = os.environ.get("BOT_API_URL", "").strip()
    if api_url:
        bot = Bot(
            token=BOT_TOKEN,
            base_url=api_url.rstrip("/") + "/bot",
            base_file_url=api_url.rstrip("/") + "/file/bot",
            request=request,
        )
        logger.info("using local bot api server: %s", api_url)
    else:
        bot = Bot(token=BOT_TOKEN, request=request)

    me = await bot.get_me()
    logger.info("bot: @%s", me.username or "")

    await bot.set_my_commands([BotCommand(cmd, desc) for cmd, desc in COMMANDS])

    state = AppState(db, bot, me.username or "", me.id)
    state.load_fsm()

    shutdown_event = asyncio.Event()
    loop = asyncio.get_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, shutdown_event.set)

    logger.info("starting bot polling")
    sem = asyncio.Semaphore(MAX_CONCURRENT_UPDATES)
    offset = 0

    try:
        while not shutdown_event.is_set():
            try:
                updates = await bot.get_updates(
                    offset=offset,
                    timeout=30,
                    allowed_updates=["message", "edited_message", "callback_query"],
                )
            except Exception as exc:
                logger.error("get_updates error: %s", exc)
                await asyncio.sleep(5)
                continue

            for update in updates:
                offset = max(offset, update.update_id) + 1

                async def process_with_sem(item=update):
                    async with sem:
                        try:
                            await process_update(state, item)
                        except Exception as exc:
                            logger.exception("update handler error: %s", exc)

                asyncio.create_task(process_with_sem())

            if not updates:
                await asyncio.sleep(0.5)
    finally:
        logger.info("polling stopped, waiting for in-flight updates")
        for _ in range(MAX_CONCURRENT_UPDATES):
            async with sem:
                pass
        state.save_fsm()
        db.close()
        logger.info("all updates processed, exiting")


def main():
    asyncio.run(run_bot())


if __name__ == "__main__":
    main()
