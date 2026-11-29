"""Deterministic zero-spaCy, zero-LLM ASEAN PII recogniser & log scrubber (`M5a-PII-DET`).

Architectural invariant:
- Pure Python standard library only.
- NEVER imports `onech.aiapps.llm`, `spacy`, `presidio`, or `boto3`.
- Safe for synchronous API/LLM request & response log scrubbing.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from typing import Any, cast

__all__ = [
    "PiiMatch",
    "detect_pii",
    "is_valid_id_nik",
    "is_valid_my_mykad",
    "is_valid_ph_philsys",
    "is_valid_ph_tin",
    "is_valid_sg_nric_fin",
    "scrub_dict",
    "scrub_text",
]

# ---------------------------------------------------------------------------
# Singapore NRIC / FIN (official ICA weighted checksum)
# ---------------------------------------------------------------------------
_SG_NRIC_PATTERN = re.compile(r"(?<![A-Za-z0-9])[STFGM]\d{7}[A-Z](?![A-Za-z0-9])")
_SG_WEIGHTS: tuple[int, ...] = (2, 7, 6, 5, 4, 3, 2)
_SG_ST_CHECK_LETTERS = "JZIHGFEDCBA"
_SG_FG_CHECK_LETTERS = "XWUTRQPNMLK"
_SG_M_CHECK_LETTERS = "XWUTRQPNJLK"

# ---------------------------------------------------------------------------
# Malaysia MyKad (YYMMDD-PB-####)
# ---------------------------------------------------------------------------
_MY_MYKAD_PATTERN = re.compile(r"(?<!\d)\d{6}-?\d{2}-?\d{4}(?!\d)")
_MY_VALID_STATE_CODES: frozenset[int] = frozenset(
    {
        *range(1, 17),  # 01-16: Malaysian states & federal territories
        *range(21, 60),  # 21-59: Additional JPN state/territory birth codes
        *range(60, 69),  # 60-68: Foreign country codes (Brunei, ID, KH, LA, MM, PH, SG, TH, VN)
        71,
        72,
        *range(74, 80),
        82,  # 82: Unknown state
        *range(83, 94),
        98,
        99,
    }
)

# ---------------------------------------------------------------------------
# Philippines PhilSys Number (PSN / PCN: 16 digits)
# ---------------------------------------------------------------------------
_PH_PHILSYS_FORMATTED_PATTERN = re.compile(r"(?<!\d)\d{4}-\d{4}-\d{4}-\d{4}(?!\d)")
_PH_PHILSYS_CONTEXT_PATTERN = re.compile(
    r"(?i)\b(?:philsys|psn|pcn|philid)\b[^0-9]{0,16}(?P<num>\d{4}(?:[-\s]?\d{4}){3})(?!\d)"
)

# ---------------------------------------------------------------------------
# Philippines Tax Identification Number (TIN: ###-###-###[-###..#####])
# ---------------------------------------------------------------------------
_PH_TIN_PATTERN = re.compile(r"(?<!\d)\d{3}-\d{3}-\d{3}(?:-\d{3,5})?(?!\d)")

# ---------------------------------------------------------------------------
# Indonesia NIK (16 digits: PPKKCCDDMMYYNNNN; day + 40 for female)
# ---------------------------------------------------------------------------
_ID_NIK_PATTERN = re.compile(r"(?<!\d)\d{16}(?!\d)")
_ID_VALID_PROVINCE_CODES: frozenset[int] = frozenset(
    {
        *range(11, 20),  # 11-19: Sumatra
        21,  # 21: Kepulauan Riau
        *range(31, 37),  # 31-36: Java
        *range(51, 54),  # 51-53: Bali & Nusa Tenggara
        *range(61, 66),  # 61-65: Kalimantan
        *range(71, 77),  # 71-76: Sulawesi
        81,
        82,  # 81-82: Maluku
        *range(91, 97),  # 91-96: Papua provinces
    }
)


@dataclass(frozen=True)
class PiiMatch:
    """A single deterministic PII detection span within a text string."""

    kind: str
    value: str
    start: int
    end: int


def _is_valid_yymmdd(yy: int, mm: int, dd: int) -> bool:
    if not (1 <= mm <= 12) or dd < 1:
        return False
    # Treat 2-digit year as 2000+YY (note: 2000 is a leap year; 1900 is not,
    # and all other multiples of 4 are leap years in both centuries).
    year = 2000 + yy
    _, max_day = calendar.monthrange(year, mm)
    return dd <= max_day


def is_valid_sg_nric_fin(value: str) -> bool:
    """Validate a Singapore NRIC/FIN (`S`, `T`, `F`, `G`, `M`) using the official ICA checksum."""
    candidate = value.strip().upper()
    if len(candidate) != 9 or candidate[0] not in "STFGM" or not candidate[1:8].isdigit():
        return False
    prefix = candidate[0]
    digits = [int(ch) for ch in candidate[1:8]]
    weighted = sum(d * w for d, w in zip(digits, _SG_WEIGHTS, strict=True))

    if prefix in {"S", "T"}:
        offset = 4 if prefix == "T" else 0
        expected = _SG_ST_CHECK_LETTERS[(weighted + offset) % 11]
    elif prefix in {"F", "G"}:
        offset = 4 if prefix == "G" else 0
        expected = _SG_FG_CHECK_LETTERS[(weighted + offset) % 11]
    else:  # prefix == "M"
        expected = _SG_M_CHECK_LETTERS[(weighted + 3) % 11]

    return candidate[8] == expected


def is_valid_my_mykad(value: str) -> bool:
    """Validate a Malaysian MyKad (`YYMMDD-PB-####`) date and JPN state/place-of-birth code."""
    digits = value.strip().replace("-", "")
    if len(digits) != 12 or not digits.isdigit():
        return False
    yy = int(digits[0:2])
    mm = int(digits[2:4])
    dd = int(digits[4:6])
    pb = int(digits[6:8])
    return _is_valid_yymmdd(yy, mm, dd) and pb in _MY_VALID_STATE_CODES


def is_valid_ph_philsys(value: str) -> bool:
    """Validate a 16-digit Philippine PhilSys Number (PSN / PCN)."""
    digits = re.sub(r"[-\s]", "", value.strip())
    if len(digits) != 16 or not digits.isdigit():
        return False
    # Reject degenerate all-identical digit sequences (e.g. 0000-0000-0000-0000)
    return len(set(digits)) > 1


def is_valid_ph_tin(value: str) -> bool:
    """Validate a Philippine BIR Tax Identification Number (`###-###-###[-###..#####]`)."""
    candidate = value.strip()
    if not _PH_TIN_PATTERN.fullmatch(candidate):
        return False
    core = "".join(candidate.split("-")[:3])
    return core != "000000000"


def is_valid_id_nik(value: str) -> bool:
    """Validate a 16-digit Indonesian NIK (`PPKKCCDDMMYYNNNN`, day +40 for female)."""
    digits = value.strip()
    if len(digits) != 16 or not digits.isdigit():
        return False
    province = int(digits[0:2])
    regency = int(digits[2:4])
    district = int(digits[4:6])
    raw_day = int(digits[6:8])
    month = int(digits[8:10])
    year = int(digits[10:12])
    sequence = int(digits[12:16])

    if province not in _ID_VALID_PROVINCE_CODES:
        return False
    if regency == 0 or district == 0 or sequence == 0:
        return False

    actual_day = raw_day - 40 if raw_day > 40 else raw_day
    return _is_valid_yymmdd(year, month, actual_day)


def _deduplicate_matches(candidates: list[PiiMatch]) -> list[PiiMatch]:
    """Resolve overlapping matches deterministically (earliest start, then longest span)."""
    ordered = sorted(candidates, key=lambda m: (m.start, -(m.end - m.start), m.kind))
    accepted: list[PiiMatch] = []
    last_end = -1
    for match in ordered:
        if match.start >= last_end:
            accepted.append(match)
            last_end = match.end
    return accepted


def detect_pii(text: str) -> list[PiiMatch]:
    """Detect all valid ASEAN PII tokens in `text` deterministically."""
    if not text:
        return []

    matches: list[PiiMatch] = []

    for m in _SG_NRIC_PATTERN.finditer(text):
        token = m.group(0)
        if is_valid_sg_nric_fin(token):
            matches.append(PiiMatch(kind="SG_NRIC_FIN", value=token, start=m.start(), end=m.end()))

    for m in _PH_PHILSYS_FORMATTED_PATTERN.finditer(text):
        token = m.group(0)
        if is_valid_ph_philsys(token):
            matches.append(PiiMatch(kind="PH_PHILSYS", value=token, start=m.start(), end=m.end()))

    for m in _PH_PHILSYS_CONTEXT_PATTERN.finditer(text):
        token = m.group("num")
        if is_valid_ph_philsys(token):
            matches.append(
                PiiMatch(
                    kind="PH_PHILSYS",
                    value=token,
                    start=m.start("num"),
                    end=m.end("num"),
                )
            )

    for m in _ID_NIK_PATTERN.finditer(text):
        token = m.group(0)
        if is_valid_id_nik(token):
            matches.append(PiiMatch(kind="ID_NIK", value=token, start=m.start(), end=m.end()))

    for m in _MY_MYKAD_PATTERN.finditer(text):
        token = m.group(0)
        if is_valid_my_mykad(token):
            matches.append(PiiMatch(kind="MY_MYKAD", value=token, start=m.start(), end=m.end()))

    for m in _PH_TIN_PATTERN.finditer(text):
        token = m.group(0)
        if is_valid_ph_tin(token):
            matches.append(PiiMatch(kind="PH_TIN", value=token, start=m.start(), end=m.end()))

    return _deduplicate_matches(matches)


def scrub_text(text: str) -> str:
    """Replace all detected ASEAN PII tokens in `text` with `[REDACTED:<KIND>]`."""
    matches = detect_pii(text)
    if not matches:
        return text

    parts: list[str] = []
    cursor = 0
    for match in matches:
        parts.append(text[cursor : match.start])
        parts.append(f"[REDACTED:{match.kind}]")
        cursor = match.end
    parts.append(text[cursor:])
    return "".join(parts)


def _scrub_value(value: Any) -> Any:
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, dict):
        d = cast(dict[Any, Any], value)
        return {k: _scrub_value(v) for k, v in d.items()}
    if isinstance(value, list):
        items = cast(list[Any], value)
        return [_scrub_value(item) for item in items]
    if isinstance(value, tuple):
        tup = cast(tuple[Any, ...], value)
        return tuple(_scrub_value(item) for item in tup)
    return value


def scrub_dict(payload: dict[str, Any]) -> dict[str, Any]:
    """Recursively scrub string values in `payload` while preserving all dictionary keys."""
    return {k: _scrub_value(v) for k, v in payload.items()}
