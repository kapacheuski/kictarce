# Architecture

## High-level shape

```text
KiCad files on disk (per project directory)
        │
        │  watchfiles / inotify  (debounced)
        ▼
Python parsing workers
  · KiCad 10 s-expression parser
  · schematic connectivity / netlist
  · PCB primitives + pads/vias/zones/nets
  · cached normalized Scene + NetMap
        │
        ▼
FastAPI server (read-only)
  GET /api/projects, /api/projects/{id}, /api/scenes/{id}/{file}
  GET /api/events (SSE)   [optional WebSocket later]
  static Svelte app
        │
        ▼
Browser (TypeScript)
  · WebGL2 renderer for primitives/text/graphics
  · overlay canvas: highlight, selection, measurement, nets
  · spatial index for hit testing
  · SSE client: version check + in-place scene update
        │
        ▼
KiCad-style view: pan/zoom at cursor, net highlight, search, layers
```

## Server

### Runtime

- **Python 3.13**, **FastAPI**, **Uvicorn**.
- `watchfiles` for inotify-based file events (it is Rust-backed and already
  avoids polling; add polling fallback for network mounts).
- Parsing runs in a worker process/thread pool so a large board does not
  block the event loop. Each scene parse result is content-addressed and
  cached by `(relative_path, sha256)` and by file mtime/size.
- On startup, scan configured project roots (e.g. `uls-aihw`, future
  hardware repositories) and build an index. New projects appear live.

### Parser layers

1. **S-expression reader** with source positions, tolerant of KiCad 10
   additions. Keep the raw tree for debugging/tests.
2. **Project model:** resolve `.kicad_pro`, root `.kicad_sch`, child sheets,
   repeated sheet instances, symbols and hierarchy.
3. **Connectivity builder (schematic):** union-find over wire points, wire
   intersections, junctions, labels, power symbols, pins and sheet pins.
   Test each net against `kicad-cli sch export netlist`.
4. **PCB model:** footprints, pads, tracks, arcs, vias, zones, layers, nets,
   DRC/board properties. Handle KiCad 10 name-only net references natively
   rather than translating to an old KiCad format.
5. **Normalizer:** produce a compact scene for the browser with stable IDs
   (UUIDs first), layer indices, bounding boxes, net IDs and a lookup table
   from item ID → net ID.

### Scene format (draft)

Separate metadata from hot arrays:

```json
{
  "project": "uls-aihw/ulspcba-pc-g3-rx",
  "file": "ulspcba-pc-g3-rx.kicad_sch",
  "version": 12,
  "revision": "sha256:…",
  "extent": {"x": 0, "y": 0, "w": 420, "h": 297},
  "titleBlock": {"title": "…", "rev": "B-DRAFT"},
  "nets": [
    {"id": 1, "name": "GND", "kind": "power", "netlistName": "GND"}
  ],
  "layers": [
    {"id": "F.Cu", "name": "F.Cu", "color": "#c83434", "type": "copper"}
  ],
  "primitives": {
    "wires": [[x,y,x,y,…]],
    "polylines": [[x,y,…]],
    "rects": [[x,y,w,h,…]],
    "texts": [{"text":"…", "x":0, "y":0, "size":1.27}]
  },
  "items": [
    {"id":"uuid", "kind":"wire", "net":1, "bbox":[…], "primitive": […]},
    {"id":"uuid", "kind":"symbol", "ref":"U5", "value":"STM32H7R7A8I6", "pins":[…]}
  ],
  "netGraph": {
    "byItem": {"wire-uuid": 1, "label-uuid": 1},
    "byPoint": [[x,y,netId]],
    "segments": [[x1,y1,x2,y2,netId]]
  }
}
```

For large boards, hot arrays move to binary `Float32Array`/`Int32Array`
payloads (possibly FlatBuffers/Arrow IPC) later; keep the JSON shape for MVP
and tests. The client must not re-parse KiCad.

### Read-only API

See `docs/API.md`. No endpoints write project files. Content is loaded from
configured roots only; path traversal and symlink escapes are rejected.
Optional flags allow hiding DNP/unconnected items or filtering by layer/net.

## Browser

### Rendering

- **TypeScript + Svelte 5** UI shell: project picker, sheet tree, search/net
  panels, layer controls, status bar, toasts.
- **PixiJS 8 or thin custom WebGL2** renderer:
  - build GPU buffers once per scene; static geometry stays in VBOs;
  - camera transform is a 2D matrix; zoom-to-cursor updates camera anchor;
  - text: cached glyph atlas/buckets by font size; schematic text is not
    thousands of DOM nodes;
  - overlay layer (`Canvas2D`) for selection, net highlight, measurements.
- A spatial grid or R-tree maps screen coordinates to item candidates in
  O(log n) instead of scanning every item.
- Render quality: antialiased lines, optional grid/subpixel tuning, map
  clamps, high-DPI support.

### Net interaction

- Click event → world point via `camera.screen_to_world`.
- Query spatial index for nearest wire segment/label/pin within a screen-
  space tolerance (e.g. 8–12 px), independent of zoom.
- Server-scene `netGraph` returns a net ID; client asks/paints all items with
  that net ID on the overlay:
  - wires/polylines: bright outline/glow;
  - labels: rounded highlight behind the text;
  - pins/pads/vias: ring marker and optional tooltip `REF.pin (net)`.
- Keep highlight state in URL and store; survives live scene refresh if net
  still exists. `Esc` clears.

### Schematic vs PCB modes

The same shell hosts two renderers:

- **Schematic:** sheets/pages, hierarchy, symbol bodies/pins, labels, wires,
  junctions, notes, title block.
- **PCB:** layer stack (copper, mask, silk, fab, edge cuts), pads, tracks,
  vias, zones, footprints, courtyard/fab/drawing layers.

Shared components: camera/pan/zoom, hit testing, highlight overlay, search,
toolbar, status bar, live-update client.

### Synchronized schematic + PCB split view

The split view is two independent renderer instances in one workbench, joined
by a shared selection store and a link map from the server. Schematic
coordinates (sheet mm) and PCB coordinates (board mm) are different spaces,
so they do **not** share a geometric camera; they share **semantic state**:

```text
                 shared WorkbenchState
  activePane · selectedNetId/name · selectedRef/UUID
  linkSelection=on · revealOtherPane=on · revision
                 │                       │
       ┌─────────┴─────────┐   ┌─────────┴─────────┐
       ▼                   ▼   ▼                   ▼
  SchematicPaneViewer             PCBPaneViewer
  · own camera/zoom at cursor     · own camera/zoom at cursor
  · own WebGL scene + overlay     · own WebGL scene + overlay
  · highlight by schematic net    · highlight by PCB net
       └──────────────┬────────────────────┘
                      ▼
             Server link-map
  ref/UUID ↔ footprint/reference, schematicNet ↔ PCB net
  (reported at the same project revision)
```

#### Link-map construction

- Each project revision produces a **link map** for schematic + PCB:
  `refs: reference → {symbolUuid, sheetPath, footprintUuid, footprintRef}` and
  `nets: canonicalName → {schematicNetId, pcbNetId, aliases}`.
- Schematic symbol tuples (repeated sheet instances) resolve through the
  hierarchy to per-instance references; footprints resolve by reference and
  UUID. Orphan/unreferenced items are collected in `unmatched`.
- PCB net names are used directly from KiCad 10 files (name-only net tokens);
  no legacy net-number conversion is required in the parser.
- If schematic and PCB come from different revisions, still link by name/ref,
  expose a `mismatch` warning and avoid claiming exact connectivity.

#### Interaction rules

1. **Single click** on a net object in either pane sets the shared net and
   highlights it in both panes. Simple click on a symbol/footprint selects
   the reference; a small context action or modifier chooses between
   component selection and “highlight connected nets”.
2. **Hover** optionally previews the net/component in the other pane (can be
   disabled for performance).
3. **Reveal** on selection: if enabled, the other pane pans to the target
   bbox and zooms to fit only when the target is outside its current viewport.
   The user's own pane never auto-moves.
4. **Independent navigation:** wheel zoom is always cursor-centred in the
   pane under the cursor; dragging pans only that pane. Pan/zoom are never
   naively mirrored between schematic and PCB coordinates.
5. **Mismatch state:** if a net exists in one pane only, keep the selection
   in the source pane and show “not found in PCB/schematic”.
6. **Pane memory:** switching between single/split retains per-pane camera and
   layer state; resizing the divider preserves both cameras' center/zoom.

#### Rendering and memory

- Both scenes use the same typed-array scene schema and spatial index
  implementation; a thin `ViewportController` wraps camera, renderer and
  overlay for each pane.
- Highlight is computed once per net ID and shared as geometry refs; each
  pane draws its own overlay in its own screen coordinates.
- Only load a schematic sheet page when visible in a pane; cache recently used
  pages. The PCB scene is shared across both panes if two PCB-like views are
  added later, but split view has one schematic pane and one PCB pane.
- GPU buffers for each pane remain bounded; disposing a pane releases its
  scene buffers, not the shared project cache.

## Synchronized split-view tests

- A schematic symbol click and its PCB footprint click select the same ref;
  net click highlights all connected items in both panes.
- A split view opened from a deep link restores the same sheet, PCB camera,
  selected net/ref and divider orientation.
- Schematic/PCB mismatch fixture shows the warning and unmatched list rather
  than silently linking different nets.
- Updating one pane (e.g. `.kicad_sch` save) keeps the other pane usable and
  updates the shared link map before applying highlights.

## Realtime pipeline

1. Watcher receives create/modify/delete/rename events under project roots.
2. Debounce per project (150–300 ms); ignore build/backup/temp files and
   `.git` internals; handle atomic rename/checkout.
3. Compute changed file set; hash; schedule parse jobs with priority to the
   current viewer pages.
4. Publish `project.changed` event with new revision and changed files.
5. Client receives SSE event, fetches changed scene(s), swaps GPU buffers
   after successful parse, and preserves camera/selection/highlight.
6. If parse fails: keep last valid scene and show an error banner with file
   and line if available; publish `parse.error`, do not crash watcher.

Details and event examples: [`REALTIME.md`](REALTIME.md).

## Security and operations

- Read-only viewer; no shell execution from user input; KiCad CLI invoked only
  with fixed allowed arguments and configured paths.
- Bind to internal network/Tailscale; auth middleware or reverse-proxy auth
  before public exposure.
- `Content-Security-Policy` with self-only scripts/styles; serve static assets
  with long cache + hashed names, scenes with `no-store`/ETag.
- Rate-limit expensive parse/ERC endpoints; cap scene size; reject symlinks
  leaving configured roots.
- Structured logs: project, file, parse time, cache hit/miss, watcher event.
- Metrics/health endpoint for server deployment.

## Testing strategy

- **Parser fixtures:** small hand-checked `.kicad_sch` / `.kicad_pcb` files and
  real `uls-aihw` project; compare connectivity against KiCad netlist XML.
- **API contract tests:** scene schema validation, path traversal, cache
  invalidation, concurrent updates.
- **Realtime tests:** modify temporary file; assert SSE event, revision bump,
  old scene replaced, parse-error fallback.
- **Frontend:** unit tests for camera math (zoom-to-cursor), net hit-testing
  with tolerance, scene store; Playwright visual smoke tests against a fixture
  project.
- **Performance:** synthetic 100k-segment board; frame-time and initial load
  benchmarks in CI or local benchmark script.

## Proposed repository layout

```text
backend/
  app/                 FastAPI app, config, routes, watcher, cache, link-map
  kicad/               s-expression reader, schemas, schematic/PCB parsers
  tests/
frontend/
  src/                 Svelte components, stores, canvas/WebGL renderers
  tests/               Vitest / Playwright
fixtures/              small checked-in KiCad fixtures (not production data)
docs/                  plan, architecture, realtime, API
deploy/                Dockerfile, compose, reverse proxy config
```
