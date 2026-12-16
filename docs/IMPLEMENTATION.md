# Implementation steps

This is the concrete build order for the viewer. Each step ends with
something runnable and testable. The pilot target is
`uls-aihw/ulspcba-pc-g3-rx` (KiCad 10 schematic + board).

See [`PLAN.md`](PLAN.md), [`MODERN-FEATURES.md`](MODERN-FEATURES.md),
[`ARCHITECTURE.md`](ARCHITECTURE.md), [`REALTIME.md`](REALTIME.md) and
[`API.md`](API.md) for the product and design context.

## Current status (MVP)

Implemented: scaffold, KiCad 10 schematic/PCB parser, schematic connectivity
(validated against KiCad netlist export on the pilot), scene normalization and
cache, read-only API, schematic and PCB PixiJS renderers, click-to-highlight
nets, cursor-centred zoom, synchronized split view with link map, modern
theming, PCB layer transparency/object opacity/presets/filters, BOM and stackup
views, command palette, deep links, SSE watcher with state-preserving reloads,
and backend/frontend tests.

Remaining per the phases below: P1 items (ERC/DRC markers, measurement, live
insets, variants, custom theme editor, export, deployment packaging) and P2
items (revision comparison, comments, presence, 3D, embed mode).

## Milestone overview

| # | Step | Deliverable | Depends on |
| --- | --- | --- | --- |
| 0 | Scaffold and tooling | Backend + frontend dev loop, tests, CI | — |
| 1 | KiCad reader and scene model | Parsed schematic/PCB scenes for the pilot | 0 |
| 2 | Schematic connectivity | Net map matching KiCad netlist | 1 |
| 3 | Backend API and cache | Read-only project/scene endpoints | 1, 2 |
| 4 | Frontend shell and camera | Themed app shell, cursor-centered zoom | 0 |
| 5 | Schematic renderer MVP | Browse sheets and highlight nets | 3, 4 |
| 6 | PCB renderer + appearance panel | Layers, transparency, presets, net highlight | 3, 4 |
| 7 | Synchronized split view | Shared net/ref selection across panes | 5, 6 |
| 8 | Realtime updates | SSE updates preserving state | 2, 3, 5–7 |
| 9 | P1 server/data views | Project browser, BOM/variants, stackup, checks, measure, insets | 7, 8 |
| 10 | P2 review, comparison and 3D | Diff, comments, 3D, embed mode | 8, 9 |

Do not start a later step before its dependency has a working test. Small
vertical slices are fine; for example, implement PCB net highlighting on one
fixture before building all technical layers.

---

## Step 0 — Repository scaffold and tooling

**Goal:** one command runs backend, frontend and tests.

Tasks:

- [ ] Add `backend/pyproject.toml` (Python 3.13): FastAPI, Uvicorn,
      `watchfiles`, Pydantic, pytest, httpx, ruff; dev extras.
- [ ] Add backend layout:
      `backend/app/{main.py,config.py,api/}`, `backend/kicad/`,
      `backend/tests/`.
- [ ] Add `backend/app/main.py` with `/api/health`, static frontend mount and
      CORS/dev proxy setup.
- [ ] Add `frontend/package.json` with Vite, TypeScript, Svelte 5, Tailwind
      CSS, PixiJS 8, Vitest and Playwright (current LTS Node).
- [ ] Add frontend layout:
      `frontend/src/{app.css,main.ts,App.svelte}`, `src/lib/{api,stores,theme,camera,render,ui}/`,
      `frontend/tests/`.
- [ ] Configure Vite dev proxy `/api` → `http://127.0.0.1:8000`.
- [ ] Add `Makefile` targets: `dev-backend`, `dev-frontend`, `test`,
      `lint`, `build`, `e2e`.
- [ ] Add a tiny synthetic KiCad 10 fixture under `fixtures/minimal/`
      (one sheet with two resistors, one net label, one board with two pads
      and a track). Keep the pilot project external; configure its path via
      `VIEWER_ROOTS`.
- [ ] Add CI: ruff + pytest, eslint/svelte-check + vitest, frontend build,
      Playwright smoke.

Exit criteria:

- `make dev-backend` serves `/api/health`; `make dev-frontend` loads the shell.
- `make test` runs backend and frontend unit tests.
- CI is green on `main`.

---

## Step 1 — KiCad s-expression reader and project discovery

**Goal:** parse real KiCad 10 files into an inspection-friendly AST.

Tasks:

- [ ] Implement a tokenizer/parser for KiCad s-expressions with line/column
      errors, preserving atoms, strings and nested lists.
- [ ] Support comments/format variants and tolerate unknown KiCad tokens
      without failing the parse.
- [ ] Implement project discovery:
  - find `.kicad_pro`, root `.kicad_sch`, child sheets and `.kicad_pcb`;
  - resolve sheet hierarchy including repeated sheet instances (`sheet_instances`
    / embedded instance data);
  - reject paths outside configured roots (safe path resolver).
- [ ] Parse schematic top-level entities: `lib_symbols`, `symbol`, `wire`,
      `bus`, `junction`, `label`, `global_label`, `hierarchical_label`,
      `sheet`, `sheet_instances`, `no_connect`, `text`, `polyline`, title
      block, `net_settings`/net classes, DNP/BOM fields, variants where present.
- [ ] Parse PCB entities: `general`, `layers` (including user layers, group
      names, types, colors), `setup`/stackup, `footprints` + pads, `segment`,
      `arc`, `via`, `zone` + filled polygons, board outline graphics, net names
      and properties, variants/DNP fields.
- [ ] Store raw parse trees for debugging; add serializer/normalizer helpers.

Tests:

- [ ] Unit tests for parser errors with line/column.
- [ ] Parse `fixtures/minimal/` and the pilot project without errors.
- [ ] Golden/snapshot test of key extracted metadata (title, sheet count, board
      layer count, footprint count, net names).

Exit criteria: both pilot schematic and board parse end-to-end in tests.

---

## Step 2 — Schematic connectivity and net map

**Goal:** clicking any wire/label/pin resolves to the complete net.

Tasks:

- [ ] Build connector geometry from parsed items: wire endpoints and
      intersections, bus entries, junctions, labels, global labels,
      hierarchical labels, sheet pins, power symbols, symbol pins.
- [ ] Implement union-find connectivity with rules for:
  - wire touching pin/label/junction points;
  - KiCad 10 hop-over crossings (do **not** connect non-junction crossings);
  - local, global and hierarchical labels across sheet hierarchy;
  - repeated sheet instances resolving to instance-specific net membership;
  - power symbols merged by power net name (handle `PWR_FLAG` correctly);
  - no-connect markers.
- [ ] Produce canonical net IDs and names, including stable lookup tables:
      item ID → net ID, pin → net ID, net → connected items/points.
- [ ] Compute per-net summary for the schematic: pins, components, sheets.
- [ ] Validate against KiCad:
  - [ ] Add a fixture dump generated by
        `kicad-cli sch export netlist --format kicadxml` (verify the exact
        installed command output).
  - [ ] Test that each component pin's net matches the exported netlist.
  - [ ] Add tests for the pilot receiver including power symbols and
        global/hierarchical labels on `ir_amp.kicad_sch`.

Exit criteria: connectivity test passes on minimal fixture and pilot project;
no false connections at crossing wires.

---

## Step 3 — Scene normalizer, cache and backend API

**Goal:** browser gets normalized scenes without parsing KiCad.

Tasks:

- [ ] Define Pydantic/dataclass scene schema matching
      [`ARCHITECTURE.md`](ARCHITECTURE.md): project/file/version/hash,
      extent, title block, layers with group/technicalName/name/color/order,
      appearance defaults, netclasses, variants, primitives, items, netGraph,
      nets/routing stats.
- [ ] Normalizer:
  - preserve item UUIDs or deterministic IDs;
  - compute bounding boxes and reference/label anchors;
  - extract symbol pins and transforms; embed needed `lib_symbols` geometry;
  - extract PCB primitives with net IDs, zone fills, board outline polygons
    with holes, footprint refs/values/pads;
  - compute PCB per-net routing stats (track length, layers used, vias).
- [ ] Link map: `refs` (schematic symbol instances ↔ PCB footprints) and
      `nets` (schematic net ↔ PCB net by canonical name), unmatched lists,
      schematic/PCB revision mismatch state.
- [ ] Scene cache keyed by content hash (sha256) with mtime/size fast check;
      bounded memory + disk cache; parse jobs on a worker pool.
- [ ] FastAPI endpoints (see [`API.md`](API.md)):
  - `GET /api/health`, `/api/projects`, `/api/projects/{id}`,
    `/api/projects/{id}/files`;
  - `GET /api/projects/{id}/scenes/{file}?rev=`;
  - `GET /api/projects/{id}/link-map?rev=`;
  - `GET /api/projects/{id}/nets`, basic `/bom`.
- [ ] Safe project IDs/paths; proper 400/403/404/422 errors; ETag and
      cache headers.
- [ ] TestClient contract tests for happy paths, path traversal, cache hit,
      invalid file and parse failure.

Exit criteria: `curl` returns pilot project detail and valid scene/link-map
JSON; cache hit second request is fast.

---

## Step 4 — Frontend shell, theme system and viewport engine

**Goal:** an app that feels right before loading real geometry.

Tasks:

- [ ] Implement design tokens in CSS (`--canvas`, `--substrate`,
      `--canvas-fg`, grid, accent, selection, severity, highlight colors).
- [ ] Theme bootstrap before first paint: resolution order URL `?theme=` →
      saved preference → `prefers-color-scheme` → dark; theme picker in UI.
- [ ] UI shell (Svelte 5):
  - top bar: project, revision, file/sheet selector, update status;
  - left sidebar: sheet tree / PCB layer panel;
  - canvas center (split-layout capable later);
  - right sidebar: selection inspector, search/nets;
  - bottom status bar: cursor coords, net, units, grid, selection info.
- [ ] Panel collapse/resize; keyboard shortcuts registry (`?` opens list);
      command palette stub (`Ctrl/⌘+K`).
- [ ] Renderer-agnostic `Camera` module:
  - `screen_to_world`, `world_to_screen`, pan, zoom-at-cursor, fit-bounds;
  - DPI/pixel ratio and viewport resize handling;
  - unit tests: zoom keeps the world point under the cursor fixed.
- [ ] Viewport controller over PixiJS 8 + overlay Canvas2D:
  - pan (drag/Space/middle button), wheel zoom at cursor, pinch/touch;
  - requestAnimationFrame render scheduling;
  - pointer hit-testing hook with screen-space tolerance;
  - selection/highlight overlay helpers and ~120 ms fade honoring
    `prefers-reduced-motion`.
- [ ] Remember camera/theme/panel state per project in localStorage;
      URL overrides for shared links.

Exit criteria: cursor-centered zoom unit tests and Playwright test pass on a
synthetic scene; light/dark switch changes chrome and canvas immediately.

---

## Step 5 — Schematic renderer MVP

**Goal:** browse pilot schematic and click a net to highlight it.

Tasks:

- [ ] Render sheet background/paper, optional grid (2.54 mm), title block.
- [ ] Render symbols from embedded `lib_symbols`: transforms, rotation,
      mirror, body graphics, pins, fields; filter hidden text/fields.
- [ ] Render wires/buses with widths/styles, junctions, labels with rounded
      backgrounds, global/hierarchical labels, sheet pins, power symbols,
      no-connect flags, notes/polylines.
- [ ] Compute and draw KiCad 10 hop-over arcs for non-connected crossings.
- [ ] Apply netclass styles in priority order; preserve item-level
      color/width/line-style overrides.
- [ ] Sheet navigation: hierarchy tree, breadcrumbs, repeated instances,
      `[`/`]`, parent sheet, filter sheet list.
- [ ] Hit testing: wire segments, labels, pins, sheet pins, symbols; hover
      halo; click selects nearest item.
- [ ] Net highlight:
  - map clicked item to net ID via scene `netGraph`;
  - highlight all items of the net on the current sheet (wires, labels,
    pins, power, sheet pins) with net color/halo;
  - dim non-highlighted items (focus fade); sheet tree dots for sheets
    containing net;
  - Shift-click multi-net set; Highlighted bar with fit/clear; `Esc`;
  - highlight persists across zoom and sheet switches.
- [ ] Selection inspector showing fields/net/pin info.
- [ ] DNP ghosting and schematic visibility filters (symbols, wires, labels,
      power, sheets, texts).
- [ ] Playwright smoke: open pilot root sheet, click wire/label, assert net
      highlight visible and other items dimmed; zoom at cursor screenshot.

Exit criteria: pilot schematic renders faithfully; clicking any label/wire
highlights complete local net, and global label connects to dots on other
sheets.

---

## Step 6 — PCB renderer and appearance panel

**Goal:** legible PCB view with modern layer controls and net highlight.

Tasks:

- [ ] Render board outline/body from `Edge.Cuts` with holes/cutouts.
- [ ] Render footprints/pads (including rotated pads, mask/paste margins),
      silkscreen/fab/courtyard/documentation, tracks/arcs, vias, zones
      (filled/outline), drill marks, ratsnest.
- [ ] Layer compositing:
  - order layers and active side (top/bottom flip, back mirrored);
  - per-layer color + opacity; multiply with object opacity
    tracks/vias/pads/zones; zones translucent default;
  - active-side high contrast dims unrelated layers.
- [ ] Appearance panel:
  - collapsible layer groups with eye toggles and group toggles;
  - plain + technical names;
  - color picker and opacity slider per layer;
  - object opacity sliders and visibility filters (references/values/
    footprint text/hidden text/pad numbers/net names);
  - built-in presets (Top, Bottom, All copper, Outer copper, Inner copper,
    Drawings, Front assembly, Usual, Show all, Hide all);
  - solo layer by double-click, bring active layer to front;
  - save/apply/delete user presets (localStorage), JSON import/export.
- [ ] Hit testing and highlight:
  - tracks/arcs/vias/pads/zones → net ID;
  - footprint body click selects reference (cross-probe later);
  - net highlight colors all copper of net, focus fade dims rest;
  - isolate net (`I`) and "net layers only" action;
  - shift-click multi-net, Highlighted bar, `Esc`.
- [ ] Nets panel grouped by net class: search, pin count, routed length,
      layers used, track/via count, "no copper" warning, click highlight/fit.
- [ ] Units mm/mil, cursor coords, grid/ratsnest toggles, board facts.
- [ ] Theme palettes/canvas backgrounds applied to PCB renderer.
- [ ] Performance check on pilot board; add synthetic 100k-segment fixture
      benchmark script.

Exit criteria: toggling preset/opacity does not refetch scene and changes
render in same frame; clicking track/via/pad highlights full net; net panel
lists all board nets including KiCad 10 name-only nets.

---

## Step 7 — Synchronized schematic + PCB split view

**Goal:** one workbench showing both panes in sync.

Tasks:

- [ ] Add split container with vertical/horizontal split, draggable divider,
      single-pane toggle and per-pane camera memory.
- [ ] Shared `WorkbenchState`: selected net name, selected ref, highlighted
      net set, active pane, link/reveal toggles, revision.
- [ ] Fetch link-map; map schematic net ↔ PCB net, symbol ↔ footprint.
- [ ] Clicking net in either pane highlights both; clicking symbol/footprint
      selects both refs; handle missing/unmatched targets with toast.
- [ ] Reveal-in-other-pane (fit bbox only if out of view/target sheet);
      toggle off to keep manual navigation.
- [ ] Mismatch/warning banner when schematic and PCB hashes/revisions differ
      or link map is partial.
- [ ] Deep link serializes split orientation/divider, pane cameras, selection,
      highlighted nets, sheet, layers/preset, side/mirror, theme.
- [ ] Playwright test: open split, click net in schematic, assert highlight
      in PCB, click footprint in PCB, assert schematic selection; mismatch
      fixture warning.

Exit criteria: both panes navigate independently with cursor zoom but share
semantic selection/highlight.

---

## Step 8 — Realtime updates

**Goal:** edits on disk appear in both panes without losing view state.

Tasks:

- [ ] Server watcher (`watchfiles`) over configured roots with ignore rules,
      per-project debounce (150–300 ms), atomic-save/rename coalescing,
      hash deduplication.
- [ ] Revision model: monotonic project revision + file hashes; parse queue
      prioritizes actively viewed scenes; keep last good scene on failure.
- [ ] SSE endpoint `/api/events?projects=…` with `hello`,
      `project.changed`, `scene.ready`, `parse.error`, heartbeat, `retry:`
      hint.
- [ ] Client SSE manager: auto-reconnect, Last-Event-ID/revision compare,
      polling fallback when disconnected.
- [ ] Scene swap pipeline:
  - fetch new scene(s) + link-map for same revision while old canvas stays;
  - build buffers off-screen; swap atomically;
  - preserve per-pane camera, layers, side, selection, highlighted nets;
  - clear/notify only targets that disappeared;
  - show updating/stale status and last-good scene on parse error.
- [ ] Tests: modify temp project file → event + revision bump; malformed file
      keeps last good scene + error banner; git checkout batch coalesces;
      two browser tabs update; only affected project updates.

Exit criteria: KiCad save on pilot updates browser in < 2 s with no reload and
unchanged camera/net highlight.

---

## Step 9 — P1 server browser and data views

**Goal:** usable shared server browser beyond one project.

Tasks:

- [ ] Project browser: scan multiple `VIEWER_ROOTS`; project cards with
      thumbnail, counts, git branch/commit/dirty, DRC badge; live discovery.
- [ ] Project thumbnail snapshots cached by revision (render in headless
      browser or client capture upload if allowed; read-only default).
- [ ] Advanced search: `/` / `Ctrl+F` grouped results across projects,
      components, nets, values, footprints, sheets; query tokens
      (`net:`, `ref:`, `value:`, `layer:`, `is:dnp`) and multi-line AND
      filters; `Ctrl+K` command palette actions.
- [ ] Deep links + saved views/bookmarks.
- [ ] Variants: parse KiCad 10 variants; selector in top bar; effective DNP
      visibility/ghosting in schematic/PCB; BOM view with CSV export; DNP
      badge.
- [ ] Stackup tab: cross-section, thickness, copper layers, dielectric,
      finish, via counts, design rules.
- [ ] ERC/DRC checks: run `kicad-cli` on demand/cached per revision, normalize
      findings, markers + list, focus/zoom on click, severity shapes, filters.
- [ ] Measurement tool with snap order (pad/via center, nearby target, nearest
      track/edge point; Shift free point), ΔX/ΔY/angle, mm/mil, Esc behavior.
- [ ] Schematic world view trace-net across sheets; live pin/pad insets
      (open, pin, resize, chain, cap LRU).
- [ ] Export visible view as SVG/PNG; copy view link.
- [ ] Deployment docs: Dockerfile/compose, systemd, Caddy/Nginx config
      (SSE buffering off), Tailscale/VPN-only access, security checklist,
      read-only root mounts.
- [ ] Performance: progressively stream large board scenes if needed; add
      memory/GC checks for pane switching.

Exit criteria: pilot + minimal project browsable from one server instance
over Tailscale; BOM/variants/stackup/checks/measure work on pilot.

---

## Step 10 — P2 review, comparison, 3D and embed

**Goal:** design-review and extended visualization features.

Tasks:

- [ ] Git revision cache/worktree snapshots; `/revisions` endpoint; open any
      commit/tag from browser.
- [ ] Semantic diff for schematic/PCB/BOM/stackup/fab; ignore noise (zone
      refill, page renumbering, regenerated UUIDs/net autonames); review queue
      grouped Components/Nets/Rules/Layout; composite/side-by-side/old-new
      views; per-change layer focus; CSV export.
- [ ] Comments/threads: storage and auth, anchors to ref/net/point/area,
      revision awareness/reattach, rich text + image attachments, replies,
      reactions, resolve, live updates via SSE; optional GitHub/GitLab issue
      sync.
- [ ] Presence/cursors over WebSocket `/ws/presence` (ephemeral).
- [ ] 3D pipeline: build meshes/assets from board + STEP/GLB models, cache by
      revision; viewer with orbit, top/bottom flip, stackup separation,
      realistic/simple colors, DNP/variant, part hide/show, net X-ray/isolate,
      3D measure; fallbacks for missing models.
- [ ] Embed/iframe mode `?embed=1` with postMessage view/theme/hover/select
      API and `data-ready` signal.
- [ ] Interactive assembly BOM / bench notes/test-point markers stored in
      viewer metadata.
- [ ] Optional offline client cache or standalone lite build (only if bench
      use requires it).

Exit criteria: compare two pilot commits with review queue and highlights;
comments follow objects across revisions; 3D shows pilot board with net
isolation and DNP visibility.

---

## Cross-cutting checks for every milestone

- **Tests:** new parser behavior gets fixture tests; camera/hit-test math has
  unit tests; UI flows get Playwright coverage.
- **Performance budget:** measure scene parse time, initial interactive time,
  wheel-zoom frame time and highlight redraw; regressions block merge.
- **Security:** all paths resolved through configured roots; no user-controlled
  shell arguments; read-only API; no secrets in fixtures/logs.
- **Accessibility:** keyboard-only path for main flows, focus rings, reduced
  motion, no color-only encoding.
- **Docs:** update `PLAN.md` status, `API.md` for new fields/endpoints and
  README run instructions when behavior changes.

## First day checklist

1. Create `backend/` and `frontend/` scaffolds and Makefile targets.
2. Add `fixtures/minimal/` with one tiny schematic + board.
3. Commit parser tokenizer with tests and parse the minimal fixture.
4. Implement camera zoom-at-cursor module with unit tests.
5. Open the first PR: "Scaffold + minimal KiCad 10 parse + viewport shell".
