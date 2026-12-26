from src.handlers import FsmState, has_media, is_group
from src.handlers.process import handle_media


async def on_media(state, msg):
    if is_group(msg) and not await bot_mentioned(state, msg):
        return
    await handle_media(state, msg)


async def on_text_group(state, msg):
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

    reply = msg.reply_to_message
    if reply is None or not has_media(reply):
        return

    await handle_media(state, reply)

    reply_from_id = reply.from_user.id if reply.from_user else None
    if reply_from_id and reply_from_id != user_id:
        moved = state.fsm.pop(reply_from_id, None)
        if moved is not None:
            state.fsm[user_id] = moved


async def bot_mentioned(state, msg):
    bot_username = (state.bot_username or "").lower()
    bot_id = state.bot_id
    if not bot_username or not bot_id:
        try:
            me = await state.bot.get_me()
        except Exception:
            return False
        bot_username = (me.username or "").lower()
        bot_id = me.id
        state.bot_username = bot_username
        state.bot_id = bot_id
    if not bot_username:
        return False

    text = msg.text or msg.caption or ""
    entities = list(msg.entities or []) + list(msg.caption_entities or [])
    mention = f"@{bot_username}"

    def utf16_to_index(position):
        units = 0
        for index, char in enumerate(text):
            if units == position:
                return index
            units += len(char.encode("utf-16-le")) // 2
        return len(text)

    for entity in entities:
        if entity.type == "mention":
            start = utf16_to_index(entity.offset)
            end = utf16_to_index(entity.offset + entity.length)
            if text[start:end].lower() == mention:
                return True
        elif entity.type == "text_mention":
            if entity.user and entity.user.id == bot_id:
                return True

    # Some clients omit caption/mention entities (or send a plain @username).
    # Match the handle directly as a fallback so pings on media are never lost.
    lower = text.lower()
    start = 0
    while True:
        pos = lower.find(mention, start)
        if pos == -1:
            return False
        before = lower[pos - 1] if pos > 0 else " "
        after = lower[pos + len(mention):pos + len(mention) + 1]
        if not (before.isalnum() or before == "_") and not (after.isalnum() or after == "_"):
            return True
        start = pos + 1
