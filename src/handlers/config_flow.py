import logging

from src.codecs import CODECS
from src.effects import HiFiEffect
from src.handlers import retry_send, FsmState, FsmData
from src.i18n import t, t_fmt
from src.ui import (
    build_custom_steps,
    codec_keyboard,
    config_keyboard,
    config_text,
    filter_custom_steps,
    level_keyboard,
    survey_keyboard,
    supports_bass,
    supports_chew,
    supports_codec,
    supports_glitch,
    supports_hifi,
    supports_pixelation,
    supports_vol5000,
)

logger = logging.getLogger(__name__)


async def _try_delete_user_msg(state, msg):
    try:
        await state.bot.delete_message(msg.chat.id, msg.message_id)
    except Exception as e:
        logger.debug("delete user msg failed: %s", e)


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
            if "message is not modified" in str(e).lower():
                logger.debug("_render_config: message unchanged")
            else:
                logger.error("_render_config: edit_message_text failed: %s", e)


async def _edit_or_send(state, data, text, kb, chat_id=None, thread_id=None):
    target_chat = data.config_chat_id or chat_id
    if target_chat and data.config_msg_id:
        try:
            await state.bot.edit_message_text(
                text=text,
                chat_id=target_chat,
                message_id=data.config_msg_id,
                reply_markup=kb,
            )
            return
        except Exception as e:
            err = str(e)
            if "message is not modified" in err.lower():
                return
            logger.warning("_edit_or_send: edit failed, sending new: %s", e)

    if not target_chat:
        return

    async def send():
        return await state.bot.send_message(
            target_chat, text, reply_markup=kb, message_thread_id=thread_id
        )

    sent = await retry_send(send)
    data.config_chat_id = sent.chat.id
    data.config_msg_id = sent.message_id


def _apply_answer(data, step, val):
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
    elif step.key in (
        "hifi_gamma",
        "hifi_contrast",
        "hifi_saturation",
        "hifi_sharpness",
        "hifi_denoise",
    ):
        if val:
            param_name = step.key.replace("hifi_", "")
            data.hifi = data.hifi.with_manual_param(param_name, float(val))


def _visible_steps(all_steps, data):
    return filter_custom_steps(all_steps, data)


def _visible_idxs(all_steps, data):
    visible_keys = {s.key for s in _visible_steps(all_steps, data)}
    return [i for i, s in enumerate(all_steps) if s.key in visible_keys]


def _all_visible_answered(all_steps, data, answers):
    for s in _visible_steps(all_steps, data):
        if s.key not in answers:
            return False
    return True


def _next_unanswered_idx(all_steps, data, answers, after_idx=None):
    for i in _visible_idxs(all_steps, data):
        if after_idx is not None and i <= after_idx:
            continue
        if all_steps[i].key not in answers:
            return i
    if after_idx is not None:
        for i in _visible_idxs(all_steps, data):
            if all_steps[i].key not in answers:
                return i
    return None


def _survey_text(all_steps, data, answers, idx, lang, error=None):
    step = all_steps[idx]
    prompt = t(step.prompt, lang)
    visible = _visible_idxs(all_steps, data)
    position = visible.index(idx) + 1 if idx in visible else 1
    lines = [
        f"{t('custom_title', lang)} · {position}/{len(visible)}",
        t("custom_skip", lang),
        "",
    ]
    if error:
        lines.append(t_fmt("error_parse", lang, [("error", error), ("prompt", prompt)]))
    else:
        lines.append(prompt)
    if step.key in answers:
        lines.append(
            t_fmt("custom_prev_answer", lang, [("answer", answers[step.key])])
        )
    return "\n".join(lines)


async def _show_survey(state, user_id, chat_id=None, thread_id=None):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CUSTOM or not fsm_entry.data:
        return
    data = fsm_entry.data
    lang = data.lang
    extra = fsm_entry.extra
    all_steps = build_custom_steps(data.media_type, lang)
    if not all_steps:
        return
    idx = min(extra.get("idx", 0), len(all_steps) - 1)
    answers = extra.get("answers", {})
    error = extra.get("error")
    text = _survey_text(all_steps, data, answers, idx, lang, error=error)
    kb = survey_keyboard(lang)
    await _edit_or_send(
        state, data, text, kb,
        chat_id=chat_id or data.config_chat_id,
        thread_id=thread_id,
    )


async def _finish_custom(state, user_id):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None:
        return
    data = fsm_entry.data
    state.fsm[user_id] = FsmData(state=FsmState.CONFIG, data=data)
    await _render_config(state, user_id)


async def handle_level(state, user_id, level):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry and fsm_entry.state == FsmState.CONFIG and fsm_entry.data:
        level = max(1, level)
        logger.info("handle_level: user=%d level=%d found fsm", user_id, level)
        fsm_entry.data.level = level
    else:
        logger.warning("handle_level: user=%d level=%d fsm NOT FOUND", user_id, level)
        return
    await _render_config(state, user_id)


async def handle_more(state, user_id, chat_id, thread_id=None):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry and fsm_entry.state == FsmState.CONFIG:
        data = fsm_entry.data
        lang = data.lang
        state.fsm[user_id] = FsmData(
            state=FsmState.WAITING_CUSTOM_LEVEL,
            data=data,
            extra={"owner_id": user_id},
        )
    else:
        return

    kb = level_keyboard(lang)
    await _edit_or_send(
        state,
        data,
        t("custom_level_prompt", lang),
        kb,
        chat_id=chat_id,
        thread_id=thread_id,
    )


async def handle_toggle(state, user_id, field):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry and fsm_entry.state == FsmState.CONFIG and fsm_entry.data:
        data = fsm_entry.data
        if field == "bass" and supports_bass(data.media_type):
            data.bass = not data.bass
        elif field == "dist":
            data.dist = not data.dist
        elif field == "pix" and supports_pixelation(data.media_type):
            data.pix = not data.pix
        elif field == "glitch" and supports_glitch(data.media_type):
            data.glitch = not data.glitch
        elif field == "chew" and supports_chew(data.media_type):
            data.chew = not data.chew
        elif field == "vol5000" and supports_vol5000(data.media_type):
            data.vol5000 = not data.vol5000
    else:
        logger.warning("handle_toggle: user=%d field=%s fsm=%s", user_id, field, fsm_entry)
        return
    await _render_config(state, user_id)


async def handle_codec_menu(state, user_id, chat_id, thread_id=None):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CONFIG or fsm_entry.data is None:
        return
    data = fsm_entry.data
    if not supports_codec(data.media_type):
        return
    await _edit_or_send(
        state,
        data,
        t("codec_title", data.lang),
        codec_keyboard(data, data.lang),
        chat_id=chat_id,
        thread_id=thread_id,
    )


async def handle_codec_set(state, user_id, key):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CONFIG or fsm_entry.data is None:
        return
    if not supports_codec(fsm_entry.data.media_type) or key not in CODECS:
        return
    fsm_entry.data.codec = key
    await _render_config(state, user_id)


async def handle_codec_back(state, user_id):
    await _render_config(state, user_id)


async def handle_hifi_mode(state, user_id, mode):
    fsm_entry = state.fsm.get(user_id)
    if (
        fsm_entry
        and fsm_entry.state == FsmState.CONFIG
        and fsm_entry.data
        and supports_hifi(fsm_entry.data.media_type)
    ):
        params = fsm_entry.data.hifi.params
        if mode == "manual":
            fsm_entry.data.hifi = HiFiEffect.from_mode("manual", params)
        elif mode == "auto":
            fsm_entry.data.hifi = HiFiEffect.from_mode("auto", params)
        elif mode == "lite":
            fsm_entry.data.hifi = HiFiEffect.from_mode("lite", params)
        else:
            fsm_entry.data.hifi = HiFiEffect.from_mode("off", params)
    else:
        return
    await _render_config(state, user_id)


async def handle_hifi_param(state, user_id, param, direction):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry and fsm_entry.state == FsmState.CONFIG and fsm_entry.data:
        if supports_hifi(fsm_entry.data.media_type) and fsm_entry.data.hifi.is_manual():
            fsm_entry.data.hifi = fsm_entry.data.hifi.step_manual_param(param, direction)
    else:
        return
    await _render_config(state, user_id)


async def handle_custom(state, user_id, chat_id, thread_id=None):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CONFIG:
        return
    data = fsm_entry.data
    media_type = data.media_type
    lang = data.lang

    steps = build_custom_steps(media_type, lang)
    if not steps:
        return

    step_keys = [s.key for s in steps]
    state.fsm[user_id] = FsmData(
        state=FsmState.CUSTOM,
        data=data,
        extra={
            "keys": step_keys,
            "idx": 0,
            "answers": {},
            "owner_id": user_id,
        },
    )
    await _show_survey(state, user_id, chat_id=chat_id, thread_id=thread_id)


async def handle_back(state, user_id, chat_id, msg_id):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None:
        return
    if fsm_entry.state not in (FsmState.WAITING_CUSTOM_LEVEL, FsmState.CUSTOM):
        return

    data = fsm_entry.data
    state.fsm[user_id] = FsmData(state=FsmState.CONFIG, data=data)
    await _render_config(state, user_id)


async def handle_custom_nav(state, user_id, chat_id, msg_id, direction):
    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CUSTOM or not fsm_entry.data:
        return

    owner_id = fsm_entry.extra.get("owner_id", user_id)
    if user_id != owner_id:
        return

    data = fsm_entry.data
    lang = data.lang
    extra = fsm_entry.extra
    all_steps = build_custom_steps(data.media_type, lang)
    if not all_steps:
        return

    answers = extra.get("answers", {})
    idx = extra.get("idx", 0)
    visible = _visible_idxs(all_steps, data)
    extra.pop("error", None)

    if direction == "back":
        prev = [i for i in visible if i < idx]
        if prev:
            extra["idx"] = prev[-1]
    else:
        if _all_visible_answered(all_steps, data, answers):
            await _finish_custom(state, user_id)
            return
        nxt = [i for i in visible if i > idx and all_steps[i].key not in answers]
        if not nxt:
            nxt = [i for i in visible if all_steps[i].key not in answers]
        if nxt:
            extra["idx"] = nxt[0]
        elif idx < len(all_steps) - 1:
            extra["idx"] = min(idx + 1, len(all_steps) - 1)

    await _show_survey(state, user_id, chat_id=chat_id)


async def handle_waiting_custom_level(state, msg):
    user_id = msg.from_user.id if msg.from_user else 0

    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.WAITING_CUSTOM_LEVEL:
        return

    owner_id = fsm_entry.extra.get("owner_id", user_id)
    if user_id != owner_id:
        return

    await _try_delete_user_msg(state, msg)

    data = fsm_entry.data
    lang = data.lang
    text = (msg.text or "").strip()
    try:
        level = int(text)
        level = max(1, level)
    except ValueError:
        kb = level_keyboard(lang)
        err_text = t_fmt(
            "error_parse",
            lang,
            [
                ("error", t("custom_level_error", lang)),
                ("prompt", t("custom_level_prompt", lang)),
            ],
        )
        await _edit_or_send(
            state,
            data,
            err_text,
            kb,
            chat_id=msg.chat.id,
            thread_id=msg.message_thread_id,
        )
        return

    data.level = level
    state.fsm[user_id] = FsmData(state=FsmState.CONFIG, data=data)
    await _render_config(state, user_id)


async def handle_custom_step(state, msg):
    user_id = msg.from_user.id if msg.from_user else 0

    fsm_entry = state.fsm.get(user_id)
    if fsm_entry is None or fsm_entry.state != FsmState.CUSTOM:
        return

    owner_id = fsm_entry.extra.get("owner_id", user_id)
    if user_id != owner_id:
        return

    await _try_delete_user_msg(state, msg)

    raw = (msg.text or "").strip()
    extra = fsm_entry.extra
    idx = extra.get("idx", 0)
    answers = extra.get("answers", {})
    data = fsm_entry.data
    lang = data.lang

    all_steps = build_custom_steps(data.media_type, lang)
    if idx >= len(all_steps):
        return

    step = all_steps[idx]
    val = None
    if raw in ("-", "\u2014"):
        val = None
        answers[step.key] = raw
    else:
        try:
            val = step.parser(raw)
            answers[step.key] = raw
        except Exception as e:
            extra["error"] = str(e)
            await _show_survey(
                state, user_id, chat_id=msg.chat.id, thread_id=msg.message_thread_id
            )
            return

    extra.pop("error", None)
    _apply_answer(data, step, val)

    if _all_visible_answered(all_steps, data, answers):
        await _finish_custom(state, user_id)
        return

    next_idx = _next_unanswered_idx(all_steps, data, answers, after_idx=idx)
    if next_idx is None:
        await _finish_custom(state, user_id)
        return

    extra["idx"] = next_idx
    await _show_survey(
        state, user_id, chat_id=msg.chat.id, thread_id=msg.message_thread_id
    )
