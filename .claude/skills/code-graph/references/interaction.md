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
   - **Modules:** Called non-entrypoint files with `hasDefinitions === true` (`!f.isEntrypointFile && f.defCount > 0`), including step `main.py` modules absorbed into orchestrator DAG stages, numbered by `execOrder` (`1.`, `2.`, …), with module tint dots and shortest unique parent-qualified `fileDisplayName` labels when basenames collide (`extract/main.py`); omitted when zero called modules have definitions. Entrypoint files appear **once** under **Entrypoints** rather than in an `"Entrypoint files"` subgroup in **Modules**.
   - **Artifacts & Diagnostics** *(omitted when empty)*: `Data & Artifacts` and `Diagnostics`.
3. **Column 2 — Entrypoints Navigation (`#subnav`, Entrypoints & Routes Only):**
   - Shown ONLY for **Entrypoints** (`flow`) and **All Routes & Commands** (`allRoutes`):
     - Stage-enabled or multi-stage flows: `stageKind === "stages"` always renders the stage subnav (even with 1 stage, such as a notebook), including step-group descriptions (`callee → assignedVar`, consecutive same-callee merged as `×N`); multi-stage flows also show `All Stages` / `All Phases` / `All Tasks` separated above clean titles + step counts (`All Tasks` / `Tasks (N)` when `stageKind === "tasks"`, `All Phases` / `Phases (N)` when `stageKind === "phases"`).
     - Single-stage flows with `>= 2` steps: `Steps (N)` outline jumping directly to `#step-anchor-<id>`.
   - Hidden on **Project Map**, **Dependencies & Config**, single-step flows, all **Modules** pages, **Data & Artifacts**, **Diagnostics**, and live search.
4. **Column 3 — Main Reading Pane (`#content`):**
   - **Project Map:** `#module-map` uses `user-select: none` across canvas and SVG text so dragging never selects text, attaches `setPointerCapture` only inside `pointermove` after dragging `> 4px`, offsets bidirectional `A ↔ B` curves/pills symmetrically, and separates desktop/mobile hover card placement cleanly. Hovering previews `.ov-hover-card`; clicking any card or edge **pins** the highlight (`.selected`, `.m-edge.hi`, neighbors illuminated, rest dimmed) and locks `.ov-hover-card.pinned` with clickable neighbor links (including file `Reads`/`Writes` and artifact `Written by`/`Read by`) and `Open →` action buttons; double-clicking opens the target, and clicking empty canvas or pressing `Esc` clears the pin.
   - **Dependencies & Config:** Shows imported third-party packages mapped to clickable file pills, declared & runtime packages (`pyproject.toml`, `requirements*.txt`, operator `PIP_PACKAGES`), and discovered configs split into **DAG & Pipeline** (with clickable `Variable` `cfg.sources` pills and `required` vs. safe default or `(defaulted)` key badges), **Application**, and **Project & Tooling** tables — strictly **key/section names and safe defaults only**.
   - **Entrypoints:**
     - *Spine phases & DAG tasks:* Renders spine phases (`groupPhases` before `groupConsecutiveSteps`: phase title, anchor step, prep detail items, or a single unanchored `.phase-block` titled by delegate/entrypoint when an unsectioned flow has only same-file calls) for unsectioned entrypoints (`stageKind === "phases"`, opening on `All Phases`) and inside Airflow DAG task stages (`stageKind === "tasks"`, showing clickable `← after <stage>` / `→ feeds <stage>` `stageEdges` nav chips, `Task N of M` labels, `if <cond>` / `dummy` / operator badges, `.op-meta-strip`, and `fileIds[]` stage pills).
     - *Steps, notebooks & sections:* Indents nested closure steps (`↳ in <scope>`), renders notebooks (`stageKind === "stages"`) as a single filename-titled stage with heading `.step-crumb` breadcrumbs (or a flow-level empty message when 0 steps), groups sectioned scripts by section, merges consecutive same-target calls (`#3–5` with `×3`), separates `.step-code-line` args/outputs, renders per-step `if <cond>` badges, and deduplicates shared `uses #N` links (`splitGroupDeps`). Keyboard `[` and `]` step prev/next stages on multi-stage flows.
     - *Defined in this file (`N`):* Rendered once per entrypoint file below the steps via `makeFnAcc`, badging each local symbol as `"in flow · step #N"` (jumping to `#step-anchor-<id>`), `"flow entrypoint"` (including `flow.delegatedTo`), clickable `"route · <title>"` for sibling routes in the same file, or `"not called directly"`.
   - **Modules, Artifacts & Live Search:**
     - *Collapsible function accordions:* `makeFnAcc` with `Expand All` / `Collapse All`, distinct `Stage #N` vs. `Module rank #M` and neutral module badges, file `purpose`, `Uses`/`Used by` pills, and param tables. Function accordions separate `Called by` / `Calls` (`call` edges) cleanly from dedicated `Reads` / `Writes` artifact rows (`read` / `write` edges), while dataset artifact accordions display `dataset`, `zone`, `namespace`, `mode`, and `partition_by`, and Data & Artifacts exposes `Expand All` / `Collapse All`.
     - *Execution-ordered calls & context banners:* `Calls` (`makeFnCallsSection` / `makeFnCallRow`) renders an ordered vertical list matching execution/source order (`parentLine` → nested rank → `stepNum` → `line`); `Called by` keeps per-callsite `file:line` chips sorted by matched step `#N` (`execOrder` → `line` fallback). Cross-links propagate callsite context into `.ctx-banner` (`← Step #N`, dismissible via `Esc`) and `.ctx-active` highlights.
     - *Search & shortcuts:* `/` opens `#sidebar` on mobile and focuses `#search` (searching all `FILES`, functions, DAG stages/tasks, steps, artifacts/datasets, and dependencies/configs); `Enter` opens the first result; shortcuts ignore modifier keys (`ctrl`/`meta`/`alt`) and form inputs.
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
uv run --no-sync ruff check .claude/skills/code-graph/scripts/
```

Manual spot-checks in browser (`file://...html`):
- [ ] **Project Map:** Dragging pans cleanly without selecting text (`user-select: none`); single-clicking pins highlight and inspector (`Reads`/`Writes`, clickable writers/readers, `Open →` actions); double-clicking opens targets; empty canvas click or `Esc` clears pin.
- [ ] **Sidebar & Subnav:** Long names wrap cleanly; `.col-resizer` handles resize on desktop without starving `#content` or resetting zoom.
- [ ] **Dependencies & Config:** Third-party imports, declared & runtime packages (`PIP_PACKAGES`), separated DAG/App/Project config keys, clickable `Variable` `cfg.sources` pills, and `(defaulted)` safe defaults appear while `.env`/secret values stay excluded.
- [ ] **Entrypoints:** Subnav adapts (`Tasks`/`Stages`/`Phases`/`Steps`, 1-stage notebooks show `Stages` with descriptions), DAG stages show `stageEdges` (`← after` / `→ feeds`), `Task N of M`, conditional/dummy/operator strips, and `fileIds[]` pills; notebooks show `.step-crumb` breadcrumbs (or flow empty message); steps merge (`×N`), show per-step `if ...` badges, indent `↳ in <scope>` closures, and collapse same-file spines; **`Defined in this file (N)`** badges `"in flow · step #N"`, `"flow entrypoint"`, sibling `"route · ..."`, or `"not called directly"`.
- [ ] **Modules & Artifacts:** `makeFnAcc` shows `Stage #N` vs. `Module rank #M`, separates `Called by` / `Calls` from `Reads` / `Writes`, keeps ordered `Calls` (`fn-call-list`), per-callsite `Called by` chips, `#N` badges, `.ctx-banner` + `.ctx-active` highlights (dismissible with `Esc`), dataset badges, and `Expand All` / `Collapse All` on Data & Artifacts.
