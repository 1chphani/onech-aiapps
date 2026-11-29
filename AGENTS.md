# AGENTS.md — Mandatory Engineering, Dependency-Map & Design Contract (`onech-aiapps`)

> Budget: keep this file ≤ 8 KB (checked by `onech aiapps gate`). All AI coding agents and human contributors MUST follow this contract before modifying code or docs.

## 1. Mandatory Dependency Map Protocol (Read & Update During Build)
1. **Before starting any task:**
   - Read [`docs/dependency-map.json`](docs/dependency-map.json) (machine-readable source of truth) and [`docs/dependency-map.md`](docs/dependency-map.md) to identify your target node ID (e.g., `F1-CONTRACTS`, `M5a-PII-DET`, `F11-EJECT`, `UI-S1-STATIC`).
   - Confirm every `hard` dependency in `depends_on` has `"status": "done"`. Do not start blocked nodes without explicit human override.
   - Set the target node's `"status"` to `"in_progress"`.
2. **Before finishing / opening a PR:**
   - Update `docs/dependency-map.json` with the node's new `"status"` (`"done"` or `"blocked"`), `"evidence_ref"` (PR/commit/test run), and `"updated_at"`.
   - If you discover a new dependency, split a component, or add a gate, update **both** `docs/dependency-map.json` and `docs/dependency-map.md` in the same PR, and verify the DAG stays strictly acyclic with zero dangling node IDs.

## 2. Canonical Documentation & Pre-Flight Reading
- [`docs/spec.md`](docs/spec.md), [`docs/roadmap.md`](docs/roadmap.md), [`docs/test-plan.md`](docs/test-plan.md), [`docs/tech-stack.md`](docs/tech-stack.md), [`docs/versions.md`](docs/versions.md), [`docs/verified-facts.md`](docs/verified-facts.md), `pyproject.toml`, `package.json`, `tools.lock` (exact pins only; never add unpinned ranges).
- **Before writing any UI code:** Read [`docs/ux-spec.md`](docs/ux-spec.md) in full, import tokens from [`design/tokens.css`](design/tokens.css) / [`design/tokens.json`](design/tokens.json) (**never hardcode hex colors**), and inspect the matching approved prototype in `docs/ux-prototypes/`:
  - Primitives: `onech_ui_primitives_specimen.html`
  - Surface 1 (`onech Blueprint`): `onech_surface1_authoring_ui.html`, `onech_blueprint_pages.html`, `onech_blueprint_emails.html`
  - Surface 2 (`onech Desk`): `onech_surface2_desk.html`
  - Surface 3 (`onech Assist`): `onech_surface3_assist.html`
  - Surface 4 (`onech Studio`): `onech_surface4_studio.html`
  - End-to-End 5-Surface Journey & CLI (`onech`): `onech_user_journey.html`

## 3. Non-Negotiable Architecture & UI Stack Invariants
- **ARM64 Everywhere, CodeBuild & RDS PG `18.3-R2`:** Use Lambda `ARM_64` (`python3.14`), Graviton RDS `18.3-R2` (`db.t4g.*`, `pgvector` 0.8.1+, `ltree`, `alembic==1.20.1`), and ARM64 CodeBuild ([`buildspec.yml`](buildspec.yml): `ARM_LAMBDA_CONTAINER` for PRs, `ARM_CONTAINER` `BUILD_GENERAL1_SMALL` for deploys). Never use Docker bundling inside `cdk synth` (package zips via `uv --python-platform aarch64-manylinux_2_28 --only-binary :all:`). Never generate SQL/PGQ (`CREATE PROPERTY GRAPH` was reverted in PG 19 Beta 4) or Apache AGE on RDS; use `graph_nodes`/`graph_edges` + `WITH RECURSIVE` CTEs ([`migrations/`](migrations/versions/0001_init_pgvector_and_graph.py)). Streaming chat uses CloudFront OAC -> Lambda Function URL (`RESPONSE_STREAM`, outside VPC).
- **AWS Bedrock only:** Never introduce non-Bedrock model/embedding APIs (including external `Jev / typesafe.ai` at runtime). System-1 fast intent classification uses deterministic local presets in Phase 1 static mode and **Amazon Bedrock** or an in-account self-hosted **Strands Decider** in Phase 2+. Reject non-Bedrock IDs with Exit `10` or `64`.
- **Residency default:** `ap-southeast-1`, `data_residency: region_only`. Never route `global.*` or unapproved `apac.*` geo profiles under `region_only`.
- **No `M5a-PII-DET` ↔ `M6-LLM` cycle:** `M5a-PII-DET` (synchronous log scrubber) must stay deterministic (regex + checksums, zero `spaCy`, zero `M6-LLM` imports). Use `M5b-PII-LLM` only in async doc/data/voice pipelines.
- **Modular Python extras:** Keep `pyproject.toml` core `dependencies` lean (protect Lambda 250 MB / SnapStart limits). Place `pypdfium2`/Excel in `[docai]`, `pyodata`/`httpx` in `[sap]`, Presidio in `[pii-nlp]`, Strands/`sqlglot` in `[agents]`, and `dlt`/Databricks in `[connectors]`.
- **Zero-TPRM Phase 1 `onech Blueprint` (`UI-S1-STATIC`):** Pure offline browser app (`ajv`/`zod` from `contracts/`, static `deps.json`/`state.json` viewer, deterministic local presets, optional local `onech aiapps ui` bridge). Zero Bedrock calls, zero email/Share backend, zero duplicated Python `compose` logic in TypeScript.
- **Locked UI Stack (Do Not Substitute):** `shadcn/ui` + Radix UI (`radix-ui`), Tailwind CSS v4 (`@tailwindcss/vite`), `lucide-react` (`1.5px` stroke), Vercel AI SDK (`ai`, `@ai-sdk/react`, AI Elements), `@tanstack/react-query`, `zod`, `ajv`, `class-variance-authority`, `clsx`, `tailwind-merge`. **Forbidden:** AWS Cloudscape, Deep Chat, Material UI, Ant Design, Chakra UI, or custom unverified color palettes.
- **100% Ejectable & Offline PR Gate:** Zero post-handover 1CloudHub CodeArtifact or endpoint dependencies (verified via `onech aiapps eject --dry-run`). PR CI (`onech aiapps gate --mode pr`) runs with **zero AWS credentials and zero Bedrock calls** in `< 12 min` wall-clock (parallel L0–L3, sharded L5a/L5b, Blueprint TS/Playwright/axe-core; never run `garak`/`PyRIT` on PRs).

## 4. Non-Negotiable Visual & UX Invariants
1. **Hexel Beveled Geometry (`border-radius: 0`):** Never use `rounded-md` / `rounded-lg` / `rounded-full` on Hexel cards, buttons, inputs, badges, or notices. Use the chamfer classes from `design/tokens.css`.
2. **Primary CTA (`.sh-btn-primary`):** Always use the exact **2-corner asymmetric `8px` bevel** (top-right + bottom-left chamfer, sharp top-left & bottom-right) + `3px` left accent bar.
3. **Sentence case by default:** All headings, labels, buttons, nav items, and notices MUST use sentence case (never Title Case). UPPERCASE is strictly limited to `10–12px` tracked table headers, sidebar kickers, acronyms (`AWS`, `MAS TRM`), and ISO currency codes (`SGD`, `USD`).
4. **Extensible Multi-Select by Default:** Every option group defaults to multi-select (except strictly mutually exclusive choices like Yes/No) and ALWAYS includes an inline `+ Add other…` free-text input.
5. **Source-Proof Grounding (`onech Desk`):** Always pair extracted fields with visual/audio proof on the source artifact. Highlight **only low-confidence items by default** (amber), with an optional `Show high-confidence` toggle (emerald), across Documents, Audio, Emails/Tickets, and Images.
6. **User Focus through Fade:** When an embedded drawer/assistant (`onech Assist`) opens, smoothly fade the underlying host canvas (`opacity: 0.48`, `saturate(0.82)`, `180ms ease`). For blocking modals, use a flat midnight scrim (`rgba(1, 10, 20, 0.54)`) — never heavy `backdrop-filter: blur()` glassmorphism.
7. **Draft-Only Calibration (`onech Studio`):** Never add a direct "Publish to Production" button in `onech Studio`; all changes MUST export as a Git pull request gated by `onech aiapps gate`.
8. **Zero Internal Jargon in Customer UI:** Never expose `"ejectable"`, `"Bucket 2"`, `"Zero-TPRM"`, or raw YAML/JSON on customer-facing canvases (keep technical translations inside the 1CloudHub Staff drawer or Tier-3 collapsed traces).

## 5. Verification Gates Before Opening / Updating a PR
- Update `docs/dependency-map.json` (and `docs/dependency-map.md` if topology changed) and verify DAG acyclicity.
- Run `bash scripts/check-design-tokens.sh` to verify zero hardcoded hex colors, zero `rounded-*` regressions, and zero banned jargon.
- Verify Light Mist (`#F4F7F8`) and Dark Midnight (`#08111D`) in headless Chrome with `@axe-core/playwright` (zero WCAG 2.2 AA violations) and zero console errors.
- Never weaken tests, drop assertion counts, bypass `onech aiapps gate`, or modify golden files without `--update-golden` + human approval.
