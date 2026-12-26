from functools import lru_cache
import json
import logging
from pathlib import Path

logger = logging.getLogger("bagtrack.i18n")

LOCALES_DIR = Path(__file__).resolve().parent.parent / "locales"

SUPPORTED_LANGUAGES = [
    {"code": "en", "native": "English", "dir": "ltr"},
    {"code": "hi", "native": "हिन्दी", "dir": "ltr"},
    {"code": "gu", "native": "ગુજરાતી", "dir": "ltr"},
    {"code": "es", "native": "Español", "dir": "ltr"},
    {"code": "fr", "native": "Français", "dir": "ltr"},
    {"code": "ar", "native": "العربية", "dir": "rtl"},
]

LANGUAGE_CODES = {item["code"] for item in SUPPORTED_LANGUAGES}


@lru_cache
def load_locale(lang: str) -> dict[str, str]:
    code = lang if lang in LANGUAGE_CODES else "en"
    path = LOCALES_DIR / f"{code}.json"
    if not path.exists():
        logger.warning("Missing locale file %s; falling back to en", path)
        path = LOCALES_DIR / "en.json"
    return json.loads(path.read_text(encoding="utf-8-sig"))


def get_translations(lang: str) -> dict[str, str]:
    en = load_locale("en")
    if lang == "en" or lang not in LANGUAGE_CODES:
        return dict(en)
    loc = load_locale(lang)
    merged = dict(en)
    for k, v in loc.items():
        merged[k] = v
    for k in en:
        if k not in loc:
            logger.warning("Missing translation key '%s' in locale '%s'", k, lang)
    return merged


def t(lang: str, key: str, **kwargs) -> str:
    translations = get_translations(lang)
    if key not in translations:
        logger.warning("Unknown translation key '%s'", key)
        return key
    text = translations[key]
    if kwargs:
        try:
            return text.format(**kwargs)
        except Exception:
            return text
    return text


def is_rtl(lang: str) -> bool:
    return lang == "ar"


def resolve_customer_lang_code(preferred_language: str | None) -> str:
    if not preferred_language:
        return "en"
    val = preferred_language.strip().lower()
    mapping = {
        "en": "en", "english": "en",
        "hi": "hi", "hindi": "hi", "हिन्दी": "hi",
        "gu": "gu", "gujarati": "gu", "ગુજરાતી": "gu",
        "es": "es", "spanish": "es", "español": "es",
        "fr": "fr", "french": "fr", "français": "fr",
        "ar": "ar", "arabic": "ar", "العربية": "ar",
    }
    return mapping.get(val, "en")
