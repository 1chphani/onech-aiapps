# UX & UI Design System Specification (`docs/ux-spec.md`)

This document locks the UX architecture, UI primitives, visual language, accessibility standards, and component stack for all five user-facing surfaces of **`onech-aiapps`** (by 1CloudHub).

> **Stack Decision:** All web surfaces use **`shadcn/ui` + Radix UI + Vercel AI SDK (`ai`, `@ai-sdk/react`, AI Elements) + Tailwind CSS + `lucide-react` + `zod` + `@tanstack/react-query`**. Components are source-copied into customer repositories (MIT / Apache-2.0, 100% Bucket 2 ejectable) with zero runtime dependency on AWS Cloudscape or Deep Chat.

---

## Part A · 7 Foundational UX Architecture Pillars

### 1. Layout, Grid & Spacing
- **12-Column Responsive Grid** inside a `max-w-7xl` (`1280px`) container with `20px` (`px-5`) horizontal gutters and `16px–20px` (`gap-4` / `gap-5`) card spacing.
- **4px / 8px Base Spacing Scale:** `4px` micro-gaps (icon-to-label), `8px` control padding, `12px–16px` card internals, `20px–28px` section cadence.
- **Zero-Shadow Elevation:** Depth is communicated through three neutral surface steps (Canvas → Card Surface → Subtle Header Bar) and `1px` hairlines — never heavy drop shadows (`shadow-xl`) or glassmorphism blur.

### 2. Responsive Design (4 Breakpoints + TV Scale)
| Breakpoint | Width | Layout Behavior |
| --- | --- | --- |
| **Mobile (`sm`)** | `< 640px` | Single-column stack; Surface 3 chat widget expands full-screen; tables scroll horizontally with sticky first column. |
| **Tablet (`md`)** | `640px – 1023px` | 2-column form grids; collapsible left filter rail; stacked HITL preview above fields. |
| **Laptop (`lg`)** | `1024px – 1279px` | 12-column split (e.g., `7/5` authoring form + live spec inspector; `6/6` split-screen PDF + HITL fields). |
| **Wide / TV (`xl`)** | `≥ 1280px` | Full 12-column workbench with persistent summary strip and optional `Normal` (`15px`) / `TV` (`18px`) / `XL` (`21px`) root font-size scale toggle for executive demos and ops monitors. |

### 3. Four-Bucket State Management
Every screen strictly separates state into four buckets:
1. **URL / Route State:** Active step (`?step=blockers`), filter chip, sort order, pagination page, and selected record ID — always deep-linkable and refresh-safe.
2. **Server / Observed State (`@tanstack/react-query`):** `discover.json`, `deps.json`, `bom.json`, `onech.state/1`, HITL queue records, and (in Phase 2 hosted mode or via local CLI bridge) live AWS Price List fetches with explicit staleness badges (`> 30d` warning). In Phase 1 static zero-TPRM mode, observed artefacts are loaded locally from uploaded/bundled JSON files with zero backend calls.
3. **Local Form / Draft State (`zod` / `ajv` + React state):** Unsaved authoring edits (`requirements.yaml`, `policy.yaml`) and HITL field overrides validated continuously against `contracts/*.schema.json`.
4. **Ephemeral UI / Streaming State (`@ai-sdk/react` + Radix):** Active Bedrock token stream, Hexel indicator state, toast stack (capped at 3), modal/drawer open flags, and keyboard row selection (`j`/`k`).

### 4. Navigation & Sitemap (5 Surfaces)
| Surface | Primary Users | Core Navigation Pattern |
| --- | --- | --- |
| **Surface 1 · `onech Blueprint`** *(Shared Authoring & Deal-Readiness)* | Customer Architect + 1CloudHub SA | Top Chrome Bar (project switcher, live Hexel pill, Notifications bell popover, Hexagonal Avatar menu) + Collapsible Left Sidebar (`1. Requirements` → `2. Discovery` → `3. Blocker Board` → `4. BOM & Sign-Off`, plus `Drift State` & `Export PR Pack`) + Role toggle (`Both` / `Customer` / `1CloudHub`). **Phase 1 ships pure offline Zero-TPRM static mode (permanent for BFSI) + optional local SA CLI bridge (`onech aiapps ui`); Phase 2 adds hosted multi-user workspace.** |
| **Surface 2 · `onech Desk`** *(Back-Office Ops & HITL Console)* | Finance / Ops Reviewers, Admins | Top Chrome Bar (live ERP/Hexel status pill, Notifications bell popover, Hexagonal Avatar menu) + Collapsible Left Sidebar (`Review queue`, `All records`, `Cost & usage`, `Audit trail`) + 3-column split-screen HITL workbench (`Queue rail` \| `Source PDF with pulsing bounding boxes` \| `Extracted fields & rules`), extensible multi-select hold/return reasons, and zero-mouse `j`/`k`/`a`/`r`/`/` triage. |
| **Surface 3 · `onech Assist`** *(White-Labeled Chat & Action Widget)* | Customer End-Users / Employees | Customer white-labeled embedded launcher + compact/expanded drawer (`440px` / `720px`), Vercel AI Elements stream with clickable citation chips expanding inline highlighted source proofs, System-1 "Autocomplete for Actions" tray above the composer, collapsible Tier-3 trace, extensible multi-select answer feedback, and AWS region provenance (`ap-southeast-1`). |
| **Surface 4 · `onech Studio`** *(Runtime-Config & SME Calibration Playground)* | Business SMEs / Ops Leads | Top Chrome Bar (`Draft only · PR required` badge, Hexagonal Avatar menu) + Collapsible Left Sidebar (`Calibration sandbox`, `Draft PR history`) + `5/7` split (`prompt.md`, live auto-post threshold slider, Singapore Bedrock model selector, extensible multi-select guardrails \| live golden eval suite diff vs. prod + `Export draft as Git PR` modal; zero direct Publish-to-Prod button). |
| **Surface 5 · CLI UX (`onech`)** | Platform / Cloud Engineers | Deterministic exit codes (`0` Ready, `10` Conflict, `11` Blockers), tabular stdout, `--json` canonical output (`onech.state/1`). |

### 5. Information Hierarchy, Progressive Disclosure & System-1 "Autocomplete for Actions"
Every screen follows a **3-tier disclosure model** paired with **System-1 fast intent classification** (a UX pattern inspired by System-1 decision models such as Jev — **never** calling external non-Bedrock APIs like `typesafe.ai` at runtime; Phase 1 static mode uses deterministic local keyword presets, and Phase 2+ hosted/in-account modes use **Amazon Bedrock** or an in-account self-hosted **Strands Decider** model):
- **Tier 1 (Single Focal Entry):** One calm focal region per screen (e.g., horizontal 4-Step Hexel Stepper + single centered `max-w-3xl` input in `onech Blueprint`), never competing multi-column walls.
- **Tier 2 (Event-Based Action Cards — System-1 Autocomplete for Actions):**
  - **Surface 1 (`onech Blueprint`):**
    - *Phase 1 Static / Zero-TPRM Mode (permanent for BFSI):* Pure offline browser app using deterministic local keyword presets + `ajv`/`zod` schema validation against `contracts/*.schema.json`, static viewer for CLI-generated `deps.json`/`bom.json`/`state.json`, and YAML/PR-pack export (zero Bedrock, zero Jev, zero email/backend). An optional local CLI bridge (`onech aiapps ui`) lets SAs invoke Python `compose`/`validate` on their laptop without duplicating logic in TypeScript.
    - *Phase 2 Hosted Mode (non-regulated opt-in):* Adds live **Hexel System-1** (Bedrock / in-account Strands Decider) probability scoring (`94–98%`) and **Hexel Technical Translation** (visible to **1CloudHub Staff Only**) via **Amazon Bedrock Claude** to pre-fill discovery cards and `requirements.yaml` / `onech.state/1`.
  - **Surface 2 (`onech Desk`):** Fast System-1 probability scoring filters and ranks queue records directly over structured data (e.g., *"Thai vendor invoices with tax mismatch > 10k"*) in ~15ms without requiring an embedding pipeline or slow LLM loop.
  - **Surface 3 (`onech Assist`):** Predicts user action intent as they type (`~14ms`) to surface interactive **Action Cards** directly above the composer (e.g., `Check SAP invoice status`, `Request wire fee waiver approval`), falling back to System-2 Bedrock Claude RAG with clickable source-proof citations only for open-ended questions.
- **Tier 3 (Technical Escape Hatch):** Raw YAML, `onech.state/1` JSON, ARNs, and rule traces live inside collapsed `Details ▾` rows or slide-out **1CloudHub Staff** drawers — never on the customer's primary canvas.

#### `onech Blueprint` (Surface 1) Presales Discovery Domains
Final wording is refined during implementation, but discovery intake MUST capture these 8 business-language domains (translated via deterministic rules / CLI in Phase 1 static mode, and via **Amazon Bedrock Claude + in-account System-1** in Phase 2 hosted mode for 1CloudHub staff):
1. **Current Workflow:** Plain-English description of how the team works today and where bottlenecks sit.
2. **Upstream & Downstream Systems:** Where inputs arrive from and where approved outputs go (never framed as technical "connectors").
3. **Sample Records Upload:** Optional upload of representative redacted files (PDFs, Excel, tickets) to seed schema & edge-case discovery.
4. **Ground-Truth Q&A / Expected Outputs:** Customer-supplied example questions & expected answers (or expected extracted fields) to seed the initial golden eval suite.
5. **Performance Expectations (Business Language):** e.g., *"Ready while staff is on the phone"*, *"Processed within 1 minute"*, or *"Ready before 8 AM cut-off"* (not p95 ms).
6. **Overall Monthly Budget Envelope:** Business-level monthly spend comfort band (not a raw Bedrock token cap).
7. **Working Languages (Extensible):** Default ASEAN set plus an inline **`+ Add language`** input for any unlisted language (e.g., Tagalog, Khmer, Tamil, Japanese).
8. **Accuracy, Business Impact & HITL Expectations:** Consequence of an error (rework vs. financial/regulatory impact) and who approves exceptions / quorum rules.
9. **Cloud readiness Branching (Step 2):** Always ask first whether the customer already has an AWS account (`Yes — use existing` vs. `No — have 1CloudHub create one`) and whether they want 1CloudHub as their **AWS Reselling Partner**. Only run the read-only account probe when an existing AWS account is selected; otherwise queue account provisioning as a Step 3 prerequisite.
10. **Extensible Multi-Select by Default (Universal Input Rule):** Every option group defaults to **multi-selection** (except strictly mutually exclusive choices like Yes/No) and ALWAYS provides an inline **`+ Add other…`** text input (or free-text note field) whenever standard presets don't apply or aren't enough.
11. **Workspace Sharing, Invites & Transactional Notification Emails *(Phase 2 Hosted Mode only — disabled in Phase 1 Zero-TPRM Static Mode)*:** In Phase 2 hosted workspaces, `onech Blueprint` includes a Top Chrome Bar **`Share`** modal (invite by corporate email with role `Collaborator` / `Approver` / `Viewer`, optional note, extensible multi-select email alert triggers, live member management, and restricted vs. org-wide link sharing) plus 4 email-client-safe (`600px`, Outlook/Gmail/Apple Mail safe, HTML + plain-text fallback) transactional templates via Amazon SES: **Workspace invitation**, **Prerequisite assigned**, **Ready for sign-off**, and **Blueprint signed off** — strictly containing metadata & deep links only (zero uploaded sample records or credentials in email bodies).

#### `onech Desk` (Surface 2) Source-Proof Grounding Principle
Human reviewers must never hunt through a source document, call recording, or thread to verify an AI extraction. Every review item in `onech Desk` MUST pair extracted fields with direct, bidirectional **visual or audio proof** on the original artifact:
- **Default = Low-Confidence Only (Zero Visual Clutter):** By default, only low-confidence / HITL-flagged fields or segments are highlighted (**amber** outline + confidence tag) so the reviewer's attention locks immediately onto what requires confirmation.
- **Optional `Show high-confidence` Toggle:** A single switch in the source preview header reveals high-confidence verified fields (**emerald**) on demand; focusing any field on the right also pulses its exact source location on the left (and vice versa).
- **Cross-Modality Application:**
  - **Documents (PDF / Invoices / Forms):** Color-coded bounding boxes overlaid directly on the source page.
  - **Audio (Contact Center / Compliance Calls):** Visual waveform timeline with flagged segments highlighted in amber, a one-click **`Play <timestamp>`** jump button, and synchronized transcript spans so reviewers never scrub full recordings.
  - **Emails / Tickets / Chat Threads:** Inline highlighted evidence spans in the original message thread.
  - **Images / Field Inspection:** Color-coded region-of-interest (ROI) boxes/polygons on the source image.

### 6. Validation & Error Handling
- **Inline Schema Validation:** Every form input binds to a JSON Schema validator (`ajv` or generated `zod`) sourced from `contracts/*.schema.json`. Errors render inline directly beneath the field with `aria-invalid="true"`, naming the exact failed rule and delta (e.g., `Rule failed: total_equals_sum_of_lines (diff 40.00)`).
- **Deterministic `compose` Blocking Errors (Exit 10 / 11):** Render as persistent inline Workman's Desk notices (`role="alert"`) with a one-click **Auto-Fix** action when deterministic remediation exists (e.g., switching a cross-region `us.*` model to `ap-southeast-1` under `strict`).
- **RFC 7807 API Failures:** Surface structured `title`, `detail`, correlation `req_id` chip, and actionable fix. Critical errors are **sticky** (never auto-dismissed).

### 7. ARIA Labels & WCAG 2.2 AA/AAA Accessibility
- **Contrast (`1.4.3` & `1.4.11`):** Every Light and Dark text token pair passes WCAG 2.2 AA (`≥ 5.27:1`; 16/20 pairs pass AAA `≥ 7:1`). Interactive control borders pass `1.4.11` Non-Text Contrast (`3.17:1` Light / `3.78:1` Dark).
- **Semantic Landmarks & Live Regions:** `<header>`, `<nav aria-label="...">`, `<main>`, `aria-live="polite"` on toast stack, `role="alert"` on blocking banners, `role="switch"` + `aria-checked`, `role="progressbar"` + `aria-valuenow`, `aria-current="page"` on breadcrumbs.
- **Focus & Motion (`2.4.7` & `2.3.3`):** `2px solid var(--ds-primary)` `:focus-visible` outline on every interactive element (never `outline: none`); global `@media (prefers-reduced-motion: reduce)` collapses all animations to `0.01ms`.
- **Automated Gate:** `@axe-core/playwright` enforces zero WCAG 2.2 AA violations across open, streaming, citations-expanded, error, and offline states (see `docs/test-plan.md`).

---

## Part B · 12-Pillar UI Primitives & Visual Design System

### 01 · Overall Theme (Workman's Desk)
- **Direction:** Modern, minimal, `1px` hairline, pastel semantic accents, workman's desk — function over form.
- **Do:** Keep `90%` of the viewport neutral (Mist Canvas `#F4F7F8` / Midnight `#08111D`, White/Navy surfaces, `1px` hairlines); put operational data above the fold.
- **Don't:** No hero marketing banners, glassmorphism blur, neon gradients, or heavy drop shadows (`shadow-xl`) on routine cards.

### 02 · Typography
- **Typeface:** System Sans / Inter for UI prose; tabular monospace (`ui-monospace`, `font-variant-numeric: tabular-nums`) for all currency amounts, confidence scores (`0.84`), PO/invoice IDs, exit codes, and timestamps.
- **ASEAN Script Readiness:** Minimum `1.5` line-height and `65–72ch` max prose width so Thai (`ใบแจ้งหนี้`), Indonesian, Vietnamese (`Hóa đơn GTGT`), and Malay diacritics never clip.
- **Text Casing Rules:**
  - **Sentence case (default):** All page titles, section headings, card titles, form labels, buttons, navigation items, and notifications (e.g., `Tell us about your workflow`, `Resolve open prerequisites`, `Approve and post`). Faster to scan and calmer than Title Case.
  - **UPPERCASE (micro-labels only):** Strictly `10–12px` tracked (`+0.05em`) table column headers, sidebar group kickers (`WORKSPACE`), acronyms (`AWS`, `MAS TRM`), and ISO currency codes (`SGD`, `USD`). Never use ALL-CAPS for sentences or error banners.
  - **Proper / Brand Case:** Official product, company, and partner names only (`onech Blueprint`, `onech Desk`, `onech Assist`, `onech Studio`, `Hexel`, `1CloudHub`, `Amazon Bedrock`, `SAP S/4HANA`).
  - **`lowercase` / `snake_case` / `camelCase` / `kebab-case` (monospace only):** Reserved exclusively for code, filenames, schema keys, regions, and CLI flags (`requirements.yaml`, `data_residency`, `threadId`, `ap-southeast-1`).
- **Do:** Right-align numeric table columns with `tabular-nums`; default to sentence case everywhere.
- **Don't:** No Title Case on headings or button labels, no proportional digits in financial tables, no ALL-CAPS error paragraphs, no `< 4.5:1` gray helper text.

### 03 · Iconography (Two-Tier Rule)
- **Tier 1 (UI Chrome):** `lucide-react` at a uniform `1.5px` hairline stroke (`16px`/`18px`), always paired with visible text or `aria-label`.
- **Tier 2 (AWS & Partner Services):** **Official AWS Architecture Icons (unmodified)** — plus official SAP and Databricks marks — housed inside uniform `36–38px` neutral `6px`-beveled hairline tiles (`#FFFFFF` Light / `#132234` Dark).
- **Do:** Keep AWS icons unmodified inside neutral beveled tiles.
- **Don't:** Never recolor AWS icons into monochrome pastel; never use unlabeled icon-only buttons for destructive actions (`Reject`, `Post to SAP`).

### 04 · Component Styling (`shadcn/ui` + Radix + AI Elements)
All primitives share a unified **Hexel Beveled Geometry Scale** (`border-radius: 0`, `1px` unbroken diagonal chamfered hairlines rendered via `::after` overlay on non-void elements and border-box gradients on `<input>`):

| Primitive | Bevel Geometry | Signature Treatment |
| --- | --- | --- |
| **Cards (`.sh-card`)** | `9px` 4-corner hairline bevel | Neutral surface + `1px` subtle header bar |
| **Subtle Wells, Tabs & AWS Tiles** | `6px` 4-corner hairline bevel | Nested tray matching parent bevel angle |
| **Primary CTA (`.sh-btn-primary`)** | **`8px` asymmetric bevel** (sharp top-left & bottom-right) | Solid Petrol/Sky fill + **`3px` left accent bar** — unmistakable hero CTA |
| **Callout Cards (`.sh-callout`)** | **`10px` asymmetric bevel** (mirrors Primary CTA) | Subtle pastel surface wash + **`3.5px` left semantic bar** (no heavy top stripe) |
| **Secondary / Outline / Ghost / Destructive Buttons** | `5px` 4-corner hairline bevel | Clearly belongs to Hexel family without competing with Primary CTA |
| **Inputs & Selects (`.sh-input`)** | `5px` 4-corner bevel | `3.17:1` / `3.78:1` accessible border + inline prefix (`SGD`/`USD`) |
| **Radix Switch (`.sh-switch`)** | `5px` beveled track | **Faceted hexagonal thumb** |
| **Status Badges (`.sh-badge`)** | `5px` beveled frame | `2.5px` left semantic spine + `8px` **Hexel micro-pip** (`hex-pip`) |
| **Citation / Filter Chips (`.sh-chip`)** | `5px` beveled neutral frame | Hover lift to Pastel Sky; active state highlighted |
| **Extended Kit** | Same bevel scale | **Breadcrumbs**, **Hexel Pipeline Stepper** (hexagonal step nodes), **Beveled Progress & Threshold Bars** (`80%` alert tick), **Filter Bar**, **Hairline Data Table**, **Beveled Pagination**, and **AI Elements `PromptInput`**. |

- **Do:** At most **one Primary CTA** per card or modal footer; keep data surfaces cleanly orthogonal with crisp `1px` chamfers.
- **Don't:** Never turn tables or inputs into literal honeycombs; never stack competing primary buttons or ship placeholder-only inputs without `<label>`.

### 05 · Color Palette (1CloudHub.com Pastel · WCAG 2.2 AA/AAA Verified)
Derived from `1cloudhub.com` (`#00303F` Deep Petrol, `#5ECAE8` Sky Cyan, `#F87A0B` Signal Orange, `#7EE0D4` Mint, `#F4F7F8` Mist, `#08111D` Midnight):

| Semantic Role | Light Mode (BG / FG / Border) | Light Contrast | Dark Mode (BG / FG / Border) | Dark Contrast |
| --- | --- | --- | --- | --- |
| **Canvas / Ink** | `#F4F7F8` / `#00303F` / `#D5E2E8` | `13.09:1` AAA | `#08111D` / `#EDF4F7` / `#233850` | `17.04:1` AAA |
| **Surface / Muted / Faint** | `#FFFFFF` / `#3B5B68` / `#54707C` | `7.29:1` / `5.27:1` | `#0F1C2C` / `#9EB6C4` / `#839EAE` | `8.13:1` / `6.11:1` |
| **Primary CTA** | `#00303F` / `#FFFFFF` | `14.05:1` AAA | `#5ECAE8` / `#010A14` | `10.51:1` AAA |
| **Pastel Sky (Bedrock AI)** | `#E4F5FA` / `#07546B` / `#A9DFF0` | `7.53:1` AAA | `#102C3B` / `#8ADDF2` / `#21526B` | `9.48:1` AAA |
| **Pastel Mint (Verified / Exit 0)** | `#E6F7F1` / `#135C44` / `#A8DFCD` | `7.17:1` AAA | `#112D26` / `#8AE6CA` / `#1F5246` | `9.99:1` AAA |
| **Pastel Apricot (Review / Warn)** | `#FEF1E4` / `#964300` / `#F5C497` | `6.10:1` AA+ | `#332011` / `#FFB26B` / `#5E381A` | `8.73:1` AAA |
| **Pastel Rose (Error / Exit 10)** | `#FDECEC` / `#942222` / `#F0BABA` | `7.32:1` AAA | `#33171B` / `#F7A1AA` / `#5C272E` | `8.31:1` AAA |
| **Interactive Control Border** | `#7F949E` on `#FFFFFF` | `3.17:1` AA (`1.4.11`) | `#5D7994` on `#0F1C2C` | `3.78:1` AA (`1.4.11`) |

- **Do:** Always reference semantic CSS variables (`--ds-orange-fg` on `--ds-orange-bg`).
- **Don't:** Never use raw `#F87A0B` (`2.63:1`) or raw `#5ECAE8` (`1.89:1`) as light-mode text on white.

### 06 · Notifications (Toasts, Inline Banners & RFC 7807)
- **Visual Form (`.sh-notice`):** Clean neutral `--ds-surface` beveled card (`7px` bevel) + **`3.5px` left semantic rail** + **`24px` hexagonal status icon tile** + monospace correlation chip (`req_8f2a`, `Exit 10`, `Doc #5105609182`) + hairline action/dismiss button.
- **Channel Rules:** Non-blocking confirmation → bottom-right toast (`aria-live="polite"`, auto-dismiss `4–5s`, max stack 3). Blocking conflict / RFC 7807 failure → persistent inline banner (`role="alert"`) or sticky toast until dismissed.
- **Don't:** No full-flooded pastel alarm boxes, no auto-dismissing critical errors in 3 seconds, no raw HTTP 500 stack traces.

### 07 · Branding — Logo, **Hexel** AI Indicator & White-Labeling
- **Primary Mark:** `onech by 1CloudHub` geometric hexagonal node in Petrol with 1CH Sky (`#5ECAE8`) and Orange (`#F87A0B`) signal nodes.
- **Hexel (Architectural AI Companion — 6 States):** Replaces generic spinners and purple sparkles across all surfaces:
  1. **Idle:** Static Petrol hexagon, neutral core (zero motion).
  2. **Thinking:** Smooth Sky perimeter dash sweep (`1.5s`) + breathing core node.
  3. **Streaming:** Concentric Sky hairline ripple synced with Bedrock token output.
  4. **Needs Review:** Calm Apricot (`#F87A0B`) beacon pulse on upper-right vertex.
  5. **Verified:** One-shot `260ms` Mint checkmark draw that settles still.
  6. **Offline:** Static dashed hairline hexagon with hollow core and subtle Rose diagonal slash (VPC/endpoint unreachable or air-gapped zero-backend mode).
- **Customer White-Labeling (Surface 3):** Customer logo and brand tokens own the chat header via `customer.json` CSS variables; `onech` / Hexel stay optional or hidden in customer-facing widgets.
- **Don't:** Never add cartoon eyes, winking mascots, or `"Hi! I'm Hexel!"` chat personas.

### 08 · Motion, Animation & User Focus through Fade
- **Purpose:** Strictly for immediate action feedback (`90ms` button press, `150ms` switch/toast) or drawing attention to a single low-confidence field (finite 2-beat Apricot pulse).
- **User Focus through Fade (Overlays & Drawers):** Whenever a modal, slide-out drawer, or embedded assistant overlay (`onech Assist`, `Share workspace`, `Hexel Technical Translation`) opens, smoothly attenuate the underlying canvas (`180ms ease`) so the user's attention locks onto the active surface while preserving spatial context:
  - *Non-blocking drawers / assistants:* Fade background canvas to `opacity: 0.48–0.55` + `saturate(0.82)` (lifting slightly to `0.68` on hover if host shortcuts remain clickable), restoring `opacity: 1` immediately on close.
  - *Blocking modals:* Use a flat midnight scrim (`rgba(1, 10, 20, 0.50–0.55)`) with `Esc` and backdrop-click dismissal — never heavy `backdrop-filter: blur()` glassmorphism.
- **Reduced Motion:** Global `prefers-reduced-motion: reduce` collapses all durations to `0.01ms`.
- **Don't:** No infinite bouncing elements, no slow `500ms+` spring modals, no parallax effects, and never leave a 100%-contrast background competing behind an open overlay.

### 09 · Dark Mode Variant (`#08111D` Midnight)
- **Elevation:** Communicated via subtle midnight navy luminance steps (`#08111D` Canvas → `#0F1C2C` Surface → `#16263A` Subtle) rather than shadows.
- **Primary Inversion:** Flips from Deep Petrol (`#00303F`) in Light to 1CH Sky (`#5ECAE8` with `#010A14` ink, `10.51:1`) in Dark.
- **Don't:** Never use pure `#000000` with `#FFFFFF` neon text (causes halation on monitors/TVs).

### 10 · Shortcuts & Keyboard Navigation
- **Zero-Mouse HITL:** `j` / `k` move queue selection, `a` approve, `e` flag for edit / export, `1`–`4` jump authoring steps, `?` toggle shortcut modal, `Esc` dismiss modal/drawer.
- **Input Safety:** Single-key shortcuts automatically pause whenever focus is inside `<input>`, `<textarea>`, or `<select>`.
- **Don't:** Never hijack native browser shortcuts (`⌘L`, `⌘R`, `⌘T`, `⌘W`) or remove `:focus-visible` outlines.

### 11 · Tone, Voice & Microcopy (`Fact → Impact → Fix`)
- **Formula:** State the exact **Fact** (rule/status/ID) → **Impact** (what is blocked or held) → **Fix** (concrete next action).
- **Action Labels:** Always `Verb + Noun` (`Approve & Post to SAP`, `Reject & Return to Vendor`, `Fix Model`) — never vague `OK / Cancel`.
- **Don't:** Zero `"Oops! Something went wrong 😅"` or `"All caught up! 🎉"` filler in regulated enterprise workflows.

### 12 · Status Indicators & Semantic Color Mapping
Every operational state pairs **hue + distinct shape/border + explicit label** (colorblind-safe):

| State | Visual Primitive | Token | Motion | Usage |
| --- | --- | --- | --- | --- |
| **Healthy / Verified** | Solid bevel + Hexel pip + label | Pastel Mint (`7.2:1`) | Static | Connected, `compose` Exit 0, auto-posted (`≥ 0.95`) |
| **AI Active / Syncing** | Solid bevel + Hexel pip + label | Pastel Sky (`7.5:1`) | Hexel trace/ripple | Bedrock extraction, streaming, shadow replay |
| **Warning / Review** | Solid bevel + Hexel pip + label | Pastel Apricot (`6.1:1`) | Finite 2-beat beacon | HITL review, pricing `> 30d` stale, budget `≥ 80%` |
| **Blocking Error** | Solid bevel + Hexel pip + label | Pastel Rose (`7.3:1`) | Static (persistent) | `compose` Exit 10/11, SAP 422, residency conflict |
| **Offline / Unreachable** | **Dashed border + slash glyph** + label | Muted + Dashed (`5.3:1`) | Static | Bedrock VPC offline, zero-backend static mode |
| **Draft / Neutral** | Solid bevel + Hexel pip + label | Subtle Mist (`5.3:1`) | Static | Unsaved draft, queued batch, archived eval |
