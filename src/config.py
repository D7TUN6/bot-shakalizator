import os
import time
import shutil
from pathlib import Path

BOT_TOKEN = os.environ["BOT_TOKEN"]

TEMP_DIR = Path(os.environ.get("SHAKALIZATOR_TEMP_DIR") or
    f"{os.environ.get('XDG_CACHE_HOME', '/var/tmp')}/shakalizator")
TEMP_DIR.mkdir(parents=True, exist_ok=True)

TEMP_MAX_AGE = int(os.environ.get("SHAKALIZATOR_TEMP_MAX_AGE", "86400"))
FFMPEG_LIMIT = int(os.environ.get("SHAKALIZATOR_FFMPEG_LIMIT", "1"))
FFMPEG_TIMEOUT = int(os.environ.get("SHAKALIZATOR_FFMPEG_TIMEOUT", "300"))
MAX_INPUT_BYTES = int(os.environ.get("SHAKALIZATOR_MAX_INPUT_MB", "2000")) * 1024 * 1024
MAX_OUTPUT_BYTES = int(os.environ.get("SHAKALIZATOR_MAX_OUTPUT_MB", "2000")) * 1024 * 1024
VAAPI_DEVICE = os.environ.get("SHAKALIZATOR_VAAPI_DEVICE", "/dev/dri/renderD128")
USE_VAAPI = os.environ.get("SHAKALIZATOR_USE_VAAPI", "1") == "1"

AAC_SAMPLE_RATES = [96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000]

def snap_aac_sample_rate(rate):
    return min(AAC_SAMPLE_RATES, key=lambda r: abs(r - rate))

def src_ext(media_type):
    return {"photo": ".jpg", "video": ".mp4", "video_note": ".mp4", "audio": ".mp3", "voice": ".ogg"}.get(media_type, ".bin")

def out_ext(media_type):
    return src_ext(media_type)

def safe_name(original, media_type):
    stem = Path(original).stem if original else media_type
    clean = ''.join(c for c in stem if c.isascii() and (c.isalnum() or c in ' -_'))[:80].strip()
    if not clean or clean in ('.', '..'):
        clean = media_type + out_ext(media_type)
    else:
        clean = clean + out_ext(media_type)
    return clean

def src_suffix(name, media_type):
    if name:
        ext = Path(name).suffix.lstrip('.')
        if ext and len(ext) <= 5 and ext.isascii() and ext.isalnum():
            return f".{ext.lower()}"
    return src_ext(media_type)

def clamp(v, lo, hi):
    return max(lo, min(hi, v))

def lerp(a, b, t):
    return a + (b - a) * t

def level_to_t(level):
    return (level - 1) / 9.0

def self_check():
    candidates = [
        Path.cwd() / "locales",
        Path(__file__).parent.parent / "locales",
        Path("/bot/locales"),
    ]
    if not any(p.exists() for p in candidates):
        tried = [str(p) for p in candidates]
        raise FileNotFoundError(f"required path 'locales' not found. Tried: {', '.join(tried)}")
    print("self-check passed")

def cleanup_stale_temp():
    now = int(time.time())
    if TEMP_DIR.exists():
        for entry in TEMP_DIR.iterdir():
            if entry.is_dir() and len(entry.name) == 32 and all(c in '0123456789abcdef' for c in entry.name):
                mtime = entry.stat().st_mtime
                if now - mtime > TEMP_MAX_AGE:
                    shutil.rmtree(entry, ignore_errors=True)
            if entry.is_file() and any(entry.name.startswith(p) for p in ['avatar_', 'thumb_', 'quote_']):
                mtime = entry.stat().st_mtime
                if now - mtime > TEMP_MAX_AGE:
                    entry.unlink(missing_ok=True)
