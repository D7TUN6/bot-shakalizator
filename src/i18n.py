import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict

SUPPORTED_LANGS = {
    "ru": "русский",
    "uk": "українська",
    "be": "беларуская",
    "en": "english",
    "de": "deutsch",
    "fr": "français",
    "it": "italiano",
    "nl": "nederlands",
}

LANG_FLAGS = [
    ("ru", "\U0001f1f7\U0001f1fa"),
    ("uk", "\U0001f1fa\U0001f1e6"),
    ("be", "\U0001f1e7\U0001f1fe"),
    ("en", "\U0001f1ec\U0001f1e7"),
    ("de", "\U0001f1e9\U0001f1ea"),
    ("fr", "\U0001f1eb\U0001f1f7"),
    ("it", "\U0001f1ee\U0001f1f9"),
    ("nl", "\U0001f1f3\U0001f1f1"),
]


def _find_locales_dir():
    candidates = [
        Path.cwd() / "locales",
        Path(__file__).parent.parent / "locales",
        Path("/bot/locales"),
    ]
    for c in candidates:
        if c.exists():
            return c
    raise FileNotFoundError(
        "locales directory not found. Tried CWD, exe dir, and /bot/locales. "
        "Set WorkingDirectory or place locales/ in one of these paths."
    )


_LOCALES_DIR = _find_locales_dir()
_cache: Dict[str, Dict[str, str]] = {}


def _load_lang(lang: str) -> Dict[str, str]:
    if lang in _cache:
        return _cache[lang]

    path = _LOCALES_DIR / f"{lang}.xml"
    try:
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        print(f"locale file not found: {path}")
        return {}

    strings: Dict[str, str] = {}
    try:
        root = ET.fromstring(content)
        for elem in root.iter("string"):
            key = elem.get("key", "")
            text = (elem.text or "").strip()
            if key:
                strings[key] = text
    except ET.ParseError as e:
        print(f"xml parse error for {lang}: {e}")

    _cache[lang] = strings
    return strings


def t(key: str, lang: str) -> str:
    return t_fmt(key, lang, [])


def t_fmt(key: str, lang: str, args: list) -> str:
    strings = _load_lang(lang)
    val = strings.get(key)
    for fallback in ("en", "ru"):
        if val is None and lang != fallback:
            val = _load_lang(fallback).get(key)
    if val is None:
        val = key

    val = val.replace("\\n", "\n")

    if not args:
        return val

    for k, v in args:
        val = val.replace("{" + k + "}", v)
    return val
