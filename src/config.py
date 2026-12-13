import os
import shutil
import time
import xml.etree.ElementTree as ET
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path=PROJECT_ROOT / ".env"):
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("\"'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv()

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
if not BOT_TOKEN:
    raise SystemExit(
        "BOT_TOKEN is not set. Put it in the environment, in the unit's "
        "EnvironmentFile, or in .env next to main.py."
    )

TEMP_DIR = Path(os.environ.get("SHAKALIZATOR_TEMP_DIR") or
    f"{os.environ.get('XDG_CACHE_HOME', '/var/tmp')}/shakalizator")
TEMP_DIR.mkdir(parents=True, exist_ok=True)
CACHE_DIR = TEMP_DIR / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

TEMP_MAX_AGE = int(os.environ.get("SHAKALIZATOR_TEMP_MAX_AGE", "86400"))
CACHE_MAX_BYTES = int(os.environ.get("SHAKALIZATOR_CACHE_MAX_MB", "256")) * 1024 * 1024
CACHE_TTL = int(os.environ.get("SHAKALIZATOR_CACHE_TTL", "86400"))
FFMPEG_LIMIT = int(
    os.environ.get(
        "SHAKALIZATOR_FFMPEG_LIMIT",
        str(max(1, min(3, os.cpu_count() or 1))),
    )
)
FFMPEG_TIMEOUT = int(os.environ.get("SHAKALIZATOR_FFMPEG_TIMEOUT", "300"))
MAX_INPUT_BYTES = int(os.environ.get("SHAKALIZATOR_MAX_INPUT_MB", "2000")) * 1024 * 1024
MAX_OUTPUT_BYTES = int(os.environ.get("SHAKALIZATOR_MAX_OUTPUT_MB", "2000")) * 1024 * 1024
VAAPI_DEVICE = os.environ.get("SHAKALIZATOR_VAAPI_DEVICE", "/dev/dri/renderD128")
USE_VAAPI = os.environ.get("SHAKALIZATOR_USE_VAAPI", "1") == "1"

ADMIN_IDS = frozenset(
    int(value)
    for value in os.environ.get("SHAKALIZATOR_ADMIN_IDS", "").split(",")
    if value.strip().isdigit()
)
ADMIN_USERNAMES = frozenset(
    value.strip().lstrip("@").lower()
    for value in os.environ.get("SHAKALIZATOR_ADMIN_USERNAMES", "d7tun6").split(",")
    if value.strip()
)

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

def is_admin(user):
    if user is None:
        return False
    if user.id in ADMIN_IDS:
        return True
    username = (user.username or "").lstrip("@").lower()
    return bool(username) and username in ADMIN_USERNAMES

_REQUIRED_FILES = [
    "main.py",
    "src/codecs.py",
    "src/config.py",
    "src/db.py",
    "src/effects.py",
    "src/i18n.py",
    "src/ui.py",
    "src/handlers/__init__.py",
    "src/handlers/config_flow.py",
    "src/handlers/media_in.py",
    "src/handlers/process.py",
    "src/handlers/settings.py",
    "src/handlers/start.py",
    "src/media/__init__.py",
    "src/media/audio.py",
    "src/media/photo.py",
    "src/media/shared.py",
    "src/media/sstv.py",
    "src/media/video.py",
    "src/media/workpool.py",
    "assets/dtunizer_palette.png",
]


def _locale_keys(path):
    root = ET.parse(path).getroot()
    return {element.get("key") for element in root.iter("string") if element.get("key")}


def self_check():
    missing = [name for name in _REQUIRED_FILES if not (PROJECT_ROOT / name).is_file()]
    if missing:
        raise FileNotFoundError(
            "missing required source files: " + ", ".join(missing)
        )

    locales = PROJECT_ROOT / "locales"
    locale_files = sorted(locales.glob("*.xml"))
    if not locale_files:
        raise FileNotFoundError(f"no locale files found in {locales}")

    base_keys = _locale_keys(locales / "en.xml")
    incomplete = {}
    for path in locale_files:
        keys = _locale_keys(path)
        if keys != base_keys:
            incomplete[path.name] = sorted(base_keys - keys) + sorted(keys - base_keys)
    if incomplete:
        detail = "; ".join(
            f"{name}: {', '.join(keys)}" for name, keys in incomplete.items()
        )
        raise ValueError(f"locale key mismatch: {detail}")

    for binary in ("ffmpeg", "ffprobe"):
        if shutil.which(binary) is None:
            raise FileNotFoundError(f"{binary} is not on PATH")

    if not os.access(TEMP_DIR, os.W_OK):
        raise PermissionError(f"temp directory is not writable: {TEMP_DIR}")

    print("self-check passed")

def cleanup_stale_temp():
    now = int(time.time())
    if not TEMP_DIR.exists():
        return
    for entry in TEMP_DIR.iterdir():
        if not entry.is_dir():
            continue
        if len(entry.name) != 32 or any(c not in '0123456789abcdef' for c in entry.name):
            continue
        mtime = entry.stat().st_mtime
        if now - mtime > TEMP_MAX_AGE:
            shutil.rmtree(entry, ignore_errors=True)


def cleanup_cache():
    now = int(time.time())
    if not CACHE_DIR.exists():
        return
    for entry in CACHE_DIR.iterdir():
        try:
            if entry.is_file() and now - entry.stat().st_mtime > CACHE_TTL:
                entry.unlink()
        except OSError:
            pass
