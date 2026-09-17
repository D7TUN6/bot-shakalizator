import re
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from src.effects import HiFiEffect, HIFI_PARAMS
from src.i18n import t, t_fmt


class MediaConfig:
    def __init__(self, file_path="", media_type="", req_dir="", out_name=""):
        self.level = 5
        self.hifi = HiFiEffect.from_mode("auto")
        self.bass = False
        self.bass_deg = 1.0
        self.dist = False
        self.dist_audio = 1.0
        self.dist_video = 0.5
        self.dist_scope = "both"
        self.pix = False
        self.pix_deg = 8
        self.vbitrate = None
        self.abitrate = None
        self.fps = None
        self.res_w = None
        self.res_h = None
        self.file_path = file_path
        self.media_type = media_type
        self.req_dir = req_dir
        self.out_name = out_name
        self.lang = "ru"
        self.owner_id = None
        self.config_chat_id = None
        self.config_msg_id = None


def hifi_mode_label(effect, lang):
    if effect.is_off():
        return t("hifi_mode_off", lang)
    if effect.mode == "auto":
        return t("hifi_mode_auto", lang)
    return t("hifi_mode_manual", lang)


def config_text(data, lang):
    header = t(f"media_{data.media_type}", lang)
    lines = [header, t_fmt("cfg_level", lang, [("level", str(data.level))])]

    hifi_label = t_fmt("cfg_hifi", lang, [("mode", hifi_mode_label(data.hifi, lang))])
    if data.hifi.is_manual():
        p = data.hifi.manual_params()
        params = t_fmt(
            "cfg_hifi_params",
            lang,
            [
                ("gamma", f"{p.gamma:.2f}"),
                ("contrast", f"{p.contrast:.2f}"),
                ("saturation", f"{p.saturation:.2f}"),
                ("sharpness", f"{p.sharpness:.2f}"),
                ("denoise", f"{p.denoise:.2f}"),
            ],
        )
        lines.append(f"{hifi_label}\n{params}")
    else:
        lines.append(hifi_label)

    if data.bass:
        lines.append(
            t_fmt("cfg_bass", lang, [("deg", f"{data.bass_deg:.1f}")])
        )

    if data.dist:
        d_audio = f"{data.dist_audio:.1f}"
        d_video = f"{data.dist_video:.1f}"
        lines.append(
            t_fmt(
                "cfg_dist",
                lang,
                [
                    ("d_audio", d_audio),
                    ("d_video", d_video),
                    ("scope", data.dist_scope),
                ],
            )
        )

    if data.pix:
        lines.append(
            t_fmt("cfg_pix", lang, [("deg", str(data.pix_deg))])
        )

    lines.append("")
    lines.append(t("cfg_hint", lang))
    return "\n".join(lines)


def hifi_param_buttons(effect, lang):
    rows = []
    for key, _, _, _ in HIFI_PARAMS:
        value = effect.manual_param(key)
        label = t_fmt(
            "hifi_param_value",
            lang,
            [
                ("param", t(f"hifi_param_{key}", lang)),
                ("value", f"{value:.2f}"),
            ],
        )
        rows.append(
            [
                InlineKeyboardButton("−", callback_data=f"hifi:param:{key}:minus"),
                InlineKeyboardButton(label, callback_data=f"hifi:param:{key}:none"),
                InlineKeyboardButton("+", callback_data=f"hifi:param:{key}:plus"),
            ]
        )
    return rows


def config_keyboard(data, lang):
    on_str = t("on", lang)
    off_str = t("off", lang)

    level_row1 = [InlineKeyboardButton(str(i), callback_data=f"level:{i}") for i in range(1, 6)]
    level_row2 = [InlineKeyboardButton(str(i), callback_data=f"level:{i}") for i in range(6, 11)]

    rows = [level_row1, level_row2, [InlineKeyboardButton(t("btn_more", lang), callback_data="more")]]

    rows.append(
        [
            InlineKeyboardButton(t("hifi_mode_off", lang), callback_data="hifi:off"),
            InlineKeyboardButton(t("hifi_mode_auto", lang), callback_data="hifi:auto"),
            InlineKeyboardButton(t("hifi_mode_manual", lang), callback_data="hifi:manual"),
        ]
    )
    if data.hifi.is_manual():
        rows.extend(hifi_param_buttons(data.hifi, lang))

    rows.append([InlineKeyboardButton(f"{t('btn_bass', lang)} {on_str if data.bass else off_str}", callback_data="toggle_bass")])
    rows.append([InlineKeyboardButton(f"{t('btn_dist', lang)} {on_str if data.dist else off_str}", callback_data="toggle_dist")])
    rows.append([InlineKeyboardButton(f"{t('btn_pix', lang)} {on_str if data.pix else off_str}", callback_data="toggle_pix")])
    rows.append([InlineKeyboardButton(t("btn_custom", lang), callback_data="custom")])
    rows.append([InlineKeyboardButton(t("btn_dumbphone", lang), callback_data="dumbphone")])
    rows.append([InlineKeyboardButton(t("btn_lobit", lang), callback_data="lobit")])
    rows.append([InlineKeyboardButton(t("btn_process", lang), callback_data="process")])

    return InlineKeyboardMarkup(rows)


class CustomStep:
    def __init__(self, key, prompt, parser):
        self.key = key
        self.prompt = prompt
        self.parser = parser


def parse_bool(s):
    if s.strip().lower() in ("1", "true", "да", "yes", "y", "on"):
        return "true"
    if s.strip().lower() in ("0", "false", "нет", "no", "n", "off"):
        return "false"
    raise ValueError("expected true/false")


def parse_float_pos(s):
    v = float(s.strip())
    if v <= 0.0:
        raise ValueError("must be positive")
    return str(v)


def _range_parser(lo, hi):
    def parser(s):
        v = float(s.strip())
        if not (lo <= v <= hi):
            raise ValueError(f"must be in {lo}..={hi}")
        return str(v)

    return parser


parse_hifi_gamma = _range_parser(0.5, 2.0)
parse_hifi_contrast = _range_parser(0.5, 2.0)
parse_hifi_saturation = _range_parser(0.5, 2.5)
parse_hifi_sharpness = _range_parser(0.0, 2.0)
parse_hifi_denoise = _range_parser(0.0, 6.0)


def parse_int_pos(s):
    v = int(s.strip())
    if v <= 0:
        raise ValueError("must be positive")
    return str(v)


def parse_scope(s):
    val = s.strip().lower()
    if val in ("audio", "video", "both"):
        return val
    raise ValueError("expected audio/video/both")


def parse_bitrate(s):
    s = s.strip()
    if not re.match(r"^\d+[kKmM]?$", s):
        raise ValueError("bitrate expected (e.g. 800k, 1M)")
    if not s.endswith(("k", "K", "m", "M")):
        s += "k"
    return s


def build_custom_steps(media_type, _lang=""):
    if media_type in ("video", "video_note"):
        return [
            CustomStep("vbitrate", "prompt_vbitrate", parse_bitrate),
            CustomStep("abitrate", "prompt_abitrate", parse_bitrate),
            CustomStep("fps", "prompt_fps", parse_int_pos),
            CustomStep("dist", "prompt_dist", parse_bool),
            CustomStep("dist_scope", "prompt_dist_scope", parse_scope),
            CustomStep("dist_audio", "prompt_dist_audio", parse_float_pos),
            CustomStep("dist_video", "prompt_dist_video", parse_float_pos),
            CustomStep("bass", "prompt_bass", parse_bool),
            CustomStep("bass_deg", "prompt_bass_deg", parse_float_pos),
            CustomStep("pix", "prompt_pix", parse_bool),
            CustomStep("pix_deg", "prompt_pix_deg", parse_int_pos),
        ]
    if media_type == "audio":
        return [
            CustomStep("abitrate", "prompt_abitrate", parse_bitrate),
            CustomStep("dist", "prompt_dist", parse_bool),
            CustomStep("dist_audio", "prompt_dist_audio", parse_float_pos),
            CustomStep("bass", "prompt_bass", parse_bool),
            CustomStep("bass_deg", "prompt_bass_deg", parse_float_pos),
        ]
    if media_type == "voice":
        return [
            CustomStep("dist", "prompt_dist", parse_bool),
            CustomStep("dist_audio", "prompt_dist_audio", parse_float_pos),
            CustomStep("bass", "prompt_bass", parse_bool),
            CustomStep("bass_deg", "prompt_bass_deg", parse_float_pos),
        ]
    if media_type == "photo":
        return [
            CustomStep("dist", "prompt_dist", parse_bool),
            CustomStep("dist_video", "prompt_dist_video", parse_float_pos),
            CustomStep("pix", "prompt_pix", parse_bool),
            CustomStep("pix_deg", "prompt_pix_deg", parse_int_pos),
            CustomStep("hifi_gamma", "prompt_hifi_gamma", parse_hifi_gamma),
            CustomStep("hifi_contrast", "prompt_hifi_contrast", parse_hifi_contrast),
            CustomStep("hifi_saturation", "prompt_hifi_saturation", parse_hifi_saturation),
            CustomStep("hifi_sharpness", "prompt_hifi_sharpness", parse_hifi_sharpness),
            CustomStep("hifi_denoise", "prompt_hifi_denoise", parse_hifi_denoise),
        ]
    return []


def filter_custom_steps(steps, data):
    result = []
    for step in steps:
        skip = False
        if step.key in ("dist_scope", "dist_audio", "dist_video") and not data.dist:
            skip = True
        elif step.key == "bass_deg" and not data.bass:
            skip = True
        elif step.key == "pix_deg" and not data.pix:
            skip = True
        elif step.key in (
            "hifi_gamma",
            "hifi_contrast",
            "hifi_saturation",
            "hifi_sharpness",
            "hifi_denoise",
        ) and not data.hifi.is_manual():
            skip = True
        if not skip:
            result.append(step)
    return result
