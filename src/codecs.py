DEFAULT_CODEC = "h264"

CODECS = {
    "h264": {
        "name": "H.264 (standard)",
        "short": "H.264",
        "codec": "libx264",
        "ext": ".mp4",
        "pix_fmt": "yuv420p",
        "audio_codec": "aac",
        "mod4": False,
        "min_dim": 2,
    },
    "h263p": {
        "name": "H.263+ (h263p)",
        "short": "H.263+",
        "codec": "h263p",
        "ext": ".avi",
        "pix_fmt": "yuv420p",
        "audio_codec": "libmp3lame",
        "mod4": True,
        "min_dim": 16,
    },
    "huffyuv": {
        "name": "HuffYUV",
        "short": "HuffYUV",
        "codec": "huffyuv",
        "ext": ".avi",
        "pix_fmt": "yuv422p",
        "audio_codec": "libmp3lame",
        "mod4": False,
        "min_dim": 4,
    },
    "utvideo": {
        "name": "Ut Video",
        "short": "UtVideo",
        "codec": "utvideo",
        "ext": ".mkv",
        "pix_fmt": "yuv420p",
        "audio_codec": "aac",
        "mod4": False,
        "min_dim": 4,
    },
    "asv2": {
        "name": "ASUS Video 2",
        "short": "ASV2",
        "codec": "asv2",
        "ext": ".avi",
        "pix_fmt": "yuv420p",
        "audio_codec": "libmp3lame",
        "mod4": True,
        "min_dim": 16,
    },
    "wmv1": {
        "name": "WMV v1",
        "short": "WMV v1",
        "codec": "wmv1",
        "ext": ".wmv",
        "pix_fmt": "yuv420p",
        "audio_codec": "libmp3lame",
        "mod4": False,
        "min_dim": 8,
    },
    "msvideo1": {
        "name": "MS Video 1 (AVI)",
        "short": "MSVid1 AVI",
        "codec": "msvideo1",
        "ext": ".avi",
        "pix_fmt": "rgb555le",
        "audio_codec": "libmp3lame",
        "mod4": True,
        "min_dim": 16,
    },
    "msvideo1_mp4": {
        "name": "MS Video 1 → MP4 (Telegram)",
        "short": "MSVid1→MP4",
        "codec": "msvideo1",
        "ext": ".mp4",
        "pix_fmt": "rgb555le",
        "audio_codec": "libmp3lame",
        "mod4": True,
        "min_dim": 16,
        "wrap_mp4": True,
    },
}

VIDEO_CODEC_KEYS = tuple(CODECS)


def get_codec(key):
    return CODECS.get(key or DEFAULT_CODEC, CODECS[DEFAULT_CODEC])


def codec_ext(key):
    return get_codec(key)["ext"]
