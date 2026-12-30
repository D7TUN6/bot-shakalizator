import logging
import shutil
from pathlib import Path

import numpy as np
from PIL import Image

from src.media import workpool
from src.media.shared import run_ffmpeg, run_ffprobe

logger = logging.getLogger(__name__)

SAMPLE_RATE = 8000
SAMPLES_PER_PIXEL = 8
FREQ_BLACK = 1500.0
FREQ_WHITE = 2300.0
FREQ_CENTER = (FREQ_BLACK + FREQ_WHITE) / 2.0
LUMA_DEVIATION = FREQ_WHITE - FREQ_BLACK
CHROMA_DEVIATION = 600.0
FREQ_NOISE_HZ = 60.0
SMOOTH_RADIUS = 2

PHOTO_MAX_SIDE = 1280
VIDEO_MAX_SIDE = 640
MAX_VIDEO_FRAMES = 240
VIDEO_WORK_BUDGET = 250_000_000
PHOTO_BAND_MIN_ROWS = 32
SSTV_CHUNK_ROWS = 32


def _box_filter(values, radius):
    if radius <= 0:
        return values
    width = 2 * radius + 1
    padded = np.pad(values, ((0, 0), (radius, radius)), mode="edge")
    acc = np.cumsum(padded, axis=1, dtype=np.float32)
    zero = np.zeros((acc.shape[0], 1), dtype=np.float32)
    acc = np.concatenate([zero, acc], axis=1)
    return (acc[:, width:] - acc[:, :-width]) / width


def _encode_channel(values, deviation, rng, noise_hz):
    height, width = values.shape
    freq = FREQ_CENTER + (values - 0.5) * deviation
    freq = np.repeat(freq, SAMPLES_PER_PIXEL, axis=1)
    freq = _box_filter(freq, SMOOTH_RADIUS)
    if noise_hz > 0.0:
        noise = rng.normal(0.0, noise_hz, freq.shape).astype(np.float32)
        freq = freq + noise
    phase = np.cumsum(
        freq * (2.0 * np.pi / SAMPLE_RATE), axis=1, dtype=np.float32
    )
    return np.sin(phase).astype(np.float32)


def _decode_channel(audio, deviation):
    height, length = audio.shape
    spectrum = np.fft.fft(audio, axis=1)
    mask = np.zeros(length, dtype=np.float32)
    mask[0] = 1.0
    if length % 2 == 0:
        mask[1:length // 2] = 2.0
        mask[length // 2] = 1.0
    else:
        mask[1:(length + 1) // 2] = 2.0
    analytic = np.fft.ifft(spectrum * mask[None, :], axis=1)
    phase = np.unwrap(np.angle(analytic), axis=1)
    inst = np.diff(phase, axis=1) * (SAMPLE_RATE / (2.0 * np.pi))
    inst = np.concatenate([inst[:, :1], inst], axis=1)
    width = length // SAMPLES_PER_PIXEL
    freq = inst[:, :width * SAMPLES_PER_PIXEL].reshape(
        height, width, SAMPLES_PER_PIXEL
    ).mean(axis=2)
    values = (freq - FREQ_CENTER) / deviation + 0.5
    return np.clip(values, 0.0, 1.0)


def _row_jitter(values, rng, strength):
    height, width = values.shape
    if strength <= 0:
        return values
    shifts = rng.integers(-strength, strength + 1, size=height)
    glitch = rng.random(height) < 0.03
    if glitch.any():
        extra = rng.integers(
            -max(2, width // 8), max(2, width // 8) + 1, size=int(glitch.sum())
        )
        shifts[glitch] += extra
    columns = (np.arange(width)[None, :] - shifts[:, None]) % width
    return np.take_along_axis(values, columns, axis=1)


def _shift(values, offset):
    if offset == 0:
        return values
    return np.roll(values, offset, axis=1)


def _scanlines(values, rng):
    height, width = values.shape
    gain = np.ones((height, 1), dtype=np.float32)
    gain[1::2] = 0.93
    gain += rng.normal(0.0, 0.015, (height, 1)).astype(np.float32)
    return np.clip(values * gain, 0.0, 1.0)


def _to_ycbcr(rgb):
    red = rgb[..., 0]
    green = rgb[..., 1]
    blue = rgb[..., 2]
    luma = 0.299 * red + 0.587 * green + 0.114 * blue
    cb = 0.5 + (blue - luma) * 0.564
    cr = 0.5 + (red - luma) * 0.713
    return (
        np.clip(luma, 0.0, 1.0),
        np.clip(cb, 0.0, 1.0),
        np.clip(cr, 0.0, 1.0),
    )


def _from_ycbcr(luma, cb, cr):
    red = luma + 1.402 * (cr - 0.5)
    green = luma - 0.344136 * (cb - 0.5) - 0.714136 * (cr - 0.5)
    blue = luma + 1.772 * (cb - 0.5)
    return np.clip(np.stack([red, green, blue], axis=-1), 0.0, 1.0)


def _apply_sstv_chunk(rgb, arthouse=False, seed=0):
    rng = np.random.default_rng(seed)
    luma, cb, cr = _to_ycbcr(rgb)

    if arthouse:
        encoded = [
            _encode_channel(rgb[..., 0], LUMA_DEVIATION, rng, FREQ_NOISE_HZ),
            _encode_channel(rgb[..., 1], LUMA_DEVIATION, rng, FREQ_NOISE_HZ),
            _encode_channel(rgb[..., 2], LUMA_DEVIATION, rng, FREQ_NOISE_HZ),
        ]
        wrong = [
            _decode_channel(encoded[0], LUMA_DEVIATION),
            _decode_channel(encoded[1], CHROMA_DEVIATION),
            _decode_channel(encoded[2], CHROMA_DEVIATION),
        ]
        luma, cb, cr = wrong
    else:
        encoded = [
            _encode_channel(luma, LUMA_DEVIATION, rng, FREQ_NOISE_HZ),
            _encode_channel(cb, CHROMA_DEVIATION, rng, FREQ_NOISE_HZ),
            _encode_channel(cr, CHROMA_DEVIATION, rng, FREQ_NOISE_HZ),
        ]
        luma = _decode_channel(encoded[0], LUMA_DEVIATION)
        cb = _decode_channel(encoded[1], CHROMA_DEVIATION)
        cr = _decode_channel(encoded[2], CHROMA_DEVIATION)

    strength = 4 if arthouse else 2
    luma = _row_jitter(luma, rng, strength)
    cb = _row_jitter(cb, rng, strength)
    cr = _row_jitter(cr, rng, strength)

    if arthouse:
        cb = _shift(cb, -5)
        cr = _shift(cr, 4)
    else:
        cb = _shift(cb, 2)
        cr = _shift(cr, -1)

    luma = _scanlines(luma, rng)
    return _from_ycbcr(luma, cb, cr)


def apply_sstv_array(rgb, arthouse=False, seed=0):
    result = np.empty(rgb.shape, dtype=np.float32)
    for index, start in enumerate(range(0, rgb.shape[0], SSTV_CHUNK_ROWS)):
        stop = min(start + SSTV_CHUNK_ROWS, rgb.shape[0])
        result[start:stop] = _apply_sstv_chunk(rgb[start:stop], arthouse, seed + index)
    return result


def apply_sstv_image(img, arthouse=False, seed=0, max_side=PHOTO_MAX_SIDE):
    image = img.convert("RGB")
    width, height = image.size
    scale = min(1.0, max_side / max(width, height))
    if scale < 1.0:
        new_w = max(2, int(round(width * scale)))
        new_h = max(2, int(round(height * scale)))
        image = image.resize((new_w, new_h), Image.BILINEAR)
    array = np.asarray(image, dtype=np.float32) / 255.0
    result = apply_sstv_array(array, arthouse=arthouse, seed=seed)
    return Image.fromarray(
        np.clip(result * 255.0, 0.0, 255.0).round().astype(np.uint8), "RGB"
    )


def _load_photo_array(src, max_side):
    image = Image.open(src)
    image.load()
    image = image.convert("RGB")
    width, height = image.size
    scale = min(1.0, max_side / max(width, height))
    if scale < 1.0:
        new_w = max(2, int(round(width * scale)))
        new_h = max(2, int(round(height * scale)))
        image = image.resize((new_w, new_h), Image.BILINEAR)
    return np.asarray(image, dtype=np.float32) / 255.0


def _apply_band(item):
    array, arthouse, seed = item
    return apply_sstv_array(array, arthouse=arthouse, seed=seed)


def _save_photo_array(array, out_path):
    result = np.clip(array * 255.0, 0.0, 255.0).round().astype(np.uint8)
    image = Image.fromarray(result, "RGB")
    temp_path = out_path.with_name(out_path.stem + ".sstv.jpg")
    image.save(temp_path, "JPEG", quality=88)
    temp_path.replace(out_path)


def _photo_bands(height):
    if workpool.WORKERS <= 1 or height < PHOTO_BAND_MIN_ROWS * 2:
        return 1
    return min(workpool.WORKERS, max(1, height // PHOTO_BAND_MIN_ROWS))


async def process_sstv_photo(src, out, arthouse=False):
    array = await workpool.run(_load_photo_array, src, PHOTO_MAX_SIDE)
    count = _photo_bands(array.shape[0])
    if count <= 1:
        result = await workpool.run(apply_sstv_array, array, arthouse, 0)
    else:
        bounds = np.linspace(0, array.shape[0], count + 1, dtype=int)
        band_items = [
            (array[bounds[index]:bounds[index + 1]], arthouse, index)
            for index in range(count)
        ]
        parts = await workpool.map_async(_apply_band, band_items)
        result = np.concatenate(parts, axis=0)
    await workpool.run(_save_photo_array, result, Path(out))


async def _probe_video(src):
    info = await run_ffprobe(
        [
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height,avg_frame_rate",
            "-of", "csv=p=0",
            str(src),
        ]
    )
    parts = info.decode("utf-8", errors="replace").strip().split(",")
    if len(parts) < 3:
        raise RuntimeError("cannot parse video stream")
    width = int(parts[0].strip())
    height = int(parts[1].strip())
    rate = parts[2].strip()
    try:
        if "/" in rate:
            num, den = rate.split("/", 1)
            fps = float(num) / float(den) if float(den) else 25.0
        else:
            fps = float(rate) if rate else 25.0
    except (ValueError, ZeroDivisionError):
        fps = 25.0
    if fps <= 0:
        fps = 25.0

    duration_raw = await run_ffprobe(
        [
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "csv=p=0",
            str(src),
        ]
    )
    try:
        duration = float(duration_raw.decode("utf-8", errors="replace").strip())
    except ValueError:
        duration = 0.0
    return width, height, fps, duration


async def _has_audio(src):
    try:
        out = await run_ffprobe(
            [
                "-v", "error",
                "-select_streams", "a:0",
                "-show_entries", "stream=index",
                "-of", "csv=p=0",
                str(src),
            ]
        )
    except Exception:
        return False
    return bool(out.strip())


def _target_size(width, height, max_side):
    scale = min(1.0, max_side / max(width, height))
    target_w = max(2, int(round(width * scale)))
    target_h = max(2, int(round(height * scale)))
    target_w -= target_w % 2
    target_h -= target_h % 2
    return max(2, target_w), max(2, target_h)


def _choose_fps(duration, source_fps, frame_w, frame_h):
    source_fps = max(0.1, source_fps)
    if duration <= 0:
        return min(source_fps, float(MAX_VIDEO_FRAMES))
    by_frames = MAX_VIDEO_FRAMES / duration
    work_per_frame = frame_w * frame_h * SAMPLES_PER_PIXEL * 3
    by_work = VIDEO_WORK_BUDGET / (work_per_frame * duration)
    return max(0.1, min(source_fps, by_frames, by_work))


def _process_frame(item):
    index, path, arthouse = item
    image = Image.open(path).convert("RGB")
    result = apply_sstv_image(
        image,
        arthouse=arthouse,
        seed=index,
        max_side=VIDEO_MAX_SIDE,
    )
    result.save(path.with_suffix(".png"), "PNG")
    try:
        path.unlink()
    except OSError:
        pass


async def _process_frames(files, arthouse):
    items = [(index, path, arthouse) for index, path in enumerate(files)]
    await workpool.map_async(_process_frame, items)


async def process_sstv_video(src, workspace, arthouse=False):
    width, height, source_fps, duration = await _probe_video(src)
    target_w, target_h = _target_size(width, height, VIDEO_MAX_SIDE)
    fps = _choose_fps(duration, source_fps, target_w, target_h)

    frames_dir = workspace.file("sstv_frames")
    if frames_dir.exists():
        shutil.rmtree(frames_dir, ignore_errors=True)
    frames_dir.mkdir(parents=True, exist_ok=True)

    await run_ffmpeg(
        [
            "ffmpeg", "-y",
            "-i", str(src),
            "-vf", f"fps={fps:.6f},scale={target_w}:{target_h}:flags=bilinear",
            "-frames:v", str(MAX_VIDEO_FRAMES),
            "-an",
            "-q:v", "2",
            str(frames_dir / "%06d.jpg"),
        ]
    )

    files = sorted(frames_dir.glob("*.jpg"))
    if not files:
        raise RuntimeError("no video frames extracted for SSTV")

    await _process_frames(files, arthouse)

    out = workspace.file("sstv.mp4")
    has_audio = await _has_audio(src)
    cmd = [
        "ffmpeg", "-y",
        "-framerate", f"{fps:.6f}",
        "-i", str(frames_dir / "%06d.png"),
    ]
    if has_audio:
        cmd.extend([
            "-i", str(src),
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:a", "aac",
            "-b:a", "96k",
        ])
    else:
        cmd.extend(["-map", "0:v:0"])
    cmd.extend([
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "20",
        "-pix_fmt", "yuv420p",
    ])
    if has_audio:
        cmd.append("-shortest")
    cmd.extend(["-movflags", "+faststart", str(out)])
    await run_ffmpeg(cmd)

    shutil.rmtree(frames_dir, ignore_errors=True)
    return out
