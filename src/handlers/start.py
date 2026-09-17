from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src.handlers import retry_send, FsmState, FsmData
from src.i18n import t, SUPPORTED_LANGS

LANG_FLAGS = [
    ("ru", "\U0001f1f7\U0001f1fa"),
    ("uk", "\U0001f1fa\U0001f1e6"),
    ("be", "\U0001f1e7\U0001f1fe"),
    ("en", "\U0001f1ec\U0001f1e7"),
    ("de", "\U0001f1e9\U0001f1ea"),
    ("fr", "\U0001f1eb\U0001f1f7"),
    ("it", "\U0001f1ee\U0001f1f9"),
    ("nl", "\U0001f1f3\U0001f1f1"),
]


async def handle_start(state, msg):
    user_id = msg.from_user.id if msg.from_user else 0
    lang = state.db.get_lang(user_id)

    kb_rows = []
    for code in SUPPORTED_LANGS:
        flag = ""
        for c, f in LANG_FLAGS:
            if c == code:
                flag = f
                break
        label = SUPPORTED_LANGS.get(code, code)
        kb_rows.append(
            [InlineKeyboardButton(f"{flag} {label}", callback_data=f"lang:{code}")]
        )

    kb = InlineKeyboardMarkup(kb_rows)

    async def send():
        return await state.bot.send_message(
            msg.chat.id, t("lang_prompt", lang), reply_markup=kb,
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

    show_vpn = state.db.get_vpn_warning(user_id)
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
        t("welcome_custom", lang),
        "",
        t("welcome_support", lang),
    ]
    text = "\n".join(parts)
    if show_vpn:
        text += "\n\n"
        text += t("welcome_vpn", lang)
    text += "\n\nt.me/d7tun6"

    async def send():
        return await state.bot.send_message(
            chat_id, text, message_thread_id=thread_id
        )

    await retry_send(send)
