import asyncio
import logging
import re
from pathlib import Path

from src.codecs import get_codec
from src.config import (
    clamp,
    FFMPEG_LIMIT,
    level_to_t,
    lerp,
    snap_aac_sample_rate,
    USE_VAAPI,
    VAAPI_DEVICE,
)
from src.effects import glitch_video_bsf
from src.media import workpool
from src.media.shared import (
    DTUNIZER_PALETTE,
    build_audio_filters,
    run_ffmpeg,
    run_ffprobe,
    video_soft_filters,
    TempWorkspace,
)
from src.media.sstv import process_sstv_video

logger = logging.getLogger(__name__)


def normalize(value, default):
    bitrate = value if value is not None else default
    if not bitrate.endswith(("k", "K", "m", "M")):
        return f"{bitrate}k"
    return bitrate


def _align_up(value, align, minimum):
    value = max(int(value), int(minimum), 1)
    remainder = value % align
    if remainder:
        value += align - remainder
    return value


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


async def has_audio_stream(path):
    cmd = [
        "ffprobe",
        "-v", "error",
        "-select_streams", "a:0",
        "-show_entries", "stream=index",
        "-of", "csv=p=0",
        str(path),
    ]
    try:
        stdout = await run_ffmpeg(cmd)
    except Exception:
        return False
    return bool(stdout.strip())


def _video_filter(codec, scale_w, scale_h, res_w, res_h, fps, soft):
    align = 4 if codec.get("mod4") else 2
    min_dim = codec.get("min_dim", 2)
    pad_w = _align_up(res_w, align, min_dim)
    pad_h = _align_up(res_h, align, min_dim)

    parts = [
        f"scale={scale_w}:{scale_h}:force_original_aspect_ratio=decrease",
        "setsar=1",
        f"fps={fps}",
        f"scale={pad_w}:{pad_h}:force_original_aspect_ratio=decrease",
        f"pad={pad_w}:{pad_h}:(ow-iw)/2:(oh-ih)/2",
    ]
    parts.extend(soft)
    parts.append(f"format={codec['pix_fmt']}")
    return ",".join(parts), pad_w, pad_h


def _audio_params(data, codec, level, sample_rate, audio_bitrate, has_audio):
    if not has_audio:
        return ["-an"]
    audio_codec = codec["audio_codec"]
    if audio_codec == "libmp3lame":
        kbps = int(re.sub(r"\D", "", audio_bitrate) or 8)
        audio_bitrate = f"{max(8, kbps)}k"
    af = build_audio_filters(data, sample_rate, level)
    return [
        "-af", ",".join(af),
        "-c:a", audio_codec,
        "-b:a", audio_bitrate,
        "-ar", str(sample_rate),
        "-ac", "1",
    ]


DTUNIZER_MIN_SPLIT_SECONDS = 4.0
DTUNIZER_MIN_SEGMENT_SECONDS = 2.0
DTUNIZER_MAX_SEGMENTS = 4


async def _video_duration(src):
    try:
        raw = await run_ffprobe(
            [
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "csv=p=0",
                str(src),
            ]
        )
        return max(0.0, float(raw.decode("utf-8", errors="replace").strip()))
    except (OSError, ValueError, RuntimeError):
        return 0.0


def _dtunizer_cmd(src, out, start=None, length=None, with_audio=False):
    cmd = ["ffmpeg", "-y"]
    if start is not None:
        cmd.extend(["-ss", f"{start:.3f}", "-t", f"{length:.3f}"])
    cmd.extend([
        "-i", str(src),
        "-i", str(DTUNIZER_PALETTE),
        "-filter_complex", "[0:v:0][1:v:0]paletteuse,format=yuv420p[v]",
        "-map", "[v]",
    ])
    if with_audio:
        cmd.extend(["-map", "0:a:0", "-c:a", "aac", "-b:a", "96k"])
    else:
        cmd.append("-an")
    cmd.extend([
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(out),
    ])
    return cmd


async def _dtunizer_video_single(src, out, has_audio):
    await run_ffmpeg(_dtunizer_cmd(src, out, with_audio=has_audio))
    return out


async def _dtunizer_video_segmented(src, workspace, duration, has_audio):
    if workpool.WORKERS < 2 or duration < DTUNIZER_MIN_SPLIT_SECONDS:
        return None

    count = min(
        workpool.WORKERS,
        DTUNIZER_MAX_SEGMENTS,
        FFMPEG_LIMIT,
        max(1, int(duration / DTUNIZER_MIN_SEGMENT_SECONDS)),
    )
    if count < 2:
        return None

    segment_length = duration / count
    segments = []
    segment_tasks = []
    for index in range(count):
        start = segment_length * index
        length = segment_length if index < count - 1 else max(
            0.1, duration - start
        )
        path = workspace.file(f"dtunize_{index}.mp4")
        segments.append(path)
        segment_tasks.append(
            run_ffmpeg(_dtunizer_cmd(src, path, start=start, length=length))
        )

    try:
        await asyncio.gather(*segment_tasks)
    except Exception as exc:
        logger.warning(
            "segmented dtunizer failed, using one pass: %s", exc
        )
        for path in segments:
            try:
                path.unlink()
            except OSError:
                pass
        return None

    concat_list = workspace.file("dtunize_concat.txt")
    concat_list.write_text(
        "".join(f"file '{path.as_posix()}'\n" for path in segments),
        encoding="utf-8",
    )

    out = workspace.file("dtunized.mp4")
    cmd = [
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_list),
    ]
    if has_audio:
        cmd.extend([
            "-i", str(src),
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:a", "aac",
            "-b:a", "96k",
            "-shortest",
        ])
    else:
        cmd.extend(["-map", "0:v:0", "-an"])
    cmd.extend([
        "-c:v", "copy",
        "-movflags", "+faststart",
        str(out),
    ])

    try:
        await run_ffmpeg(cmd)
    except Exception as exc:
        logger.warning(
            "dtunizer concat failed, using one pass: %s", exc
        )
        return None
    finally:
        for path in segments:
            try:
                path.unlink()
            except OSError:
                pass
        try:
            concat_list.unlink()
        except OSError:
            pass

    return out


async def _dtunizer_video(src, workspace):
    out = workspace.file("dtunized.mp4")
    has_audio = await has_audio_stream(src)
    duration = await _video_duration(src)
    result = await _dtunizer_video_segmented(
        src, workspace, duration, has_audio
    )
    if result is not None:
        return result
    return await _dtunizer_video_single(src, out, has_audio)


async def _preprocess_video(src, data, workspace):
    current = src
    if getattr(data, "dtunizer", False):
        current = await _dtunizer_video(current, workspace)
    if getattr(data, "sstv", False) or getattr(data, "sstv_arthouse", False):
        current = await process_sstv_video(
            current,
            workspace,
            arthouse=bool(getattr(data, "sstv_arthouse", False)),
        )
    return current


async def process_video(src, data, is_video_note, out):
    workspace = TempWorkspace(
        Path(data.req_dir) if data.req_dir else Path(src).parent
    )
    src = await _preprocess_video(Path(src), data, workspace)

    level = data.level
    t = level_to_t(level)
    codec = get_codec(getattr(data, "codec", "h264"))
    codec_key = getattr(data, "codec", "h264")
    wrap_mp4 = bool(codec.get("wrap_mp4"))

    crf = int(clamp(lerp(30.0, 51.0, t), 0.0, 51.0))
    if getattr(data, "crf", None) is not None:
        crf = int(clamp(float(data.crf), 0.0, 51.0))
    qp = int(clamp(lerp(30.0, 51.0, t), 0.0, 51.0))
    fps = data.fps if data.fps is not None else int(clamp(lerp(20.0, 5.0, t), 1.0, 60.0))
    vbitrate = normalize(
        data.vbitrate,
        f"{int(clamp(lerp(500.0, 32.0, t), 16.0, 4000.0))}k",
    )
    audio_bitrate = normalize(
        data.abitrate,
        f"{int(clamp(lerp(64.0, 8.0, t), 16.0, 320.0))}k",
    )
    sample_rate = snap_aac_sample_rate(int(clamp(lerp(44100.0, 8000.0, t), 8000.0, 48000.0)))
    if getattr(data, "audio_rate", None) is not None:
        sample_rate = int(data.audio_rate)
    if getattr(data, "chew", False):
        sample_rate = 8000
        audio_bitrate = "8k"

    orig_w, orig_h = await get_video_dimensions(src)

    res_w = data.res_w if data.res_w is not None else orig_w
    res_h = data.res_h if data.res_h is not None else orig_h

    if is_video_note:
        if getattr(data, "scale_w", None) is not None:
            size = max(16, min(640, int(data.scale_w)))
        elif level >= 6:
            size = 96
        elif level >= 3:
            size = 160
        else:
            size = 240
        scale_w, scale_h = size, size
        res_w, res_h = size, size
    else:
        scale_w = int(clamp(lerp(1280.0, 96.0, t), 32.0, 7680.0))
        scale_h = int(clamp(lerp(720.0, 96.0, t), 32.0, 7680.0))
        if getattr(data, "scale_w", None) is not None:
            scale_w = int(data.scale_w)
            scale_h = (
                int(data.scale_h)
                if getattr(data, "scale_h", None) is not None
                else -2
            )
            if data.res_w is None or data.res_h is None:
                res_w = scale_w
                if scale_h > 0:
                    res_h = scale_h
                else:
                    res_h = max(2, round(orig_h * res_w / orig_w))

    soft = video_soft_filters(data, res_w, res_h)
    has_audio = await has_audio_stream(src)
    audio_params = _audio_params(data, codec, level, sample_rate, audio_bitrate, has_audio)

    vf_cpu, pad_w, pad_h = _video_filter(
        codec, scale_w, scale_h, res_w, res_h, fps, soft
    )

    use_vaapi = USE_VAAPI and codec_key == "h264" and not getattr(data, "glitch", False)
    if use_vaapi:
        base_filters = (
            f"hwdownload,format=nv12,"
            f"scale={scale_w}:{scale_h}:force_original_aspect_ratio=decrease,"
            f"setsar=1,fps={fps},"
            f"scale={pad_w}:{pad_h}:force_original_aspect_ratio=decrease,"
            f"pad={pad_w}:{pad_h}:(ow-iw)/2:(oh-ih)/2"
        )
        if soft:
            vf_vaapi = f"{base_filters},{','.join(soft)},format=nv12,hwupload"
        else:
            vf_vaapi = f"{base_filters},format=nv12,hwupload"

        if data.vbitrate is not None:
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
            logger.warning("vaapi encode failed, falling back to cpu: %s", e)

    pass1_path = out
    if wrap_mp4:
        pass1_path = out.with_name(out.stem + "_pass1.avi")

    if codec_key == "h264":
        venc_cpu = [
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-crf", str(crf),
            "-pix_fmt", "yuv420p",
        ]
        if data.vbitrate is not None or level >= 7:
            venc_cpu.extend(["-maxrate", vbitrate, "-bufsize", vbitrate])
    else:
        venc_cpu = [
            "-c:v", codec["codec"],
            "-pix_fmt", codec["pix_fmt"],
        ]
        if codec_key not in ("huffyuv", "utvideo"):
            venc_cpu.extend([
                "-b:v", vbitrate,
                "-maxrate", vbitrate,
                "-bufsize", vbitrate,
            ])

    cmd_cpu = (
        ["ffmpeg", "-y", "-i", str(src)]
        + ["-vf", vf_cpu]
        + venc_cpu
        + audio_params
    )
    if getattr(data, "glitch", False):
        cmd_cpu.extend(["-bsf:v", glitch_video_bsf(codec_key, wrap_mp4)])
    if codec["ext"] == ".mp4" and not wrap_mp4:
        cmd_cpu.extend(["-movflags", "+faststart"])
    cmd_cpu.append(str(pass1_path))

    await run_ffmpeg(cmd_cpu)

    if not wrap_mp4:
        return

    cmd_wrap = [
        "ffmpeg", "-y",
        "-err_detect", "ignore_err",
        "-fflags", "+genpts+igndts",
        "-i", str(pass1_path),
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
        "-c:v", "libx264",
        "-crf", "24",
        "-preset", "ultrafast",
        "-movflags", "+faststart",
    ]
    if has_audio:
        cmd_wrap.extend(["-c:a", "aac", "-b:a", "24k", "-ar", "8000", "-ac", "1"])
    else:
        cmd_wrap.append("-an")
    cmd_wrap.append(str(out))

    await run_ffmpeg(cmd_wrap)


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
