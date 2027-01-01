"""
Project localization module for user-facing UI and console output.

English is the default user-facing language; Russian is an optional translation
selected through [app] language, LANGUAGE, or a project override.
Loads translations from config/translations.json (sections: meta, translations).
Fallback chain: active language -> default_lang -> !KEY!.
Plural resolution for t(key, count=n): `key.zero` for n = 0 when present, then
`key.<suffix>` for the active language, then the base key; `!KEY!` only when the
base key is absent from the catalog.

Usage:
    import logging

    from src.localization import t
    from src.logger import console_message

    console_message(logging.INFO, t("msg.items_found", count=5))
"""

import json
import locale
import os
import threading
from typing import Any

from src.config import PROJECT_ROOT, config

__all__ = ["init", "reload", "t"]

_LOCK = threading.Lock()
# Global translation cache; access only via t(), init(), and reload()
_CACHE: dict[str, str] = {}
_DEFAULT_LANG = "en"
_LANG = _DEFAULT_LANG


def _language_code(name: str) -> str:
    """Language part of a locale name: the code before the codeset and the modifier.

    `C`, `POSIX` and an empty name carry no language; `C.UTF-8` and `ru_RU.UTF-8`
    are cut to their language part.
    """
    code = name.split("@", 1)[0].split(".", 1)[0].strip().lower()
    if code in ("", "c", "posix"):
        return ""
    return code[:2]


def _detect_language() -> str:
    """Detect active language: config.ini [app] language -> LANGUAGE env -> locale -> en."""
    value = _language_code(config.get("app", "language", fallback=""))
    if value:
        return value
    env = _language_code(os.environ.get("LANGUAGE", "").split(":")[0])
    if env:
        return env
    try:
        code = locale.getlocale()[0] or ""
    except ValueError:
        code = ""
    return _language_code(code) or _DEFAULT_LANG


def _load(language: str) -> None:
    """Load translation dictionary into cache with fallback to default_lang."""
    path = PROJECT_ROOT / "config" / "translations.json"
    data: dict[str, Any] = {}
    if path.exists():
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    table = data.get("translations", {})
    default_lang = data.get("meta", {}).get("default_lang", _DEFAULT_LANG)
    with _LOCK:
        global _CACHE, _LANG
        _CACHE = {
            key: value.get(language) or value.get(default_lang) or f"!{key}!"
            for key, value in table.items()
        }
        _LANG = language


def _plural_suffix(count: int) -> str:
    """Select plural form suffix ('one', 'few', 'many') for the active language."""
    if _LANG == "ru":
        if count % 10 == 1 and count % 100 != 11:
            return "one"
        if 2 <= count % 10 <= 4 and not 12 <= count % 100 <= 14:
            return "few"
        return "many"
    return "one" if count == 1 else "many"


def t(key: str, *, count: int | None = None, **kwargs: object) -> str:
    """Return translated string for key with optional pluralization and interpolation."""
    if count is not None:
        if count == 0 and f"{key}.zero" in _CACHE:
            key = f"{key}.zero"
        else:
            plural_key = f"{key}.{_plural_suffix(count)}"
            if plural_key in _CACHE:
                key = plural_key
        kwargs.setdefault("count", count)
    text = _CACHE.get(key, f"!{key}!")
    return text.format(**kwargs) if kwargs else text


def init(language: str | None = None) -> None:
    """Initialize localization cache (called automatically on module import)."""
    _load(language or _detect_language())


def reload(language: str | None = None) -> None:
    """Reload translation cache (allows runtime language switching without restart)."""
    _load(language or _detect_language())


init()
