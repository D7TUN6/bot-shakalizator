from src.handlers import cache_message, has_media, is_group, FsmState, FsmData
from src.handlers.process import handle_media


async def on_media(state, msg):
    await cache_message(state, msg)
    if is_group(msg):
        if await bot_mentioned(state, msg):
            await handle_media(state, msg)
        return
    await handle_media(state, msg)


async def on_text_group(state, msg):
    await cache_message(state, msg)
    if not is_group(msg):
        return

    user_id = msg.from_user.id if msg.from_user else 0
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry and fsm_entry.state in (
        FsmState.CONFIG,
        FsmState.WAITING_CUSTOM_LEVEL,
        FsmState.CUSTOM,
    ):
        return

    if not await bot_mentioned(state, msg):
        return

    if msg.reply_to_message and has_media(msg.reply_to_message):
        reply = msg.reply_to_message
        await handle_media(state, reply)
        reply_from_id = reply.from_user.id if reply.from_user else None
        replier_id = msg.from_user.id if msg.from_user else 0
        if reply_from_id and reply_from_id != replier_id:
            orig_fsm = state.fsm.pop(reply_from_id, None)
            if orig_fsm:
                state.fsm[replier_id] = orig_fsm


async def bot_mentioned(state, msg):
    try:
        me = await state.bot.get_me()
        bot_username = me.username.lower() if me.username else ""
    except Exception:
        return False

    if not bot_username:
        return False

    mention = f"@{bot_username}"
    text = msg.text or msg.caption or ""
    entities = msg.entities or []
    caption_entities = msg.caption_entities or []
    all_entities = list(entities) + list(caption_entities)

    def to_byte(utf16_pos):
        units = 0
        for i, c in enumerate(text):
            if units == utf16_pos:
                return i
            units += len(c.encode("utf-16-le")) // 2
        return len(text)

    for entity in all_entities:
        if entity.type == "mention":
            start = to_byte(entity.offset)
            end = to_byte(entity.offset + entity.length)
            if end <= len(text) and text[start:end].lower() == mention:
                return True
        elif entity.type == "text_mention":
            if entity.user and entity.user.id == me.id:
                return True
    return False
