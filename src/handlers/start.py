from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src.handlers import FsmData, FsmState, retry_send
from src.i18n import LANG_FLAGS, SUPPORTED_LANGS, t


def _language_keyboard(callback_prefix):
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    f"{dict(LANG_FLAGS).get(code, '')} {name}",
                    callback_data=f"{callback_prefix}:{code}",
                )
            ]
            for code, name in SUPPORTED_LANGS.items()
        ]
    )


async def handle_start(state, msg):
    user_id = msg.from_user.id if msg.from_user else 0
    lang = state.db.get_lang(user_id)

    async def send():
        return await state.bot.send_message(
            msg.chat.id,
            t("lang_prompt", lang),
            reply_markup=_language_keyboard("lang"),
            message_thread_id=msg.message_thread_id,
        )

    await retry_send(send)
    state.fsm[user_id] = FsmData(state=FsmState.LANG_SELECT)


async def handle_lang_select(state, user_id, chat_id, msg_id, lang_code, thread_id=None):
    if lang_code not in SUPPORTED_LANGS:
        return

    state.db.set_lang(user_id, lang_code)
    lang = lang_code
    state.fsm[user_id] = FsmData(state=FsmState.IDLE)

    parts = [
        t("welcome_title", lang),
        "",
        t("welcome_desc", lang),
        "",
        t("welcome_after", lang),
        t("welcome_levels", lang),
        t("welcome_bass", lang),
        t("welcome_dist", lang),
        t("welcome_pix", lang),
        t("welcome_codec", lang),
        t("welcome_glitch", lang),
        t("welcome_extra", lang),
        t("welcome_custom", lang),
        "",
        t("welcome_support", lang),
    ]
    if state.db.get_vpn_warning(user_id):
        parts.extend(["", t("welcome_vpn", lang)])
    text = "\n".join(parts)

    async def send():
        return await state.bot.send_message(
            chat_id, text, message_thread_id=thread_id
        )

    await retry_send(send)
