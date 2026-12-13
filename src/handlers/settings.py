import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src.effects import HIFI_PARAMS
from src.handlers import retry_send
from src.i18n import LANG_FLAGS, SUPPORTED_LANGS, t, t_fmt
from src.ui import hifi_mode_label

logger = logging.getLogger(__name__)


def _settings_view(state, user_id):
    lang = state.db.get_lang(user_id)
    show_vpn = state.db.get_vpn_warning(user_id)
    hifi = state.db.get_hifi_effect(user_id)

    vpn_status = t("vpn_status_on", lang) if show_vpn else t("vpn_status_off", lang)
    vpn_line = t("settings_vpn_on", lang) if show_vpn else t("settings_vpn_off", lang)

    kb = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    t("btn_settings_change_lang", lang),
                    callback_data="settings:lang",
                )
            ],
            [
                InlineKeyboardButton(
                    t_fmt("btn_settings_toggle_vpn", lang, [("status", vpn_status)]),
                    callback_data="settings:vpn",
                )
            ],
            [
                InlineKeyboardButton(
                    t("btn_settings_hifi", lang), callback_data="settings:hifi"
                )
            ],
        ]
    )

    text = "\n".join(
        [
            t("settings_title", lang),
            "",
            t_fmt(
                "settings_lang",
                lang,
                [("lang", SUPPORTED_LANGS.get(lang, lang))],
            ),
            vpn_line,
            t_fmt("cfg_hifi", lang, [("mode", hifi_mode_label(hifi, lang))]),
        ]
    )
    return text, kb


async def _edit_settings(state, user_id, chat_id, msg_id):
    text, kb = _settings_view(state, user_id)
    try:
        await state.bot.edit_message_text(
            text=text, chat_id=chat_id, message_id=msg_id, reply_markup=kb
        )
    except Exception as exc:
        if "message is not modified" not in str(exc).lower():
            logger.warning("settings edit failed: %s", exc)


async def handle_settings(state, msg):
    user_id = msg.from_user.id if msg.from_user else 0
    text, kb = _settings_view(state, user_id)

    async def send():
        return await state.bot.send_message(
            msg.chat.id, text, reply_markup=kb, message_thread_id=msg.message_thread_id
        )

    await retry_send(send)


async def handle_settings_lang(state, user_id, chat_id, thread_id=None):
    lang = state.db.get_lang(user_id)

    kb = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    f"{dict(LANG_FLAGS).get(code, '')} {name}",
                    callback_data=f"settings:setlang:{code}",
                )
            ]
            for code, name in SUPPORTED_LANGS.items()
        ]
    )

    async def send():
        return await state.bot.send_message(
            chat_id,
            t("lang_prompt", lang),
            reply_markup=kb,
            message_thread_id=thread_id,
        )

    await retry_send(send)


async def handle_settings_set_lang(state, user_id, chat_id, msg_id, lang_code):
    if lang_code not in SUPPORTED_LANGS:
        return
    state.db.set_lang(user_id, lang_code)
    await _edit_settings(state, user_id, chat_id, msg_id)


async def handle_settings_vpn(state, user_id, chat_id, msg_id):
    state.db.set_vpn_warning(user_id, not state.db.get_vpn_warning(user_id))
    await _edit_settings(state, user_id, chat_id, msg_id)


async def handle_settings_back(state, user_id, chat_id, msg_id):
    await _edit_settings(state, user_id, chat_id, msg_id)


async def handle_settings_hifi(state, user_id, chat_id, msg_id):
    lang = state.db.get_lang(user_id)
    hifi = state.db.get_hifi_effect(user_id)
    await _render_hifi_settings(state.bot, chat_id, msg_id, hifi, lang)


async def handle_settings_hifi_mode(state, user_id, chat_id, msg_id, mode):
    if mode not in ("off", "auto", "manual"):
        return
    state.db.set_hifi_mode(user_id, mode)
    lang = state.db.get_lang(user_id)
    hifi = state.db.get_hifi_effect(user_id)
    await _render_hifi_settings(state.bot, chat_id, msg_id, hifi, lang)


async def handle_settings_hifi_param(state, user_id, chat_id, msg_id, param, direction):
    lang = state.db.get_lang(user_id)
    hifi = state.db.get_hifi_effect(user_id)
    if hifi.is_manual() and direction != 0:
        next_hifi = hifi.step_manual_param(param, direction)
        state.db.set_hifi_params(user_id, next_hifi.manual_params())
        hifi = next_hifi
    await _render_hifi_settings(state.bot, chat_id, msg_id, hifi, lang)


async def _render_hifi_settings(bot, chat_id, msg_id, hifi, lang):
    kb_rows = [
        [
            InlineKeyboardButton(
                t("hifi_mode_off", lang), callback_data="settings:hifi:mode:off"
            ),
            InlineKeyboardButton(
                t("hifi_mode_auto", lang), callback_data="settings:hifi:mode:auto"
            ),
            InlineKeyboardButton(
                t("hifi_mode_manual", lang), callback_data="settings:hifi:mode:manual"
            ),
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
                    InlineKeyboardButton(
                        "\u2212", callback_data=f"settings:hifi:param:{key}:minus"
                    ),
                    InlineKeyboardButton(
                        label, callback_data=f"settings:hifi:param:{key}:none"
                    ),
                    InlineKeyboardButton(
                        "+", callback_data=f"settings:hifi:param:{key}:plus"
                    ),
                ]
            )

    kb_rows.append(
        [InlineKeyboardButton(t("btn_back", lang), callback_data="settings:back")]
    )

    lines = [
        t("settings_hifi_title", lang),
        t_fmt("cfg_hifi", lang, [("mode", hifi_mode_label(hifi, lang))]),
    ]
    if hifi.is_manual():
        lines.append(t("settings_hifi_hint", lang))

    try:
        await bot.edit_message_text(
            text="\n".join(lines),
            chat_id=chat_id,
            message_id=msg_id,
            reply_markup=InlineKeyboardMarkup(kb_rows),
        )
    except Exception as exc:
        if "message is not modified" not in str(exc).lower():
            logger.warning("hifi settings edit failed: %s", exc)
