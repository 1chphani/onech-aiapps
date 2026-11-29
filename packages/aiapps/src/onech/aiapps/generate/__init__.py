"""Stage 2 project generator (`onech.aiapps.generate`)."""

from __future__ import annotations

from onech.aiapps.generate.generator import (
    GENERATE_MANIFEST_SCHEMA,
    PROTECTED_PATHS,
    GenerateResult,
    generate_project,
)

__all__ = [
    "GENERATE_MANIFEST_SCHEMA",
    "PROTECTED_PATHS",
    "GenerateResult",
    "generate_project",
]
