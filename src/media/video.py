from pathlib import Path

from src.config import clamp, level_to_t, lerp, snap_aac_sample_rate, USE_VAAPI, VAAPI_DEVICE
from src.media.shared import build_audio_filters, run_ffmpeg, video_soft_filters


def normalize(value, default):
    bitrate = value if value is not None else default
    if not bitrate.endswith(("k", "K", "m", "M")):
        return f"{bitrate}k"
    return bitrate


async def get_video_dimensions(path):
    cmd = [
        "ffprobe",
        "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height",
        "-of", "csv=p=0",
        str(path),
    ]
    stdout = await run_ffmpeg(cmd)
    s = stdout.decode("utf-8", errors="replace").strip()
    parts = s.split(",")
    if len(parts) < 2:
        raise RuntimeError("cannot parse video dimensions")
    w = int(parts[0].strip())
    h = int(parts[1].strip())
    return (w, h)


async def process_video(src, data, is_video_note, out):
    level = data.level
    t = level_to_t(level)
    crf = int(clamp(lerp(30.0, 51.0, t), 0.0, 51.0))
    qp = int(clamp(lerp(30.0, 51.0, t), 0.0, 51.0))
    fps = data.fps if data.fps is not None else int(clamp(lerp(20.0, 5.0, t), 1.0, 60.0))
    audio_bitrate = normalize(
        data.abitrate,
        f"{int(clamp(lerp(64.0, 8.0, t), 16.0, 320.0))}k",
    )
    sample_rate = snap_aac_sample_rate(int(clamp(lerp(44100.0, 8000.0, t), 8000.0, 48000.0)))
    vbitrate = data.vbitrate

    orig_w, orig_h = await get_video_dimensions(src)

    if is_video_note:
        if level >= 6:
            size = 96
        elif level >= 3:
            size = 160
        else:
            size = 240
        scale_w, scale_h = size, size
    else:
        scale_w = int(clamp(lerp(1280.0, 96.0, t), 32.0, 7680.0))
        scale_h = int(clamp(lerp(720.0, 96.0, t), 32.0, 7680.0))

    res_w = data.res_w if data.res_w is not None else orig_w
    res_h = data.res_h if data.res_h is not None else orig_h

    soft = video_soft_filters(data, res_w, res_h)
    needs_soft = len(soft) > 0

    af = build_audio_filters(data, sample_rate, level)
    audio_params = [
        "-c:a", "aac",
        "-b:a", audio_bitrate,
        "-ar", str(sample_rate),
        "-ac", "1",
    ]
    if af:
        audio_params = ["-af", ",".join(af)] + audio_params

    vf_cpu = (
        f"scale={scale_w}:{scale_h}:force_original_aspect_ratio=decrease,"
        f"setsar=1,fps={fps},"
        f"scale={res_w}:{res_h}:force_original_aspect_ratio=decrease,"
        f"pad={res_w}:{res_h}:(ow-iw)/2:(oh-ih)/2"
    )
    if soft:
        vf_cpu = f"{vf_cpu},{','.join(soft)}"

    if vbitrate is not None:
        venc_cpu = [
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-b:v", vbitrate,
            "-pix_fmt", "yuv420p",
        ]
    else:
        venc_cpu = [
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-crf", str(crf),
            "-pix_fmt", "yuv420p",
        ]

    cmd_cpu = (
        ["ffmpeg", "-y", "-i", str(src)]
        + ["-vf", vf_cpu]
        + venc_cpu
        + audio_params
        + ["-movflags", "+faststart", str(out)]
    )

    if USE_VAAPI:
        base_filters = (
            f"hwdownload,format=nv12,"
            f"scale={scale_w}:{scale_h}:force_original_aspect_ratio=decrease,"
            f"setsar=1,fps={fps},"
            f"scale={res_w}:{res_h}:force_original_aspect_ratio=decrease,"
            f"pad={res_w}:{res_h}:(ow-iw)/2:(oh-ih)/2"
        )
        if needs_soft:
            vf_vaapi = f"{base_filters},{','.join(soft)},format=nv12,hwupload"
        else:
            vf_vaapi = f"{base_filters},format=nv12,hwupload"

        if vbitrate is not None:
            venc_vaapi = [
                "-c:v", "h264_vaapi",
                "-b:v", vbitrate,
                "-maxrate", vbitrate,
                "-bufsize", vbitrate,
            ]
        else:
            venc_vaapi = [
                "-c:v", "h264_vaapi",
                "-qp", str(qp),
                "-rc_mode", "CQP",
            ]

        cmd_vaapi = (
            ["ffmpeg", "-y",
             "-vaapi_device", VAAPI_DEVICE,
             "-hwaccel", "vaapi",
             "-hwaccel_output_format", "vaapi",
             "-i", str(src)]
            + ["-vf", vf_vaapi]
            + venc_vaapi
            + audio_params
            + ["-movflags", "+faststart", str(out)]
        )

        try:
            await run_ffmpeg(cmd_vaapi)
            return
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning("vaapi encode failed, falling back to cpu: %s", e)

    await run_ffmpeg(cmd_cpu)


async def dumbphone_video(src, out, data):
    level = data.level
    af = build_audio_filters(data, 22050, level)
    vf = video_soft_filters(data)
    vf.append("scale=176:144:force_original_aspect_ratio=decrease,pad=176:144:(ow-iw)/2:(oh-ih)/2")

    cmd = (
        ["ffmpeg", "-y", "-i", str(src)]
        + ["-vf", ",".join(vf)]
        + ["-r", "15"]
        + [
            "-c:v", "h263",
            "-b:v", "96k",
            "-maxrate", "128k",
            "-bufsize", "64k",
        ]
        + ["-af", ",".join(af)]
        + [
            "-c:a", "aac",
            "-b:a", "32k",
            "-ar", "22050",
            "-ac", "1",
        ]
        + ["-f", "3gp", str(out)]
    )

    await run_ffmpeg(cmd)


async def lobit_video(src, out, data):
    level = data.level
    af = build_audio_filters(data, 8000, level)
    vf = video_soft_filters(data)
    vf.append("scale=128:96:force_original_aspect_ratio=decrease,pad=128:96:(ow-iw)/2:(oh-ih)/2")

    cmd = (
        ["ffmpeg", "-y", "-i", str(src)]
        + ["-vf", ",".join(vf)]
        + ["-r", "10"]
        + [
            "-c:v", "h263",
            "-b:v", "32k",
            "-maxrate", "48k",
            "-bufsize", "32k",
        ]
        + ["-af", ",".join(af)]
        + [
            "-c:a", "libmp3lame",
            "-b:a", "8k",
            "-ar", "8000",
            "-ac", "1",
        ]
        + ["-f", "avi", str(out)]
    )

    await run_ffmpeg(cmd)
