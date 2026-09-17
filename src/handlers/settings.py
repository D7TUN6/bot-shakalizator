from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src.effects import HiFiEffect, HIFI_PARAMS
from src.handlers import retry_send
from src.i18n import t, t_fmt, SUPPORTED_LANGS
from src.ui import hifi_mode_label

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


async def handle_settings(state, msg):
    user_id = msg.from_user.id if msg.from_user else 0
    lang = state.db.get_lang(user_id)
    show_vpn = state.db.get_vpn_warning(user_id)

    vpn_status = t("vpn_status_on", lang) if show_vpn else t("vpn_status_off", lang)

    kb = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(t("btn_settings_change_lang", lang), callback_data="settings:lang")],
            [
                InlineKeyboardButton(
                    f"{t('btn_settings_toggle_vpn', lang)} {vpn_status}",
                    callback_data="settings:vpn",
                )
            ],
            [InlineKeyboardButton(t("btn_settings_hifi", lang), callback_data="settings:hifi")],
        ]
    )

    hifi = state.db.get_hifi_effect(user_id)
    lang_label = SUPPORTED_LANGS.get(lang, lang)
    vpn_line = t("settings_vpn_on", lang) if show_vpn else t("settings_vpn_off", lang)
    text = (
        f"{t('settings_title', lang)}\n\n"
        f"{t_fmt('settings_lang', lang, [('lang', lang_label)])}\n"
        f"{vpn_line}\n"
        f"{t_fmt('cfg_hifi', lang, [('mode', hifi_mode_label(hifi, lang))])}"
    )

    async def send():
        return await state.bot.send_message(
            msg.chat.id, text, reply_markup=kb, message_thread_id=msg.message_thread_id
        )

    await retry_send(send)


async def handle_settings_lang(state, user_id, chat_id, thread_id=None):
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
            [InlineKeyboardButton(f"{flag} {label}", callback_data=f"settings:setlang:{code}")]
        )

    kb = InlineKeyboardMarkup(kb_rows)

    async def send():
        return await state.bot.send_message(
            chat_id, t("lang_prompt", lang), reply_markup=kb,
            message_thread_id=thread_id,
        )

    await retry_send(send)


async def handle_settings_set_lang(state, user_id, chat_id, msg_id, lang_code):
    if lang_code not in SUPPORTED_LANGS:
        return

    state.db.set_lang(user_id, lang_code)
    lang = lang_code
    show_vpn = state.db.get_vpn_warning(user_id)

    vpn_status = t("vpn_status_on", lang) if show_vpn else t("vpn_status_off", lang)

    kb = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(t("btn_settings_change_lang", lang), callback_data="settings:lang")],
            [
                InlineKeyboardButton(
                    f"{t('btn_settings_toggle_vpn', lang)} {vpn_status}",
                    callback_data="settings:vpn",
                )
            ],
            [InlineKeyboardButton(t("btn_settings_hifi", lang), callback_data="settings:hifi")],
        ]
    )

    hifi = state.db.get_hifi_effect(user_id)
    lang_label = SUPPORTED_LANGS.get(lang, lang)
    vpn_line = t("settings_vpn_on", lang) if show_vpn else t("settings_vpn_off", lang)
    text = (
        f"{t('settings_title', lang)}\n\n"
        f"{t_fmt('settings_lang', lang, [('lang', lang_label)])}\n"
        f"{vpn_line}\n"
        f"{t_fmt('cfg_hifi', lang, [('mode', hifi_mode_label(hifi, lang))])}"
    )

    try:
        await state.bot.edit_message_text(
            text=text, chat_id=chat_id, message_id=msg_id, reply_markup=kb
        )
    except Exception:
        pass


async def handle_settings_vpn(state, user_id, chat_id, msg_id):
    current = state.db.get_vpn_warning(user_id)
    state.db.set_vpn_warning(user_id, not current)
    show_vpn = not current
    lang = state.db.get_lang(user_id)

    vpn_status = t("vpn_status_on", lang) if show_vpn else t("vpn_status_off", lang)

    kb = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(t("btn_settings_change_lang", lang), callback_data="settings:lang")],
            [
                InlineKeyboardButton(
                    f"{t('btn_settings_toggle_vpn', lang)} {vpn_status}",
                    callback_data="settings:vpn",
                )
            ],
            [InlineKeyboardButton(t("btn_settings_hifi", lang), callback_data="settings:hifi")],
        ]
    )

    hifi = state.db.get_hifi_effect(user_id)
    lang_label = SUPPORTED_LANGS.get(lang, lang)
    vpn_line = t("settings_vpn_on", lang) if show_vpn else t("settings_vpn_off", lang)
    text = (
        f"{t('settings_title', lang)}\n\n"
        f"{t_fmt('settings_lang', lang, [('lang', lang_label)])}\n"
        f"{vpn_line}\n"
        f"{t_fmt('cfg_hifi', lang, [('mode', hifi_mode_label(hifi, lang))])}"
    )

    try:
        await state.bot.edit_message_text(
            text=text, chat_id=chat_id, message_id=msg_id, reply_markup=kb
        )
    except Exception:
        pass


async def handle_settings_back(state, user_id, chat_id, msg_id):
    lang = state.db.get_lang(user_id)
    show_vpn = state.db.get_vpn_warning(user_id)

    vpn_status = t("vpn_status_on", lang) if show_vpn else t("vpn_status_off", lang)

    kb = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(t("btn_settings_change_lang", lang), callback_data="settings:lang")],
            [
                InlineKeyboardButton(
                    f"{t('btn_settings_toggle_vpn', lang)} {vpn_status}",
                    callback_data="settings:vpn",
                )
            ],
            [InlineKeyboardButton(t("btn_settings_hifi", lang), callback_data="settings:hifi")],
        ]
    )

    hifi = state.db.get_hifi_effect(user_id)
    lang_label = SUPPORTED_LANGS.get(lang, lang)
    vpn_line = t("settings_vpn_on", lang) if show_vpn else t("settings_vpn_off", lang)
    text = (
        f"{t('settings_title', lang)}\n\n"
        f"{t_fmt('settings_lang', lang, [('lang', lang_label)])}\n"
        f"{vpn_line}\n"
        f"{t_fmt('cfg_hifi', lang, [('mode', hifi_mode_label(hifi, lang))])}"
    )

    try:
        await state.bot.edit_message_text(
            text=text, chat_id=chat_id, message_id=msg_id, reply_markup=kb
        )
    except Exception:
        pass


async def handle_settings_hifi(state, user_id, chat_id, msg_id):
    lang = state.db.get_lang(user_id)
    hifi = state.db.get_hifi_effect(user_id)
    await _render_hifi_settings(state, user_id, chat_id, msg_id, hifi, lang)


async def handle_settings_hifi_mode(state, user_id, chat_id, msg_id, mode):
    lang = state.db.get_lang(user_id)
    state.db.set_hifi_mode(user_id, mode)
    hifi = state.db.get_hifi_effect(user_id)
    await _render_hifi_settings(state, user_id, chat_id, msg_id, hifi, lang)


async def handle_settings_hifi_param(state, user_id, chat_id, msg_id, param, direction):
    lang = state.db.get_lang(user_id)
    hifi = state.db.get_hifi_effect(user_id)
    if hifi.is_manual():
        next_hifi = hifi.step_manual_param(param, direction)
        if next_hifi.is_manual():
            state.db.set_hifi_params(user_id, next_hifi.manual_params())
        await _render_hifi_settings(state, user_id, chat_id, msg_id, next_hifi, lang)
    else:
        await _render_hifi_settings(state, user_id, chat_id, msg_id, hifi, lang)


async def _render_hifi_settings(state, _user_id, chat_id, msg_id, hifi, lang):
    kb_rows = [
        [
            InlineKeyboardButton(t("hifi_mode_off", lang), callback_data="settings:hifi:mode:off"),
            InlineKeyboardButton(t("hifi_mode_auto", lang), callback_data="settings:hifi:mode:auto"),
            InlineKeyboardButton(t("hifi_mode_manual", lang), callback_data="settings:hifi:mode:manual"),
        ],
    ]

    if hifi.is_manual():
        for key, _, _, _ in HIFI_PARAMS:
            value = hifi.manual_param(key)
            label = t_fmt(
                "hifi_param_value",
                lang,
                [
                    ("param", t(f"hifi_param_{key}", lang)),
                    ("value", f"{value:.2f}"),
                ],
            )
            kb_rows.append(
                [
                    InlineKeyboardButton("−", callback_data=f"settings:hifi:param:{key}:minus"),
                    InlineKeyboardButton(label, callback_data=f"settings:hifi:param:{key}:none"),
                    InlineKeyboardButton("+", callback_data=f"settings:hifi:param:{key}:plus"),
                ]
            )

    kb_rows.append([InlineKeyboardButton(t("btn_back", lang), callback_data="settings:back")])
    kb = InlineKeyboardMarkup(kb_rows)

    text = t("settings_hifi_title", lang)
    text += "\n"
    text += t_fmt("cfg_hifi", lang, [("mode", hifi_mode_label(hifi, lang))])
    if hifi.is_manual():
        text += "\n"
        text += t("settings_hifi_hint", lang)

    try:
        await state.bot.edit_message_text(
            text=text, chat_id=chat_id, message_id=msg_id, reply_markup=kb
        )
    except Exception:
        pass
