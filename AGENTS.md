# AGENTS.md — Mandatory Engineering & Design Contract for `onech-aiapps`

All AI coding agents and human contributors MUST follow this contract before writing or modifying any UI, frontend, or CLI code in this repository.

## 1. Mandatory Pre-Flight Reading (Before Writing Any UI Code)
1. Read [`docs/ux-spec.md`](docs/ux-spec.md) in full.
2. Import design tokens from [`design/tokens.css`](design/tokens.css) (and [`design/tokens.json`](design/tokens.json)) — **never invent or hardcode hex colors**.
3. Open the matching approved HTML reference prototype in `docs/ux-prototypes/` before implementing any surface:
   - **Primitives Playbook:** `docs/ux-prototypes/onech_ui_primitives_specimen.html`
   - **Surface 1 (`onech Blueprint`):** `docs/ux-prototypes/onech_surface1_authoring_ui.html`, `onech_blueprint_pages.html`, `onech_blueprint_emails.html`
   - **Surface 2 (`onech Desk`):** `docs/ux-prototypes/onech_surface2_desk.html`
   - **Surface 3 (`onech Assist`):** `docs/ux-prototypes/onech_surface3_assist.html`
   - **Surface 4 (`onech Studio`):** `docs/ux-prototypes/onech_surface4_studio.html`
   - **End-to-End 5-Surface Journey & CLI (`onech`):** `docs/ux-prototypes/onech_user_journey.html`

## 2. Locked UI Stack (Do Not Substitute)
- `shadcn/ui` + Radix UI (`radix-ui`), Tailwind CSS v4, `lucide-react` (`1.5px` stroke), Vercel AI SDK (`ai`, `@ai-sdk/react`, AI Elements), `@tanstack/react-query`, `zod`, `class-variance-authority`, `clsx`, `tailwind-merge`.
- **Forbidden:** AWS Cloudscape, Deep Chat, Material UI, Ant Design, Chakra UI, or custom unverified color palettes.
- **AI Runtime:** Amazon Bedrock in customer's region (default `ap-southeast-1`) + System-1 fast intent classification (`typesafe.ai` / Jev pattern).

## 3. Non-Negotiable Visual & UX Invariants
1. **Hexel Beveled Geometry (`border-radius: 0`):** Never use `rounded-md` / `rounded-lg` / `rounded-full` on Hexel cards, buttons, inputs, badges, or notices. Use the chamfer classes from `design/tokens.css`.
2. **Primary CTA (`.sh-btn-primary`):** Always use the exact **2-corner asymmetric `8px` bevel** (top-right + bottom-left chamfer, sharp top-left & bottom-right) + `3px` left accent bar.
3. **Sentence case by default:** All headings, labels, buttons, nav items, and notices MUST use sentence case (never Title Case). UPPERCASE is strictly limited to `10–12px` tracked table headers, sidebar kickers, acronyms (`AWS`, `MAS TRM`), and ISO currency codes (`SGD`, `USD`).
4. **Extensible Multi-Select by Default:** Every option group defaults to multi-select (except strictly mutually exclusive choices like Yes/No) and ALWAYS includes an inline `+ Add other…` free-text input.
5. **Source-Proof Grounding (Surface 2 `onech Desk`):** Always pair extracted fields with visual/audio proof on the source artifact. Highlight **only low-confidence items by default** (amber) to reduce visual clutter, with an optional `Show high-confidence` toggle (emerald). Apply across Documents (bounding boxes), Audio (waveform + timestamp jump + synced transcript), Emails/Tickets (inline spans), and Images (ROI boxes).
6. **User Focus through Fade:** When an embedded drawer/assistant (`onech Assist`) opens, smoothly fade the underlying host canvas (`opacity: 0.48`, `saturate(0.82)`, `180ms ease`). For blocking modals, use a flat midnight scrim (`rgba(1, 10, 20, 0.54)`) — never heavy `backdrop-filter: blur()` glassmorphism.
7. **Draft-Only Calibration (Surface 4 `onech Studio`):** Never add a direct "Publish to Production" button in `onech Studio`; all changes MUST export as a Git pull request gated by `onech eval --gate`.
8. **Zero Internal Jargon in Customer UI:** Never expose `"ejectable"`, `"Bucket 2"`, `"Zero-TPRM"`, or raw YAML/JSON on customer-facing canvases (keep technical translations inside the 1CloudHub Staff drawer or Tier-3 collapsed traces).

## 4. Verification Gates Before Opening / Updating a PR
- Run `bash scripts/check-design-tokens.sh` to verify zero hardcoded hex colors, zero `rounded-*` regressions, and zero banned jargon.
- Verify Light Mist (`#F4F7F8`) and Dark Midnight (`#08111D`) in headless Chrome with `@axe-core/playwright` (zero WCAG 2.2 AA violations) and zero console errors.
