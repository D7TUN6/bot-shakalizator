import asyncio
import logging
import os
import signal
import sys

from telegram import Bot, BotCommand, Update
from telegram.ext import Application

from src.config import BOT_TOKEN, self_check, cleanup_stale_temp
from src.db import Database
from src.handlers import AppState, FsmState, FsmData, detect_media, is_group, cache_message
from src.handlers import start as start_handler
from src.handlers import settings as settings_handler
from src.handlers import process as process_handler
from src.handlers import media_in
from src.handlers import config_flow

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

MAX_CONCURRENT_UPDATES = 2


def strip_bot_suffix(text, bot_username):
    trimmed = text.strip()
    if not trimmed.startswith("/"):
        return (trimmed, True)
    at_pos = trimmed.find("@")
    if at_pos != -1:
        after = trimmed[at_pos + 1 :]
        if after.lower() == bot_username.lower() and " " not in after:
            return (trimmed[:at_pos], True)
        return (trimmed, False)
    return (trimmed, True)


def parse_bot_commands():
    return [("/start", "start"), ("/settings", "settings")]


async def handle_message(state, msg):
    text = (msg.text or "").strip()
    user_id = msg.from_user.id if msg.from_user else 0

    fsm_entry = state.fsm.get(user_id)
    if fsm_entry and fsm_entry.state in (FsmState.WAITING_CUSTOM_LEVEL, FsmState.CUSTOM):
        if fsm_entry.state == FsmState.WAITING_CUSTOM_LEVEL:
            await config_flow.handle_waiting_custom_level(state, msg)
            return
        elif fsm_entry.state == FsmState.CUSTOM:
            await config_flow.handle_custom_step(state, msg)
            return

    if text.startswith("/"):
        clean_text, is_targeted = strip_bot_suffix(text, state.bot_username)
        if not is_targeted:
            return
        cmd = clean_text.split()[0].lower() if clean_text.split() else ""
        if cmd == "/start":
            await start_handler.handle_start(state, msg)
            return
        elif cmd == "/settings":
            await settings_handler.handle_settings(state, msg)
            return
        return

    if detect_media(msg) is not None:
        await media_in.on_media(state, msg)
        return

    if is_group(msg):
        await media_in.on_text_group(state, msg)

    await cache_message(state, msg)


async def handle_callback(state, data, user_id, chat_id, msg_id, msg):
    thread_id = msg.message_thread_id if msg else None
    if data == "process":
        await process_handler.handle_process(state, user_id, msg)
        return

    if data in ("dumbphone", "lobit"):
        await process_handler.handle_preset(state, user_id, msg, data)
        return

    if data.startswith("level:"):
        level_str = data[len("level:"):]
        try:
            level = int(level_str)
            await config_flow.handle_level(state, user_id, level)
        except ValueError:
            pass
        return

    if data == "more":
        await config_flow.handle_more(state, user_id, chat_id, thread_id)
        return

    if data in ("toggle_bass", "toggle_dist", "toggle_pix"):
        field = data[len("toggle_") :]
        await config_flow.handle_toggle(state, user_id, field)
        return

    if data == "custom":
        await config_flow.handle_custom(state, user_id, chat_id, thread_id)
        return

    if data == "back":
        await config_flow.handle_back(state, user_id, chat_id, msg_id)
        return

    if data.startswith("lang:"):
        lang = data[len("lang:"):]
        await start_handler.handle_lang_select(state, user_id, chat_id, msg_id, lang, thread_id)
        return

    if data == "settings:lang":
        await settings_handler.handle_settings_lang(state, user_id, chat_id, thread_id)
        return

    if data.startswith("settings:setlang:"):
        lang = data[len("settings:setlang:"):]
        await settings_handler.handle_settings_set_lang(state, user_id, chat_id, msg_id, lang)
        return

    if data == "settings:vpn":
        await settings_handler.handle_settings_vpn(state, user_id, chat_id, msg_id)
        return

    if data == "settings:hifi":
        await settings_handler.handle_settings_hifi(state, user_id, chat_id, msg_id)
        return

    if data == "settings:back":
        await settings_handler.handle_settings_back(state, user_id, chat_id, msg_id)
        return

    if data.startswith("settings:hifi:mode:"):
        mode = data[len("settings:hifi:mode:"):]
        await settings_handler.handle_settings_hifi_mode(state, user_id, chat_id, msg_id, mode)
        return

    if data.startswith("settings:hifi:param:"):
        rest = data[len("settings:hifi:param:"):]
        parts = rest.split(":")
        if len(parts) == 2:
            direction = 1 if parts[1] == "plus" else (-1 if parts[1] == "minus" else 0)
            await settings_handler.handle_settings_hifi_param(
                state, user_id, chat_id, msg_id, parts[0], direction
            )
        return

    if data.startswith("hifi:param:"):
        rest = data[len("hifi:param:"):]
        parts = rest.split(":")
        if len(parts) == 2:
            direction = 1 if parts[1] == "plus" else (-1 if parts[1] == "minus" else 0)
            await config_flow.handle_hifi_param(state, user_id, parts[0], direction)
        return

    if data.startswith("hifi:"):
        mode = data[len("hifi:"):]
        if mode in ("auto", "manual", "off"):
            await config_flow.handle_hifi_mode(state, user_id, mode)
        return


async def process_update(state, update: Update):
    if update.message or update.edited_message:
        msg = update.message or update.edited_message
        if msg:
            await handle_message(state, msg)
    elif update.callback_query:
        cq = update.callback_query
        cq_data = cq.data or ""
        user_id = cq.from_user.id if cq.from_user else 0
        chat_id = cq.message.chat.id if cq.message else 0
        msg_id = cq.message.message_id if cq.message else 0
        logger.info(
            "callback: data=%s user=%d chat=%d msg=%d",
            cq_data, user_id, chat_id, msg_id,
        )
        await handle_callback(
            state, cq_data, user_id, chat_id, msg_id, cq.message
        )
        try:
            await cq.answer()
        except Exception:
            pass


async def run_bot():
    self_check()
    cleanup_stale_temp()

    db = Database()

    api_url = os.environ.get("BOT_API_URL", "").strip()
    if api_url:
        bot = Bot(token=BOT_TOKEN, base_url=api_url + "/bot")
        logger.info("using local bot api server: %s", api_url)
    else:
        bot = Bot(token=BOT_TOKEN)

    me = await bot.get_me()
    bot_username = me.username or ""
    logger.info("bot: @%s", bot_username)

    await bot.set_my_commands([
        BotCommand("start", "start"),
        BotCommand("settings", "settings"),
    ])

    state = AppState(db, bot, bot_username)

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
            except Exception as e:
                logger.error("get_updates error: %s", e)
                await asyncio.sleep(5)
                continue

            batch_size = len(updates)
            for update in updates:
                offset = max(offset, update.update_id) + 1

                async def process_with_sem(u=update):
                    async with sem:
                        try:
                            await process_update(state, u)
                        except Exception as e:
                            logger.error("update handler error: %s", e)

                asyncio.create_task(process_with_sem())

            if batch_size == 0:
                await asyncio.sleep(0.5)
    finally:
        logger.info("polling stopped, waiting for in-flight updates")
        for _ in range(MAX_CONCURRENT_UPDATES):
            async with sem:
                pass
        logger.info("all updates processed, exiting")


def main():
    asyncio.run(run_bot())


if __name__ == "__main__":
    main()
