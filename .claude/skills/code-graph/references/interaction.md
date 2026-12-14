# Interaction & Security Contract

Read this before changing `scripts/graph-template.html`.

## Layout — Adaptive Sidebar + Entrypoint Subnav Menu

1. **Palette & Module Identity (`data-theme="dark" | "light"`):**
   - Neutral-first GitHub Primer / Linear scale (dark `#0d1117`/`#161b22`/`#e6edf3`, light `#ffffff`/`#f6f8fa`/`#1f2328`) with a single primary blue accent (`#58a6ff` dark / `#0969da` light).
   - Six harmonious low-saturation module tint classes (`.mod-t0`..`.mod-t5`) style `.file-pill` badges and tiny `.mod-dot` / SVG `.m-mod-dot` indicators consistently across Sidebar, Project Map, Entrypoints, and Modules without raw rainbow stripes.
2. **Column 1 — Left Sidebar (`#sidebar`):**
   - Project title, summary counts, Light/Dark theme toggle (`☀ Light` / `☾ Dark`), and live search (`/` to focus, `Esc` to clear).
   - **Overview:** `◈ Project Map` (one project-wide full-canvas topology map, `#subnav` hidden) and `⊞ Dependencies & Config` *(when package manifests, third-party imports, or safe config files exist)*.
   - **Entrypoints** *(omitted when zero entrypoints exist)*: `≡ All Routes & Commands` (multi-route APIs/CLIs) plus `▸` per notebook, Airflow DAG, route, CLI command, or script.
   - **Modules:** ONLY non-entrypoint files with `hasDefinitions === true` (`!f.isEntrypointFile && f.defCount > 0`, including step `main.py` modules absorbed into orchestrator DAG stages), ordered by `execOrder` (`1.`, `2.`, …) with module tint dots and shortest unique parent-qualified `fileDisplayName` labels when basenames collide (`extract/main.py`); omitted when zero non-entrypoint modules exist.
   - **Artifacts & Diagnostics** *(omitted when empty)*: `Data & Artifacts` and `Diagnostics`.
3. **Column 2 — Entrypoints Navigation (`#subnav`, Entrypoints & Routes Only):**
   - Shown ONLY for **Entrypoints** (`flow`) and **All Routes & Commands** (`allRoutes`):
     - Multi-stage flows: `All Stages` / `All Phases` / `All Tasks` separated above clean titles + step counts (`All Tasks` / `Tasks (N)` when `stageKind === "tasks"`, `All Phases` / `Phases (N)` when `stageKind === "phases"`).
     - Single-stage flows with `>= 2` steps: `Steps (N)` outline jumping directly to `#step-anchor-<id>`.
   - Hidden on **Project Map**, **Dependencies & Config**, single-step flows, all **Modules** pages, **Data & Artifacts**, **Diagnostics**, and live search.
4. **Column 3 — Main Reading Pane (`#content`):**
   - **Project Map:** `#module-map` uses `user-select: none` across canvas and SVG text so dragging never selects text, and attaches `setPointerCapture` only after dragging `> 4px` so card and edge clicks always navigate. File edges show distinct called function counts (`N functions`), and hovering an edge or file card displays `.ov-hover-card` (`X calls Y` with `×N` function chips directly — no summary count line — and plain `Calls` / `Called by` groups).
   - **Dependencies & Config:** Shows imported third-party packages mapped to clickable file pills, declared dependencies (`pyproject.toml`, `requirements*.txt`), and discovered config files split into separate tables — **DAG & Pipeline Configuration**, **Application Configuration**, and **Project & Tooling Configuration** — showing **top-level key/section names only** (never `.env` secrets or raw config values).
   - **Entrypoints:** Shows spine phases (`groupPhases` before `groupConsecutiveSteps`: phase title, highlighted anchor step, and smaller clickable prep detail items) for unsectioned entrypoints (`stageKind === "phases"`, opening on `All Phases` by default) and inside each Airflow DAG task stage (`stageKind === "tasks"`). Explicit multi-section flows (`stageKind === "stages"`) group by section, merge consecutive repeated calls to the same target (`#3–5` with `×3`, single tinted module pill, single docstring), separate args → output onto `.step-code-line`, deduplicate shared `uses #N` links (`splitGroupDeps`), and render any local non-entrypoint helper functions in a collapsed `Local Functions in <file>` section at the bottom.
   - **Modules:** Classic 2-column collapsible function rows (`makeFnAcc` with `Expand All` / `Collapse All`, `Uses` / `Used by` tinted file pills, bold function names paired with muted parameter signatures, parameter tables, and clickable `Called by` / `Calls` chips sorted by first callsite source line `e.calls[0].line` with deterministic name/id tie-breaking — reflecting source-code order rather than a runtime execution guarantee across loops/branches). Clicking a function from Entrypoints or Search jumps to the module (or its Entrypoint local functions section) and auto-expands & flashes `#fn-acc-<id>`.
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
- [ ] Dragging on the Project Map pans cleanly without selecting text (`user-select: none`); clicking cards or edges navigates immediately, and edge hover shows `fn ×N` chips directly with plain `Calls` / `Called by` file groups.
- [ ] **Dependencies & Config** lists third-party imports, declared packages, and separated DAG/App/Project config key names while strictly excluding `.env` secrets and raw values.
- [ ] **Entrypoints** opens a clean 2nd-column `Stages`/`Phases`/`Tasks`/`Steps` menu, renders phase anchors with smaller prep details, excludes entrypoint files from **Modules**, merges consecutive repeated calls (`×N`), and deduplicates shared `uses #N` links.
- [ ] **Modules** keeps the 2-column collapsible function list (`Expand All` / `Collapse All`), source-ordered `Calls` / `Called by` chips, tinted module pills, and auto-expanding cross-links.
