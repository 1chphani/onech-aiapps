---
id: "0005"
title: "Gate 0 Legal Sign-Off: 3-Bucket SOW IP Schedule & psycopg 3 LGPL Exception"
status: applied
date: "2026-11-29"
owner: "@1chphani"
---

# Decision 0005: Gate 0 Legal Sign-Off (`G0-LEGAL`)

## Context

`G0-LEGAL` in `docs/dependency-map.json` requires sign-off before Deal 1 on:
1. The **3-bucket SOW IP schedule** separating customer-owned solution code/data, 1CloudHub reusable SDK/platform IP (100% ejectable with zero post-handover runtime lock-in), and permissive third-party OSS dependencies, including the **qualified 72-hour critical CVE response SLA**.
2. The written LGPL-3.0 dynamic-linking / pure-Python exception for `psycopg` 3 recorded in `licences.csv`.

## Decision

Legal sign-off is granted for Phase 1 pilot and customer SOW execution (`G0-LEGAL`):
- **3-Bucket SOW IP Schedule:** Approved with qualified 72h critical CVE SLA and full customer ejectability (`onech aiapps eject --dry-run` verified).
- **OSS Licence Policy:** Approved per `licences.csv` (MIT, Apache-2.0, BSD, ISC, MIT-0, MPL-2.0 unmodified, HPND; LGPL-3.0 restricted strictly to the `psycopg` 3 dynamic/pure-Python exception). AGPL, PyMuPDF, and TruffleHog remain prohibited.

## Consequences

- `G0-LEGAL` is marked `done` in `docs/dependency-map.json`, completing all 5 Gate 0 nodes (`G0-PR1`, `G0-MODELS`, `G0-PY314`, `G0-LEGAL`, `G0-OPS`).
- `GATE-P1-REVIEW` now depends solely on completing `P1-PILOT` and the 3-deal Phase 1 business evidence gate.
