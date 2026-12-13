from pathlib import Path

from src.config import clamp, level_to_t, lerp
from src.media.shared import build_audio_filters, run_ffmpeg


def normalize_bitrate(value, default):
    bitrate = value if value is not None else default
    if not bitrate.endswith(("k", "K", "m", "M")):
        return f"{bitrate}k"
    return bitrate


async def _aac_flanger(src, data, out):
    aac_path = Path(out).with_suffix(".aac")
    af = build_audio_filters(data, 8000, data.level)
    await run_ffmpeg(
        [
            "ffmpeg", "-y",
            "-i", str(src),
            "-vn",
            "-af", ",".join(af),
            "-c:a", "aac",
            "-b:a", "1k",
            "-ac", "1",
            str(aac_path),
        ]
    )
    await run_ffmpeg(
        [
            "ffmpeg", "-y",
            "-i", str(aac_path),
            "-vn",
            "-c:a", "libvorbis",
            "-q:a", "0",
            "-ac", "1",
            str(out),
        ]
    )


async def process_audio(src, data, out):
    if getattr(data, "aac_flanger", False):
        await _aac_flanger(src, data, out)
        return

    level = data.level
    t = level_to_t(level)
    abitrate = normalize_bitrate(
        data.abitrate,
        f"{int(clamp(lerp(64.0, 8.0, t), 16.0, 320.0))}k",
    )
    sample_rate = int(clamp(lerp(22050.0, 8000.0, t), 8000.0, 48000.0))
    if getattr(data, "audio_rate", None) is not None:
        sample_rate = int(data.audio_rate)
    if getattr(data, "chew", False):
        sample_rate = 8000
        abitrate = "8k"

    af = build_audio_filters(data, sample_rate, level)
    is_voice = data.media_type == "voice"
    codec = "libopus" if is_voice else "libmp3lame"

    cmd = [
        "ffmpeg", "-y",
        "-i", str(src),
        "-vn",
        "-af", ",".join(af),
        "-c:a", codec,
        "-b:a", abitrate,
        str(out),
    ]
    await run_ffmpeg(cmd)


async def dumbphone_audio(src, out, data):
    af = build_audio_filters(data, 8000, data.level)
    cmd = [
        "ffmpeg", "-y",
        "-i", str(src),
        "-vn",
        "-af", ",".join(af),
        "-c:a", "aac",
        "-b:a", "32k",
        "-ar", "8000",
        "-ac", "1",
        str(out),
    ]
    await run_ffmpeg(cmd)


async def lobit_audio(src, out, data):
    af = build_audio_filters(data, 8000, data.level)
    cmd = [
        "ffmpeg", "-y",
        "-i", str(src),
        "-vn",
        "-af", ",".join(af),
        "-c:a", "libmp3lame",
        "-b:a", "8k",
        "-ar", "8000",
        "-ac", "1",
        str(out),
    ]
    await run_ffmpeg(cmd)
