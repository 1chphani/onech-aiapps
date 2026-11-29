# Design Sitemap

Index of focused, EGM-reviewed design specifications for `onech-aiapps`. The
master system specification remains [docs/spec.md](../spec.md); each document
here distills one build slice into a reviewable feature spec and zero-decision
implementation plan before code is written.

## Workflow

1. Load context via `_agents/skills/onech_elephant/SKILL.md`.
2. Draft or revise a workstream doc here (`/egm:egm-draft` or `/egm:egm-lite`).
3. Run `/egm:egm-review docs/designs/<file>.md` (fresh Goldfish review) and
   `/egm:egm-resolve` on findings before starting implementation.
4. Record accepted architectural trade-offs in `decisions/`.
5. Run `/egm:egm-drift-report docs/designs/` at each weekly pre-release tag to
   reconcile docs and code.

## Phase 1 — Lean Core

| Design Doc | Roadmap Slice | Scope | Status |
| --- | --- | --- | --- |
| [p1-w1-foundations-and-cli.md](p1-w1-foundations-and-cli.md) | W1 | Monorepo (`uv`), CI, `contracts/`, region snapshot & validator, `config`, `db`, `api`, `auth`, CLI (`discover`, `compose`, `deps`, `validate`) | Revised after Goldfish review (ready for approval) |
| `p1-w2-storage-audit-records.md` | W2 | `storage` (presign, S3 events, KMS), Postgres audit trail, records list & CSV/Excel export | Planned |
| `p1-w3-llm-docai-evals.md` | W3 | `llm` (Converse, budgets, server-side quota, residency enforcement), `docai` (Textract, `vision_llm`, SEA PII pack, template Excel), `evals` gates | Planned |
| `p1-w4-hitl-sap-doc-ai-erp.md` | W4 | `jobs`, `hitl`, `sap` (`ecc_btp_proxy`, `s4_odata`, `b1`), Python CDK constructs over IDP Accelerator + FAST, `doc-ai-erp` Copier recipe | Planned |
| `p1-w7-harden-and-pilot-port.md` | W7 | `preflight`, `generate`, `gate`, nightly stacks (standard/budget/strict), legacy Doc-AI repo port | Planned |

## Phase 2 & 3 — Deferred Until Gate Passes

Do not draft Phase 2 (`agents`, `data-chat`, `website-chatbot`, `rag-helpdesk`,
`feedback`, `kpi`, `multi_company`, `data`) or Phase 3 (`jsii`/TypeScript, UI
packages, `ontology`, `pooled`, hardened overlay) designs until their roadmap
entry gates in [docs/roadmap.md](../roadmap.md) are met.
