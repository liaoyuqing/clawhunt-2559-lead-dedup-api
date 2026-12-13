"""Value normalisation and name similarity used by the recall rules."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

FREE_MAIL_DOMAINS = frozenset(
    {
        "qq.com",
        "163.com",
        "126.com",
        "sina.com",
        "sohu.com",
        "aliyun.com",
        "foxmail.com",
        "gmail.com",
        "outlook.com",
        "hotmail.com",
        "yahoo.com",
        "icloud.com",
        "139.com",
        "189.cn",
    }
)

_PUNCTUATION = frozenset(
    " \t\r\n,.;:!?/\\|-_()[]{}<>`~@#$%^&*+=&"
    "\u3001\u3002\uff08\uff09\u3010\u3011\u00b7\u2018\u2019\u201c\u201d\u2014"
)

_LEGAL_SUFFIXES = (
    "股份有限公司",
    "有限责任公司",
    "集团有限公司",
    "有限公司",
    "分公司",
    "集团",
    "公司",
    "厂",
    "店",
    "中心",
)


def _fold(value: str) -> str:
    return unicodedata.normalize("NFKC", value or "").strip().lower()


def strip_punctuation(text: str) -> str:
    return "".join(ch for ch in text if ch not in _PUNCTUATION)


def normalize_name(value: str | None) -> str:
    """Fold width/case, drop punctuation, then strip legal suffixes."""
    text = strip_punctuation(_fold(value or ""))
    changed = True
    while changed:
        changed = False
        for suffix in _LEGAL_SUFFIXES:
            if text.endswith(suffix) and len(text) > len(suffix):
                text = text[: -len(suffix)]
                changed = True
                break
    return text


def normalize_phone(value: str | None) -> str:
    digits = re.sub(r"\D", "", value or "")
    if digits.startswith("0086"):
        digits = digits[4:]
    elif digits.startswith("86") and len(digits) > 11:
        digits = digits[2:]
    if digits.startswith("0") and len(digits) == 12:
        digits = digits[1:]
    return digits


def normalize_email(value: str | None) -> str:
    return _fold(value or "")


def email_domain(value: str | None) -> str:
    email = normalize_email(value)
    return email.split("@", 1)[1] if "@" in email else ""


def normalize_domain(value: str | None) -> str:
    text = _fold(value or "")
    text = re.sub(r"^https?://", "", text)
    text = text.split("/", 1)[0]
    if text.startswith("www."):
        text = text[4:]
    return text


def normalize_address(value: str | None) -> str:
    return strip_punctuation(_fold(value or ""))


def name_similarity(left: str, right: str) -> float:
    """Similarity in [0, 1] with a containment bonus for branch/region names."""
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    ratio = SequenceMatcher(None, left, right).ratio()
    if left in right or right in left:
        shorter = min(len(left), len(right))
        longer = max(len(left), len(right))
        ratio = max(ratio, 0.60 + 0.40 * shorter / longer)
    return round(ratio, 4)


def corporate_domain(value: str | None) -> str:
    """Domain usable as an affiliation signal, or empty for free-mail providers."""
    domain = normalize_domain(value)
    if not domain or domain in FREE_MAIL_DOMAINS:
        return ""
    return domain
