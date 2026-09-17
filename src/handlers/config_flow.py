import logging
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src.effects import HiFiEffect
from src.handlers import retry_send, FsmState, FsmData
from src.i18n import t, t_fmt
from src.ui import build_custom_steps, config_keyboard, config_text, filter_custom_steps

logger = logging.getLogger(__name__)


async def _render_config(state, user_id):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None:
        logger.warning("_render_config: user=%d no fsm entry", user_id)
        return
    data = fsm_entry.data
    if data is None:
        logger.warning("_render_config: user=%d fsm entry has no data", user_id)
        return

    if data.config_chat_id and data.config_msg_id:
        lang = data.lang
        text = config_text(data, lang)
        kb = config_keyboard(data, lang)
        try:
            await state.bot.edit_message_text(
                text=text,
                chat_id=data.config_chat_id,
                message_id=data.config_msg_id,
                reply_markup=kb,
            )
        except Exception as e:
            logger.error("_render_config: edit_message_text failed: %s", e)


async def handle_level(state, user_id, level):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry and fsm_entry.state == FsmState.CONFIG and fsm_entry.data:
        logger.info("handle_level: user=%d level=%d found fsm", user_id, level)
        fsm_entry.data.level = level
    else:
        logger.warning("handle_level: user=%d level=%d fsm NOT FOUND", user_id, level)
        return
    await _render_config(state, user_id)


async def handle_more(state, user_id, chat_id, thread_id=None):
    lang = state.db.get_lang(user_id)
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry and fsm_entry.state == FsmState.CONFIG:
        data = fsm_entry.data
        state.fsm[user_id] = FsmData(
            state=FsmState.WAITING_CUSTOM_LEVEL, data=data,
            extra={"owner_id": user_id},
        )
    else:
        return

    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("\u2190 \u043d\u0430\u0437\u0430\u0434", callback_data="back")]]
    )

    async def send():
        return await state.bot.send_message(
            chat_id, t("custom_level_prompt", lang), reply_markup=kb,
            message_thread_id=thread_id,
        )

    await retry_send(send)


async def handle_toggle(state, user_id, field):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry and fsm_entry.state == FsmState.CONFIG and fsm_entry.data:
        if field == "bass":
            fsm_entry.data.bass = not fsm_entry.data.bass
        elif field == "dist":
            fsm_entry.data.dist = not fsm_entry.data.dist
        elif field == "pix":
            fsm_entry.data.pix = not fsm_entry.data.pix
    else:
        logger.warning("handle_toggle: user=%d field=%s fsm=%s", user_id, field, fsm_entry)
        return
    await _render_config(state, user_id)


async def handle_hifi_mode(state, user_id, mode):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry and fsm_entry.state == FsmState.CONFIG and fsm_entry.data:
        prev = fsm_entry.data.hifi
        if mode == "manual":
            p = prev.manual_params()
            fsm_entry.data.hifi = HiFiEffect.from_mode("manual", p)
        elif mode == "auto":
            fsm_entry.data.hifi = HiFiEffect.from_mode("auto")
        else:
            fsm_entry.data.hifi = HiFiEffect.from_mode("off")
    else:
        return
    await _render_config(state, user_id)


async def handle_hifi_param(state, user_id, param, direction):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry and fsm_entry.state == FsmState.CONFIG and fsm_entry.data:
        if fsm_entry.data.hifi.is_manual():
            fsm_entry.data.hifi = fsm_entry.data.hifi.step_manual_param(param, direction)
    else:
        return
    await _render_config(state, user_id)


async def handle_custom(state, user_id, chat_id, thread_id=None):
    lang = state.db.get_lang(user_id)
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CONFIG:
        return
    data = fsm_entry.data
    media_type = data.media_type

    steps = build_custom_steps(media_type, lang)
    if not steps:
        return

    step_keys = [s.key for s in steps]
    state.fsm[user_id] = FsmData(
        state=FsmState.CUSTOM,
        data=data,
        extra={"keys": step_keys, "idx": 0, "answered": [], "owner_id": user_id},
    )

    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("\u2190 \u043d\u0430\u0437\u0430\u0434", callback_data="back")]]
    )
    prompt = t(steps[0].prompt, lang) if steps else ""
    text = f"{t('custom_title', lang)}\n{t('custom_skip', lang)}\n\n{prompt}"

    async def send():
        return await state.bot.send_message(
            chat_id, text, reply_markup=kb, message_thread_id=thread_id
        )

    await retry_send(send)


async def handle_back(state, user_id, chat_id, msg_id):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None:
        return
    if fsm_entry.state not in (FsmState.WAITING_CUSTOM_LEVEL, FsmState.CUSTOM):
        return

    data = fsm_entry.data
    lang = data.lang
    state.fsm[user_id] = FsmData(state=FsmState.CONFIG, data=data)

    text = config_text(data, lang)
    kb = config_keyboard(data, lang)

    try:
        await state.bot.edit_message_text(
            text=text, chat_id=chat_id, message_id=msg_id, reply_markup=kb
        )
    except Exception:
        pass


async def handle_waiting_custom_level(state, msg):
    user_id = msg.from_user.id if msg.from_user else 0
    lang = state.db.get_lang(user_id)

    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.WAITING_CUSTOM_LEVEL:
        return

    owner_id = fsm_entry.extra.get("owner_id", user_id)
    if user_id != owner_id:
        return

    text = (msg.text or "").strip()
    try:
        level = int(text)
        level = max(1, level)
    except ValueError:

        async def send():
            return await state.bot.send_message(
                msg.chat.id, t("custom_level_error", lang),
                message_thread_id=msg.message_thread_id,
            )
        await retry_send(send)
        return

    fsm_entry.data.level = level
    state.fsm[user_id] = FsmData(state=FsmState.CONFIG, data=fsm_entry.data)

    await _render_config(state, user_id)


async def handle_custom_step(state, msg):
    user_id = msg.from_user.id if msg.from_user else 0
    lang = state.db.get_lang(user_id)

    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CUSTOM:
        return

    owner_id = fsm_entry.extra.get("owner_id", user_id)
    if user_id != owner_id:
        return

    raw = (msg.text or "").strip()
    keys = fsm_entry.extra.get("keys", [])
    idx = fsm_entry.extra.get("idx", 0)
    answered = fsm_entry.extra.get("answered", [])
    data = fsm_entry.data

    all_steps = build_custom_steps(data.media_type, lang)
    if idx >= len(all_steps):
        return

    step = all_steps[idx]
    val = None
    if raw in ("-", "\u2014"):
        val = None
    else:
        try:
            val = step.parser(raw)
        except Exception as e:

            async def send():
                return await state.bot.send_message(
                    msg.chat.id,
                    t_fmt("error_parse", lang, [("error", str(e)), ("prompt", t(step.prompt, lang))]),
                    message_thread_id=msg.message_thread_id,
                )
            await retry_send(send)
            return

    answered.append(step.key)

    if step.key == "vbitrate":
        data.vbitrate = val
    elif step.key == "abitrate":
        data.abitrate = val
    elif step.key == "fps":
        data.fps = int(val) if val else None
    elif step.key == "dist":
        data.dist = val == "true" if val else False
    elif step.key == "dist_scope":
        data.dist_scope = val if val else "both"
    elif step.key == "dist_audio":
        data.dist_audio = float(val) if val else 1.0
    elif step.key == "dist_video":
        data.dist_video = float(val) if val else 0.5
    elif step.key == "bass":
        data.bass = val == "true" if val else False
    elif step.key == "bass_deg":
        data.bass_deg = float(val) if val else 1.0
    elif step.key == "pix":
        data.pix = val == "true" if val else False
    elif step.key == "pix_deg":
        data.pix_deg = int(val) if val else 8
    elif step.key in ("hifi_gamma", "hifi_contrast", "hifi_saturation", "hifi_sharpness", "hifi_denoise"):
        if val:
            param_name = step.key.replace("hifi_", "")
            data.hifi = data.hifi.with_manual_param(param_name, float(val))

    remaining = filter_custom_steps(all_steps, data)
    remaining_keys = {s.key for s in remaining}

    next_idx = None
    for i, s in enumerate(all_steps):
        if s.key in remaining_keys and s.key not in answered:
            next_idx = i
            break

    if next_idx is not None:
        fsm_entry.extra["idx"] = next_idx
        if next_idx < len(all_steps):
            next_prompt = t(all_steps[next_idx].prompt, lang)

            async def send():
                return await state.bot.send_message(
                    msg.chat.id, next_prompt, message_thread_id=msg.message_thread_id
                )
            await retry_send(send)
    else:
        state.fsm[user_id] = FsmData(state=FsmState.CONFIG, data=data)
        await _render_config(state, user_id)
