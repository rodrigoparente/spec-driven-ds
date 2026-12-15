# Interaction & Security Contract

Read this before changing `scripts/graph-template.html`.

## Layout — Adaptive Sidebar + Entrypoint Subnav Menu

1. **Palette & Module Identity (`data-theme="dark" | "light"`):**
   - Neutral-first GitHub Primer / Linear scale (dark `#0d1117`/`#161b22`/`#e6edf3`, light `#ffffff`/`#f6f8fa`/`#1f2328`) with a single primary blue accent (`#58a6ff` dark / `#0969da` light).
   - Six harmonious low-saturation module tint classes (`.mod-t0`..`.mod-t5`) style `.file-pill` badges and tiny `.mod-dot` / SVG `.m-mod-dot` indicators consistently across Sidebar, Project Map, Entrypoints, and Modules without raw rainbow stripes.
2. **Column 1 — Left Sidebar (`#sidebar`) & Resizers (`.col-resizer`):**
   - Both `#sidebar` and `#subnav` start with generous responsive `clamp(...)` widths, wrap long file/function/stage titles across lines (`overflow-wrap: anywhere`, never overflowing), and expose drag-to-resize `.col-resizer` handles between columns on desktop viewports.
   - Project title, summary counts, Light/Dark theme toggle (`☀ Light` / `☾ Dark`), and live search (`/` to focus, `Esc` to clear).
   - **Overview:** `◈ Project Map` (one project-wide full-canvas topology map, `#subnav` hidden) and `⊞ Dependencies & Config` *(when package manifests, third-party imports, or safe config files exist)*.
   - **Entrypoints** *(omitted when zero entrypoints exist)*: `≡ All Routes & Commands` (multi-route APIs/CLIs) plus `▸` per notebook, Airflow DAG, route, CLI command, or script.
   - **Modules:** All files with `hasDefinitions === true` (`f.defCount > 0`), split into called modules (including step `main.py` modules absorbed into orchestrator DAG stages) ordered and numbered by `execOrder` (`1.`, `2.`, …) and a separate unnumbered **`Entrypoint files`** subgroup for entrypoint files defining functions/classes, with module tint dots and shortest unique parent-qualified `fileDisplayName` labels when basenames collide (`extract/main.py`); omitted when zero modules have definitions.
   - **Artifacts & Diagnostics** *(omitted when empty)*: `Data & Artifacts` and `Diagnostics`.
3. **Column 2 — Entrypoints Navigation (`#subnav`, Entrypoints & Routes Only):**
   - Shown ONLY for **Entrypoints** (`flow`) and **All Routes & Commands** (`allRoutes`):
     - Stage-enabled or multi-stage flows: `stageKind === "stages"` always renders the stage subnav (even with 1 stage, such as a notebook), including step-group descriptions (`callee → assignedVar`, consecutive same-callee merged as `×N`); multi-stage flows also show `All Stages` / `All Phases` / `All Tasks` separated above clean titles + step counts (`All Tasks` / `Tasks (N)` when `stageKind === "tasks"`, `All Phases` / `Phases (N)` when `stageKind === "phases"`).
     - Single-stage flows with `>= 2` steps: `Steps (N)` outline jumping directly to `#step-anchor-<id>`.
   - Hidden on **Project Map**, **Dependencies & Config**, single-step flows, all **Modules** pages, **Data & Artifacts**, **Diagnostics**, and live search.
4. **Column 3 — Main Reading Pane (`#content`):**
   - **Project Map:** `#module-map` uses `user-select: none` across canvas and SVG text so dragging never selects text, and attaches `setPointerCapture` only after dragging `> 4px`. File edges show distinct called function counts (`N functions`), and hovering an edge or file card previews `.ov-hover-card`. Clicking any card or edge **pins** the highlight (`.selected`, `.m-edge.hi`, neighbors illuminated, rest dimmed) and locks `.ov-hover-card.pinned` with clickable neighbor links and explicit `Open →` action buttons instead of redirecting immediately; double-clicking opens the target, and clicking empty canvas or pressing `Esc` clears the pin.
   - **Dependencies & Config:** Shows imported third-party packages mapped to clickable file pills, declared dependencies (`pyproject.toml`, `requirements*.txt`), and discovered config files split into separate tables — **DAG & Pipeline Configuration**, **Application Configuration**, and **Project & Tooling Configuration** — showing **top-level key/section names only** (never `.env` secrets or raw config values).
   - **Entrypoints:** Shows steps and stages only — spine phases (`groupPhases` before `groupConsecutiveSteps`: phase title, highlighted anchor step, and smaller clickable prep detail items, or a single `.phase-block` titled by delegate/entrypoint name with steps in source order when an unsectioned flow has only same-file top-level calls) for unsectioned entrypoints (`stageKind === "phases"`, opening on `All Phases` by default) and inside each Airflow DAG task stage (`stageKind === "tasks"`, with stage headers rendering one file pill per file in `fileIds[]` opening that file's Modules page). When a step invokes a local nested callback (`nestedInStepId` / `viaScope`), nested steps render indented below the parent step (`↳ in <scope>`). Notebook flows (`stageKind === "stages"`) render a single filename-titled stage containing all steps in order (with per-step heading breadcrumbs via `.step-crumb` stripped of leading author numbering, and a flow-level empty-step message when a notebook has 0 steps), while multi-section scripts (`stageKind === "stages"`) group by section. Both merge consecutive repeated calls to the same target (`#3–5` with `×3`, single tinted module pill, single docstring), separate args → output onto `.step-code-line`, and deduplicate shared `uses #N` links (`splitGroupDeps`). Clicking any defined function (step, nested step, callsite chip, or `Calls` row) opens its Modules accordion (`fn-acc-<id>`).
   - **Modules:** Classic 2-column collapsible function rows (`makeFnAcc` with `Expand All` / `Collapse All`, `Uses` / `Used by` tinted file pills, bold function names paired with muted parameter signatures, parameter tables). `Calls` (`makeFnCallsSection` / `makeFnCallRow`) renders as an ordered vertical step-like call list (`1.`, `2.`, with `↳` indentation for scoped nested callbacks, docstrings, arguments, file pills, `#N` `.step-badge`, and `L<line>`) matching Entrypoints execution/source order (`parentLine` → nested rank → `stepNum` → `line`); `Called by` keeps per-callsite `file:line` chips (`in <scope>`) sorted by matched Entrypoint step `#N` (with `execOrder` → `line` fallback). Cross-links propagate callsite context so the destination auto-expands, displays a persistent `.ctx-banner` with `← Step #N`, and highlights the exact matching chip/row/step with `.ctx-active`.
   - **Diagnostics:** Groups `Parse Errors`, `Call Cycles`, and `Unresolved Dynamic Calls` into clear subsections leading with the unresolved expression and reason badge and placing the clickable caller chip on the right.

## Security & Offline Contract

- Single standalone HTML file: inline CSS, inline JS, inline SVG, compact inline JSON inside `<script id="graph-data" type="application/json">`.
- **Single placeholder:** `%%GRAPH_DATA%%` MUST appear **exactly once** in `graph-template.html` (never inside comments).
- **Zero external requests:** No CDN, no external fonts, no network APIs. Only `http://www.w3.org/2000/svg` appears as the SVG XML namespace.
- **Strict DOM APIs only:** All dynamic HTML and SVG construction uses `document.createElement`, `document.createElementNS`, `setAttribute`, `textContent`, `replaceChildren`, and `appendChild` without unsafe HTML string injection.
- **Strict CSP:** `default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none';`.
- **Safe JSON escaping:** `render.py` escapes `<`, `>`, `&`, U+2028, and U+2029 before substituting `%%GRAPH_DATA%%`.

## Verification Checklist

Automated:
```bash
uv run --no-sync pytest .claude/skills/code-graph/scripts/test_code_graph.py -v
```

Manual spot-checks in browser (`file://...html`):
- [ ] Dragging on the Project Map pans cleanly without selecting text (`user-select: none`); single-clicking any card or edge pins its highlight and interactive inspector (`Open →` / clickable neighbors), double-clicking opens it, and clicking empty canvas or `Esc` clears the pin.
- [ ] Sidebar and subnav menus accommodate long file/stage names cleanly with wrapping and drag-to-resize handles (`.col-resizer`).
- [ ] **Dependencies & Config** lists third-party imports, declared packages, and separated DAG/App/Project config key names while strictly excluding `.env` secrets and raw values.
- [ ] **Entrypoints** opens a clean 2nd-column `Stages`/`Phases`/`Tasks`/`Steps` menu (always showing `Stages` when `stageKind === "stages"`, even for 1-stage notebooks, with `callee → assignedVar` / `×N` descriptions), shows only steps/stages (with `fileIds[]` stage pills opening Modules), shows per-step heading breadcrumbs on notebooks and a flow-level empty message for 0-step notebooks, renders phase anchors with smaller prep details (or a single unanchored `.phase-block` in source order for same-file-only entrypoints) and indented nested callback steps (`↳ in <scope>`), separates `Entrypoint files` (unnumbered) from `execOrder`-numbered called modules in **Modules**, merges consecutive repeated calls (`×N`), and deduplicates shared `uses #N` links.
- [ ] **Modules** keeps the 2-column collapsible function list (`Expand All` / `Collapse All`), renders `Calls` as an ordered vertical list (`fn-call-list`) matching execution/source order, renders `Called by` as per-callsite `file:line` chips sorted by step `#N` (with `execOrder` → `line` fallback), exposes clickable `#N` jump-back step badges, and displays persistent `.ctx-banner` + `.ctx-active` highlights across cross-links.
