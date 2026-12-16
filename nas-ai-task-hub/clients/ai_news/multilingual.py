from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime


REGION_BY_COUNTRY = {
    **{code: "africa" for code in ("DZ", "EG", "ET", "GH", "KE", "MA", "NG", "ZA")},
    **{code: "americas" for code in ("AR", "BR", "CA", "CL", "CO", "MX", "US")},
    **{code: "asia" for code in ("CN", "HK", "ID", "IN", "JP", "KR", "MY", "PH", "SG", "TH", "TW", "VN")},
    **{code: "europe" for code in ("AT", "BE", "CH", "CZ", "DE", "DK", "ES", "EU", "FI", "FR", "GB", "GR", "IE", "IT", "NL", "NO", "PL", "PT", "SE", "UA")},
    **{code: "middle-east" for code in ("AE", "IL", "IQ", "IR", "JO", "LB", "QA", "SA", "SY", "TR")},
    **{code: "oceania" for code in ("AU", "FJ", "NZ")},
}


def search_normalize(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    decomposed = unicodedata.normalize("NFKD", normalized)
    without_marks = "".join(
        character for character in decomposed if unicodedata.category(character) != "Mn"
    )
    return " ".join(without_marks.split())


def detect_language(value: str) -> str:
    text = value.strip()
    if not text:
        return "unknown"
    counts = {
        "ar": len(re.findall(r"[\u0600-\u06ff]", text)),
        "ko": len(re.findall(r"[\uac00-\ud7af]", text)),
        "ja": len(re.findall(r"[\u3040-\u30ff]", text)),
        "zh": len(re.findall(r"[\u3400-\u9fff]", text)),
        "he": len(re.findall(r"[\u0590-\u05ff]", text)),
    }
    language, count = max(counts.items(), key=lambda item: item[1])
    if count >= max(2, len(text) // 20):
        return language
    words = set(re.findall(r"[a-zà-ÿ]+", text.casefold()))
    signals = {
        "en": {"the", "and", "of", "to", "in", "for"},
        "fr": {"le", "la", "les", "de", "des", "et"},
        "de": {"der", "die", "das", "und", "von", "mit"},
        "es": {"el", "la", "los", "de", "y", "en"},
        "pt": {"o", "a", "os", "de", "e", "em"},
        "it": {"il", "la", "di", "e", "che", "per"},
    }
    scores = {code: len(words & markers) for code, markers in signals.items()}
    best, score = max(scores.items(), key=lambda item: item[1])
    return best if score else "unknown"


def country_region(country_code: str) -> str:
    return REGION_BY_COUNTRY.get(country_code.upper(), "global")


def parse_timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as iso_error:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("timestamp is not ISO 8601 or RFC 2822") from error
        if parsed is None:
            raise ValueError("timestamp is not ISO 8601 or RFC 2822") from iso_error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def normalize_timestamp(value: str) -> str:
    if not value:
        return ""
    try:
        return parse_timestamp(value).isoformat().replace("+00:00", "Z")
    except ValueError:
        return value


def canonical_entity_key(entity_type: str, value: str) -> str:
    cleaned = re.sub(r"[^\w\s]", " ", search_normalize(value), flags=re.UNICODE)
    return f"{entity_type}:{' '.join(cleaned.split())}"
