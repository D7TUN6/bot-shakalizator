import re
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from src.codecs import CODECS, get_codec
from src.effects import HiFiEffect, HIFI_PARAMS
from src.i18n import t, t_fmt

BASS_MEDIA = frozenset({"audio", "video", "video_note", "voice"})
PIX_MEDIA = frozenset({"photo", "video", "video_note"})
HIFI_MEDIA = frozenset({"photo"})
GLITCH_MEDIA = frozenset({"photo", "video", "video_note"})
CHEW_MEDIA = frozenset({"photo", "audio", "video", "video_note", "voice"})
VOL5000_MEDIA = frozenset({"audio", "video", "video_note", "voice"})
VIDEO_MEDIA = frozenset({"video", "video_note"})
AAC_FLANGER_MEDIA = frozenset({"audio"})
DTUNIZER_MEDIA = frozenset({"photo", "video", "video_note"})
SSTV_MEDIA = frozenset({"photo", "video", "video_note"})


def supports_bass(media_type):
    return media_type in BASS_MEDIA


def supports_pixelation(media_type):
    return media_type in PIX_MEDIA


def supports_hifi(media_type):
    return media_type in HIFI_MEDIA


def supports_glitch(media_type):
    return media_type in GLITCH_MEDIA


def supports_chew(media_type):
    return media_type in CHEW_MEDIA


def supports_vol5000(media_type):
    return media_type in VOL5000_MEDIA


def supports_aac_flanger(media_type):
    return media_type in AAC_FLANGER_MEDIA


def supports_dtunizer(media_type):
    return media_type in DTUNIZER_MEDIA


def supports_sstv(media_type):
    return media_type in SSTV_MEDIA


def supports_codec(media_type):
    return media_type in VIDEO_MEDIA


class MediaConfig:
    def __init__(self, file_path="", media_type="", req_dir="", out_name=""):
        self.level = 5
        self.hifi = HiFiEffect.from_mode("off")
        self.bass = False
        self.bass_deg = 1.0
        self.dist = False
        self.dist_audio = 1.0
        self.dist_video = 0.5
        self.dist_scope = "both"
        self.pix = False
        self.pix_deg = 8
        self.codec = "h264"
        self.glitch = False
        self.chew = False
        self.vol5000 = False
        self.aac_flanger = False
        self.dtunizer = False
        self.sstv = False
        self.sstv_arthouse = False
        self.vbitrate = None
        self.abitrate = None
        self.fps = None
        self.res_w = None
        self.res_h = None
        self.crf = None
        self.qscale = None
        self.scale_w = None
        self.scale_h = None
        self.audio_rate = None
        self.file_path = file_path
        self.media_type = media_type
        self.req_dir = req_dir
        self.out_name = out_name
        self.lang = "ru"
        self.owner_id = None
        self.config_chat_id = None
        self.config_msg_id = None

    def to_dict(self):
        return {
            "level": self.level,
            "hifi_mode": self.hifi.mode,
            "hifi_params": vars(self.hifi.params),
            "bass": self.bass,
            "bass_deg": self.bass_deg,
            "dist": self.dist,
            "dist_audio": self.dist_audio,
            "dist_video": self.dist_video,
            "dist_scope": self.dist_scope,
            "pix": self.pix,
            "pix_deg": self.pix_deg,
            "codec": self.codec,
            "glitch": self.glitch,
            "chew": self.chew,
            "vol5000": self.vol5000,
            "aac_flanger": self.aac_flanger,
            "dtunizer": self.dtunizer,
            "sstv": self.sstv,
            "sstv_arthouse": self.sstv_arthouse,
            "vbitrate": self.vbitrate,
            "abitrate": self.abitrate,
            "fps": self.fps,
            "res_w": self.res_w,
            "res_h": self.res_h,
            "crf": self.crf,
            "qscale": self.qscale,
            "scale_w": self.scale_w,
            "scale_h": self.scale_h,
            "audio_rate": self.audio_rate,
            "file_path": self.file_path,
            "media_type": self.media_type,
            "req_dir": self.req_dir,
            "out_name": self.out_name,
            "lang": self.lang,
            "owner_id": self.owner_id,
            "config_chat_id": self.config_chat_id,
            "config_msg_id": self.config_msg_id,
        }

    @classmethod
    def from_dict(cls, values):
        data = cls(
            file_path=values.get("file_path", ""),
            media_type=values.get("media_type", ""),
            req_dir=values.get("req_dir", ""),
            out_name=values.get("out_name", ""),
        )
        data.level = values.get("level", 5)
        data.hifi = HiFiEffect.from_mode(
            values.get("hifi_mode", "off"), _params(values.get("hifi_params"))
        )
        data.bass = values.get("bass", False)
        data.bass_deg = values.get("bass_deg", 1.0)
        data.dist = values.get("dist", False)
        data.dist_audio = values.get("dist_audio", 1.0)
        data.dist_video = values.get("dist_video", 0.5)
        data.dist_scope = values.get("dist_scope", "both")
        data.pix = values.get("pix", False)
        data.pix_deg = values.get("pix_deg", 8)
        data.codec = values.get("codec", "h264")
        data.glitch = values.get("glitch", False)
        data.chew = values.get("chew", False)
        data.vol5000 = values.get("vol5000", False)
        data.aac_flanger = values.get("aac_flanger", False)
        data.dtunizer = values.get("dtunizer", False)
        data.sstv = values.get("sstv", False)
        data.sstv_arthouse = values.get("sstv_arthouse", False)
        data.vbitrate = values.get("vbitrate")
        data.abitrate = values.get("abitrate")
        data.fps = values.get("fps")
        data.res_w = values.get("res_w")
        data.res_h = values.get("res_h")
        data.crf = values.get("crf")
        data.qscale = values.get("qscale")
        data.scale_w = values.get("scale_w")
        data.scale_h = values.get("scale_h")
        data.audio_rate = values.get("audio_rate")
        data.lang = values.get("lang", "ru")
        data.owner_id = values.get("owner_id")
        data.config_chat_id = values.get("config_chat_id")
        data.config_msg_id = values.get("config_msg_id")
        return data


def _params(values):
    from src.effects import HiFiManualParams

    if not values:
        return HiFiManualParams()
    return HiFiManualParams(
        gamma=values.get("gamma", 1.0),
        contrast=values.get("contrast", 1.0),
        saturation=values.get("saturation", 1.2),
        sharpness=values.get("sharpness", 0.8),
        denoise=values.get("denoise", 0.0),
    )


def hifi_mode_label(effect, lang):
    if effect.is_off():
        return t("hifi_mode_off", lang)
    if effect.is_lite():
        return t("hifi_mode_lite", lang)
    if effect.mode == "auto":
        return t("hifi_mode_auto", lang)
    return t("hifi_mode_manual", lang)


def config_text(data, lang):
    header = t(f"media_{data.media_type}", lang)
    lines = [header, t_fmt("cfg_level", lang, [("level", str(data.level))])]

    if supports_hifi(data.media_type):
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

    if supports_codec(data.media_type):
        lines.append(
            t_fmt("cfg_codec", lang, [("codec", get_codec(data.codec)["short"])])
        )

    if supports_bass(data.media_type) and data.bass:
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

    if supports_pixelation(data.media_type) and data.pix:
        lines.append(
            t_fmt("cfg_pix", lang, [("deg", str(data.pix_deg))])
        )

    if supports_glitch(data.media_type) and data.glitch:
        lines.append(t("cfg_glitch", lang))

    if supports_chew(data.media_type) and data.chew:
        lines.append(t("cfg_chew", lang))

    if supports_vol5000(data.media_type) and data.vol5000:
        lines.append(t("cfg_vol5000", lang))

    if supports_dtunizer(data.media_type) and data.dtunizer:
        lines.append(t("cfg_dtunizer", lang))

    if data.sstv:
        lines.append(t("cfg_sstv", lang))

    if data.sstv_arthouse:
        lines.append(t("cfg_sstv_arthouse", lang))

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

    if supports_hifi(data.media_type):
        rows.append(
            [
                InlineKeyboardButton(t("hifi_mode_off", lang), callback_data="hifi:off"),
                InlineKeyboardButton(t("hifi_mode_auto", lang), callback_data="hifi:auto"),
            ]
        )
        rows.append(
            [
                InlineKeyboardButton(t("hifi_mode_manual", lang), callback_data="hifi:manual"),
                InlineKeyboardButton(t("hifi_mode_lite", lang), callback_data="hifi:lite"),
            ]
        )
        if data.hifi.is_manual():
            rows.extend(hifi_param_buttons(data.hifi, lang))

    if supports_codec(data.media_type):
        short = get_codec(data.codec)["short"]
        rows.append([
            InlineKeyboardButton(
                f"{t('btn_codec', lang)}: {short}", callback_data="codec_menu"
            )
        ])
        rows.append([
            InlineKeyboardButton(
                t("btn_msvideo_glitch", lang), callback_data="msvideo_glitch"
            )
        ])

    if supports_bass(data.media_type):
        rows.append([InlineKeyboardButton(f"{t('btn_bass', lang)} {on_str if data.bass else off_str}", callback_data="toggle_bass")])
    rows.append([InlineKeyboardButton(f"{t('btn_dist', lang)} {on_str if data.dist else off_str}", callback_data="toggle_dist")])
    if supports_pixelation(data.media_type):
        rows.append([InlineKeyboardButton(f"{t('btn_pix', lang)} {on_str if data.pix else off_str}", callback_data="toggle_pix")])
    if supports_glitch(data.media_type):
        rows.append([InlineKeyboardButton(f"{t('btn_glitch', lang)} {on_str if data.glitch else off_str}", callback_data="toggle_glitch")])
    if supports_chew(data.media_type):
        rows.append([InlineKeyboardButton(f"{t('btn_chew', lang)} {on_str if data.chew else off_str}", callback_data="toggle_chew")])
    if supports_vol5000(data.media_type):
        rows.append([InlineKeyboardButton(f"{t('btn_vol5000', lang)} {on_str if data.vol5000 else off_str}", callback_data="toggle_vol5000")])
    rows.append([InlineKeyboardButton(t("btn_custom", lang), callback_data="custom")])
    rows.append([InlineKeyboardButton(t("btn_ultra", lang), callback_data="ultra")])
    if supports_aac_flanger(data.media_type):
        rows.append([InlineKeyboardButton(t("btn_aac_flanger", lang), callback_data="aacflanger")])
    if supports_dtunizer(data.media_type):
        rows.append([InlineKeyboardButton(t("btn_dtunizer", lang), callback_data="dtunizer")])
    if supports_sstv(data.media_type):
        rows.append([InlineKeyboardButton(t("btn_sstv", lang), callback_data="sstv")])
        rows.append([
            InlineKeyboardButton(
                t("btn_sstv_arthouse", lang), callback_data="sstv_arthouse"
            )
        ])
    rows.append([InlineKeyboardButton(t("btn_dumbphone", lang), callback_data="dumbphone")])
    rows.append([InlineKeyboardButton(t("btn_lobit", lang), callback_data="lobit")])
    rows.append([InlineKeyboardButton(t("btn_process", lang), callback_data="process")])

    return InlineKeyboardMarkup(rows)


def codec_keyboard(data, lang):
    rows = []
    buttons = []
    for key, codec in CODECS.items():
        mark = " ✅" if data.codec == key else ""
        buttons.append(
            InlineKeyboardButton(
                f"{codec['name']}{mark}", callback_data=f"codec:{key}"
            )
        )
    for start in range(0, len(buttons), 2):
        rows.append(buttons[start:start + 2])
    rows.append([InlineKeyboardButton(t("btn_back", lang), callback_data="codec_back")])
    return InlineKeyboardMarkup(rows)


class CustomStep:
    def __init__(self, key, prompt, parser):
        self.key = key
        self.prompt = prompt
        self.parser = parser


def survey_keyboard(lang):
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(t("btn_survey_back", lang), callback_data="custom_back"),
                InlineKeyboardButton(t("btn_survey_fwd", lang), callback_data="custom_fwd"),
                InlineKeyboardButton(t("btn_survey_cancel", lang), callback_data="custom_cancel"),
            ]
        ]
    )


def level_keyboard(lang):
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(t("btn_survey_cancel", lang), callback_data="custom_cancel")]]
    )


def parse_bool(s):
    if s.strip().lower() in ("1", "true", "да", "yes", "y", "on"):
        return "true"
    if s.strip().lower() in ("0", "false", "нет", "no", "n", "off"):
        return "false"
    raise ValueError("expected true/false")


def _float_range(lo, hi):
    def parser(s):
        v = float(s.strip())
        if not (lo <= v <= hi):
            raise ValueError(f"must be in {lo}..={hi}")
        return str(v)

    return parser


def _int_range(lo, hi):
    def parser(s):
        v = int(s.strip())
        if not (lo <= v <= hi):
            raise ValueError(f"must be in {lo}..={hi}")
        return str(v)

    return parser


parse_hifi_gamma = _float_range(0.5, 2.0)
parse_hifi_contrast = _float_range(0.5, 2.0)
parse_hifi_saturation = _float_range(0.5, 2.5)
parse_hifi_sharpness = _float_range(0.0, 2.0)
parse_hifi_denoise = _float_range(0.0, 6.0)

parse_fps = _int_range(1, 240)
parse_pix_deg = _int_range(2, 256)
parse_bass_deg = _float_range(0.1, 100.0)
parse_dist = _float_range(0.1, 100.0)


def parse_scope(s):
    val = s.strip().lower()
    if val in ("audio", "video", "both"):
        return val
    raise ValueError("expected audio/video/both")


def parse_bitrate(s):
    match = re.match(r"^(\d+)([kKmM]?)$", s.strip())
    if not match:
        raise ValueError("bitrate expected (e.g. 800k, 1M)")
    value = int(match.group(1))
    unit = match.group(2).lower()
    if value <= 0:
        raise ValueError("bitrate must be positive")
    if (unit == "m" and value > 100) or (unit != "m" and value > 100000):
        raise ValueError("bitrate too high")
    return f"{value}{unit or 'k'}"


def build_custom_steps(media_type, _lang=""):
    if media_type in ("video", "video_note"):
        return [
            CustomStep("vbitrate", "prompt_vbitrate", parse_bitrate),
            CustomStep("abitrate", "prompt_abitrate", parse_bitrate),
            CustomStep("fps", "prompt_fps", parse_fps),
            CustomStep("dist", "prompt_dist", parse_bool),
            CustomStep("dist_scope", "prompt_dist_scope", parse_scope),
            CustomStep("dist_audio", "prompt_dist_audio", parse_dist),
            CustomStep("dist_video", "prompt_dist_video", parse_dist),
            CustomStep("bass", "prompt_bass", parse_bool),
            CustomStep("bass_deg", "prompt_bass_deg", parse_bass_deg),
            CustomStep("pix", "prompt_pix", parse_bool),
            CustomStep("pix_deg", "prompt_pix_deg", parse_pix_deg),
        ]
    if media_type == "audio":
        return [
            CustomStep("abitrate", "prompt_abitrate", parse_bitrate),
            CustomStep("dist", "prompt_dist", parse_bool),
            CustomStep("dist_audio", "prompt_dist_audio", parse_dist),
            CustomStep("bass", "prompt_bass", parse_bool),
            CustomStep("bass_deg", "prompt_bass_deg", parse_bass_deg),
        ]
    if media_type == "voice":
        return [
            CustomStep("dist", "prompt_dist", parse_bool),
            CustomStep("dist_audio", "prompt_dist_audio", parse_dist),
            CustomStep("bass", "prompt_bass", parse_bool),
            CustomStep("bass_deg", "prompt_bass_deg", parse_bass_deg),
        ]
    if media_type == "photo":
        return [
            CustomStep("dist", "prompt_dist", parse_bool),
            CustomStep("dist_video", "prompt_dist_video", parse_dist),
            CustomStep("pix", "prompt_pix", parse_bool),
            CustomStep("pix_deg", "prompt_pix_deg", parse_pix_deg),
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
