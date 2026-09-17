import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, Optional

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
    if val is None and lang != "ru":
        val = _load_lang("ru").get(key)
    if val is None:
        val = key

    if not args:
        return val

    for k, v in args:
        val = val.replace("{" + k + "}", v)
    return val
