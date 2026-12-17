# KiCad Viewer

Modern, fast, read-only browser viewer for KiCad 10 projects. Built to run as
a self-hosted schematic/PCB browser on the UAVLAS server with click-to-
highlight nets, cursor-centred zoom, synchronized schematic + PCB split view,
modern layer controls and live updates when files change on disk.

Status: **working MVP** — backend parser/API, schematic and PCB renderers,
synchronized split view, theming, layer transparency/presets, BOM/stackup views
and live SSE updates are implemented.

## Run

```bash
# One-time setup
make bootstrap

# Build frontend and serve on port 8091 with projects from the workspace
make serve VIEWER_ROOTS=/home/coder/workspace_dev PORT=8091
```

Or manually:

```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
cd frontend && npm install && npm run build && cd ..
VIEWER_ROOTS=/home/coder/workspace_dev \
  .venv/bin/uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8091
```

Open <http://127.0.0.1:8091/> (or the machine's Tailscale address on the same
port). `VIEWER_ROOTS` accepts one or more colon-separated directories; the
server scans up to 4 levels deep for directories containing `.kicad_pro` or
`.kicad_sch`.

### Development

```bash
# Terminal 1 — FastAPI with reload
make dev-backend VIEWER_ROOTS=/home/coder/workspace_dev

# Terminal 2 — Vite dev server with /api proxy
make dev-frontend
# open http://127.0.0.1:5173/
```

### Tests

```bash
make test             # backend pytest + frontend vitest
make check            # svelte-check + Python compile check
```

Backend tests include a pilot connectivity check against `kicad-cli` netlist
export; it runs automatically when
`/home/coder/workspace_dev/uls-aihw/ulspcba-pc-g3-rx` and `kicad-cli` are
available, and is skipped otherwise. The viewer runtime itself does not need
`kicad-cli`.

## Implemented features

**Projects and backend**

- Standalone Python S-expression parser for KiCad 10 schematics and boards.
- Multi-sheet hierarchy including repeated sheet instances, per-instance
  references, local/global/hierarchical labels, power symbols, junctions,
  no-connects, sheet pins, buses and title blocks.
- Schematic connectivity (union-find) validated against KiCad's netlist export:
  all pilot nets and pins match KiCad's grouping exactly.
- KiCad 10 name-only board nets, footprints, pads (SMD/thru-hole, wildcard
  layers), tracks, vias, filled zones, board outline extraction, stackup,
  silkscreen/fab/courtyard graphics and texts.
- Normalized scene JSON with netclass patterns/colors from `.kicad_pro`,
  per-net routing stats (length, layers, track/via counts), symbol/pin geometry
  and bounding boxes.
- Schematic ↔ PCB link map by reference and net name/normalized name/shared
  pins, with unmatched items and mismatch reporting.
- Read-only API: projects, detail, files, schematic/PCB scenes, link map, BOM,
  stackup, nets, SSE event stream; in-memory scene cache keyed by file content
  hashes/signatures.
- Filesystem watcher (`watchfiles`) with debounce/filtering and SSE
  `project.changed` / `parse.error` events; state/signature invalidation.

**Frontend**

- Svelte 5 + TypeScript + PixiJS 8 (WebGL2) renderer with on-demand rendering,
  high-DPI support and typed interaction code.
- Modern dark/light/system theming applied before first paint; canvas palette
  shared by schematic and PCB views.
- **Schematic:** faithful symbols/pins/fields, wires/buses, labels, power
  symbols, junctions, no-connects, sheet blocks/pins, title block and notes;
  netclass styling; multi-sheet tree with highlighted-net indicator dots;
  breadcrumbs; previous/next sheet; click any wire/label/pin/net to highlight
  the entire net on every sheet it reaches; Shift-click multi-net highlight;
  focus fade; selection inspector; symbol selection cross-probed to PCB.
- **PCB:** layer groups, visibility, per-layer color and opacity, object
  opacity sliders (tracks/vias/pads/zones), zone display modes
  (filled/outline/hidden), visibility filters (references/values/footprint
  text/hidden text), built-in layer presets (Usual/Top/Bottom/All copper/Outer/
  Inner/Front assembly/Drawings/Show all/Hide all), user presets with
  localStorage persistence + JSON import/export, top/bottom flip with mirror,
  high-contrast dimming, board substrate/outline, pads, tracks, vias, zones,
  graphics and texts.
- **Net highlighting:** clicking a wire/label/pin/track/via/pad/net highlights
  its full net across schematic and PCB; highlighted net chips with Fit/Clear;
  per-net color; hover readout with coordinates and net name. Highlighted
  copper uses thin bright outlines with a clean screen-space focus veil (no
  alpha-overlap dark spots at wire bends or junctions; veil strength is
  adjustable with the **Dim** slider in the toolbar); net names appear as small
  text sized to 70% of track width along highlighted tracks (only on segments
  long enough to fit the text); pad net names are drawn inside pads whenever
  the pad has enough space. Track and pad net names can also be shown on the
  active copper layer across the board once zoomed in enough (toggle in
  Visibility filters → Track & pad net names). Highlighted schematic labels
  use high-contrast pills.
- **Synchronized split view:** side-by-side or stacked draggable divider,
  independent pane cameras with cursor-centred wheel zoom, pinch/drag pan on
  touch, shared selection/highlight via link map, optional “Reveal other pane”,
  single-pane modes, mismatch banner and status bar.
- **Navigation & productivity:** resizable left/right sidebars (drag edges,
  double-click to reset, widths persisted); right sidebar split vertically
  with Nets/BOM/Stackup on top and a collapsible, resizable bottom Inspector so
  selection details show without hiding nets/BOM/stackup; clicking a net keeps
  the active top tab open; command palette
  (`Ctrl/⌘+K`, `/`) with net, component, sheet and command search; filterable
  nets panel with routing stats/class filters; inspector with
  properties/connectivity/routing; BOM view
  with filter, DNP filter, CSV export and cross-probe selection; stackup
  cross-section; copy-view-link deep links; keyboard shortcuts map.
- **Realtime:** SSE updates replace scenes without page reload, preserve camera,
  selection and highlighted nets; toast/update status; reconnect indicator.

## Known limitations / next steps

- The pilot board file is an older revision than the schematic: the link map
  reports a real mismatch (matched nets still highlight in both panes; unmatched
  nets highlight in the pane that has them).
- KiCad 10 hop-over arcs, custom theme editor, per-net color pattern rules,
  ERC/DRC markers, measurement tool, live sheet insets, design variants and
  interactive assembly BOM remain planned P1 items.
- Revision comparison, comments/threads, presence, 3D board view and embed mode
  remain planned P2 items.
- 3D models, Gerber/fab comparison and offline standalone build are not started.
- Schematic connectivity handles the pilot and fixture rules above; exotic
  KiCad constructs (complex bus unfolding, alternate DeMorgan/multi-unit edge
  cases, hidden power-pin inheritance) should gain fixture coverage as they are
  encountered.

## Documents

- [`docs/PLAN.md`](docs/PLAN.md) — product requirements, features and phased roadmap
- [`docs/IMPLEMENTATION.md`](docs/IMPLEMENTATION.md) — step-by-step build order with tasks, files and exit criteria
- [`docs/MODERN-FEATURES.md`](docs/MODERN-FEATURES.md) — researched feature catalog: themes, layer transparency/presets, focus fade, search, 3D, review tools and sources
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — components, data model and rendering design
- [`docs/REALTIME.md`](docs/REALTIME.md) — file watching, cache invalidation and live update protocol
- [`docs/API.md`](docs/API.md) — draft HTTP, scene and event API

## Repository layout

```text
backend/
  app/          FastAPI app, config, project cache, watcher/SSE
  kicad/        S-expression reader, schematic/PCB parsing, connectivity,
                link map, scene builders
  tests/        pytest suite (parser, connectivity, API, watcher, pilot)
fixtures/
  minimal/      small KiCad 10 schematic + PCB fixture
frontend/
  src/          Svelte 5 UI, state, theme, camera, PixiJS scene renderer
  tests/        vitest camera/preset tests
docs/           plan, architecture, modern features, implementation, API, realtime
deploy/         Dockerfile and compose file for read-only server deployment
```

### Docker

```bash
VIEWER_PROJECTS_DIR=/home/coder/workspace_dev \
  docker compose -f deploy/docker-compose.yml up --build -d
```

The project directory is mounted read-only at `/projects`; open port `8091`
(or put a reverse proxy in front with SSE response buffering disabled and bind
only to Tailscale/VPN).
