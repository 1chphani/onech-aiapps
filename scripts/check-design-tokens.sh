#!/usr/bin/env bash
set -euo pipefail

# Static CI guardrail verifying UI source code adheres to design/tokens.css & AGENTS.md.
# Runs over apps/ and packages/ once implementation directories exist.

TARGETS=()
[ -d "apps" ] && TARGETS+=("apps")
[ -d "packages" ] && TARGETS+=("packages")

if [ ${#TARGETS[@]} -eq 0 ]; then
  echo "✓ No apps/ or packages/ directories yet — design token lint skipped cleanly."
  exit 0
fi

FAIL=0

echo "Checking for banned customer-facing internal jargon..."
if rg -n -i "(ejectable|Zero-TPRM|Bucket 2)" "${TARGETS[@]}" --glob '*.{ts,tsx,jsx,html}'; then
  echo "✕ Found banned internal jargon in UI code (see AGENTS.md §3.8)."
  FAIL=1
fi

echo "Checking for disallowed Tailwind rounded-* classes on UI surfaces..."
if rg -n "rounded-(sm|md|lg|xl|2xl|full)" "${TARGETS[@]}" --glob '*.{ts,tsx,jsx}'; then
  echo "✕ Found rounded-* classes — Hexel design system enforces border-radius: 0 (use design/tokens.css)."
  FAIL=1
fi

echo "Checking for hardcoded hex colors outside design/tokens.css..."
if rg -n "#[0-9A-Fa-f]{6}\b" "${TARGETS[@]}" --glob '*.{ts,tsx,jsx,css}' --glob '!**/tokens.css'; then
  echo "✕ Found hardcoded hex colors — import var(--ds-*) from design/tokens.css instead."
  FAIL=1
fi

if [ "$FAIL" -ne 0 ]; then
  exit 1
fi

echo "✓ All design token & UX guardrail checks passed."
