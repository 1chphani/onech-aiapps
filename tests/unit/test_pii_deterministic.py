"""Unit tests for `onech.aiapps.pii.deterministic` (`M5a-PII-DET`)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from onech.aiapps.pii import (
    detect_pii,
    is_valid_id_nik,
    is_valid_my_mykad,
    is_valid_ph_philsys,
    is_valid_ph_tin,
    is_valid_sg_nric_fin,
    scrub_dict,
    scrub_text,
)

FORBIDDEN_IMPORTS = {"onech.aiapps.llm", "spacy", "presidio", "presidio_analyzer", "boto3"}


def test_deterministic_module_has_zero_forbidden_imports() -> None:
    """Architectural invariant: M5a-PII-DET must NEVER import M6-LLM, spaCy, Presidio, or boto3."""
    repo_root = Path(__file__).resolve().parents[2]
    target = repo_root / "packages/aiapps/src/onech/aiapps/pii/deterministic.py"
    tree = ast.parse(target.read_text(encoding="utf-8"), filename=str(target))

    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module)

    for mod in imported:
        for forbidden in FORBIDDEN_IMPORTS:
            assert mod != forbidden and not mod.startswith(f"{forbidden}."), (
                f"Forbidden import {mod!r} found in deterministic.py"
            )


@pytest.mark.parametrize(
    ("candidate", "expected"),
    [
        ("S1234567D", True),
        ("T0123456G", True),
        ("F1234567N", True),
        ("G1234567X", True),
        ("M1234567K", True),
        ("S1234567A", False),  # invalid checksum
        ("T0123456A", False),  # invalid checksum
        ("F1234567K", False),  # invalid checksum
        ("M1234567A", False),  # invalid checksum
        ("X1234567D", False),  # invalid prefix
    ],
)
def test_sg_nric_fin_checksum(candidate: str, expected: bool) -> None:
    assert is_valid_sg_nric_fin(candidate) is expected


@pytest.mark.parametrize(
    ("candidate", "expected"),
    [
        ("900512-14-5678", True),  # valid KL state 14
        ("000229-01-1234", True),  # leap year 2000, Johor 01
        ("880723071234", True),  # unhyphenated, Penang 07
        ("901312-14-5678", False),  # invalid month 13
        ("900230-14-5678", False),  # invalid date Feb 30
        ("900512-00-5678", False),  # invalid state code 00
        ("900512-17-5678", False),  # invalid state code 17
    ],
)
def test_my_mykad_validator(candidate: str, expected: bool) -> None:
    assert is_valid_my_mykad(candidate) is expected


@pytest.mark.parametrize(
    ("candidate", "expected"),
    [
        ("1234-5678-9012-3456", True),
        ("1234567890123456", True),
        ("0000-0000-0000-0000", False),  # all-identical degenerate
        ("1234-5678-9012", False),  # too short
    ],
)
def test_ph_philsys_validator(candidate: str, expected: bool) -> None:
    assert is_valid_ph_philsys(candidate) is expected


@pytest.mark.parametrize(
    ("candidate", "expected"),
    [
        ("123-456-789", True),
        ("123-456-789-000", True),
        ("123-456-789-00000", True),
        ("000-000-000", False),
        ("123-456-789-00", False),  # branch code must be 3-5 digits
        ("12-456-789", False),
    ],
)
def test_ph_tin_validator(candidate: str, expected: bool) -> None:
    assert is_valid_ph_tin(candidate) is expected


@pytest.mark.parametrize(
    ("candidate", "expected"),
    [
        ("3174051508920001", True),  # Jakarta (31), male born 15-08-92
        ("3273015508920002", True),  # West Java (32), female born 15-08-92 (15+40=55)
        ("9974051508920001", False),  # invalid province 99
        ("3174053508920001", False),  # invalid male day 35
        ("3174057508920001", False),  # invalid female day 75 (35+40)
        ("3174051508920000", False),  # zero sequence
    ],
)
def test_id_nik_validator(candidate: str, expected: bool) -> None:
    assert is_valid_id_nik(candidate) is expected


def test_detect_and_scrub_all_five_asean_ids() -> None:
    text = (
        "Applicant SG NRIC S1234567D, MY MyKad 900512-14-5678, "
        "PH PhilSys 1234-5678-9012-3456, PH TIN 123-456-789-000, "
        "and ID NIK 3273015508920002 (invalid S1234567A stays)."
    )
    matches = detect_pii(text)
    assert [m.kind for m in matches] == [
        "SG_NRIC_FIN",
        "MY_MYKAD",
        "PH_PHILSYS",
        "PH_TIN",
        "ID_NIK",
    ]

    scrubbed = scrub_text(text)
    assert "[REDACTED:SG_NRIC_FIN]" in scrubbed
    assert "[REDACTED:MY_MYKAD]" in scrubbed
    assert "[REDACTED:PH_PHILSYS]" in scrubbed
    assert "[REDACTED:PH_TIN]" in scrubbed
    assert "[REDACTED:ID_NIK]" in scrubbed
    assert "S1234567D" not in scrubbed
    assert "900512-14-5678" not in scrubbed
    assert "1234-5678-9012-3456" not in scrubbed
    assert "123-456-789-000" not in scrubbed
    assert "3273015508920002" not in scrubbed
    # Invalid NRIC checksum is not falsely redacted
    assert "S1234567A" in scrubbed


def test_scrub_dict_preserves_keys_and_recurses() -> None:
    payload = {
        "S1234567D": "Customer NRIC S1234567D",
        "nested": {
            "ids": ["900512-14-5678", ("3174051508920001", 42)],
            "philsys": "PSN: 1234567890123456",
        },
        "count": 3,
    }
    cleaned = scrub_dict(payload)
    # Keys are preserved untouched
    assert "S1234567D" in cleaned
    assert cleaned["S1234567D"] == "Customer NRIC [REDACTED:SG_NRIC_FIN]"
    assert cleaned["nested"]["ids"][0] == "[REDACTED:MY_MYKAD]"
    assert cleaned["nested"]["ids"][1] == ("[REDACTED:ID_NIK]", 42)
    assert cleaned["nested"]["philsys"] == "PSN: [REDACTED:PH_PHILSYS]"
    assert cleaned["count"] == 3
