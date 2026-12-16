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
  "variants": [
    {"id": "default", "name": "Default", "dnp": []}
  ],
  "netClasses": [
    {"name": "Default", "color": "#4aa3ff", "lineWidth": 0, "priority": 0}
  ],
  "layers": [
    {"id": "F.Cu", "name": "Top", "technicalName": "F.Cu",
     "group": "copper", "color": "#c83434", "opacity": 1.0,
     "visible": true, "order": 10}
  ],
  "appearance": {
    "objectOpacity": {"tracks": 1.0, "vias": 1.0, "pads": 1.0, "zones": 0.6},
    "filters": {"references": true, "values": true, "footprintText": true,
                "hiddenText": false, "padNumbers": true, "padNetNames": false,
                "trackNetNames": false},
    "zoneMode": "filled",
    "showRatsnest": true
  },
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
- Progressive scene loading for large boards (stream body/outline first, then
  rest of primitives; show compact stage progress) — P1.

### Theming and appearance model

Themes are **client-owned tokens**, not baked into scene geometry. The server
supplies default layer colors, names, groups, netclass styles and object
types; the browser applies the active theme, user overrides, layer visibility,
opacity, filters and presets on top.

- **Token sets:** CSS variables for chrome and canvas tokens (`--canvas`,
  `--substrate`, `--canvas-fg`, `--grid-minor`, `--grid-major`, `--accent`,
  `--selection`, `--finding-error/warning/info`, `--highlight-*`). Schematic,
  PCB and 3D renderers read the same palette so a theme switch updates every
  view at once.
- **Theme resolution order:** URL `?theme=` override → user selected theme →
  system `prefers-color-scheme` → dark default. Theme is stored before first
  paint (inline bootstrap script or SSR attribute) to avoid a flash.
- **Themes:** built-in light/dark/KiCad-like/high-contrast/colorblind-safe
  sets, later custom JSON themes with import/export and live preview.
- **PCB layer model:** layers carry `id`, `technicalName`, `name` (custom KiCad
  layer name when present), `group`, default `color`, `order` and `type`.
  The appearance panel edits a per-board **layer state**:
  `{visible, color, opacity, active}` per layer, object opacity for
  tracks/vias/pads/zones, and text/net-name visibility filters. Effective
  opacity is `layer.opacity × objectOpacity[type]` (matching KiCad's
  multiplied opacity). Layer order/render order and active side are computed
  client-side; `renderState` changes never trigger a server parse.
- **Presets:** built-in presets are code-defined layer/filter/opacity states
  (Top, Bottom, All copper, Outer copper, Inner copper, Drawings, Front
  assembly, Usual, Show all, Hide all). User presets serialize the full
  appearance state (visibility, colors, opacity, filters, order) to JSON,
  stored in browser storage, optionally synced per user/project later.
- **Schematic styling:** items carry explicit color/width/line-style overrides
  from the file; otherwise the renderer resolves the project netclass by
  priority (netclass flags, explicit assignment, patterns, default). KiCad 10
  hop-over crossings are geometry computed from junction connectivity and
  drawn as arcs, not as separate authored primitives.
- **Motion and accessibility:** selection/highlight transitions use ~120 ms
  fades; `prefers-reduced-motion` renders immediately. Palettes never rely on
  color alone; high-contrast outline modes and optional focus fade intensity
  are user settings.
- **Per-project/board memory:** camera, split divider, active pane, layer
  state, side/mirror, selected refs/nets, highlighted net set, grid/ratsnest
  and variant persist in browser storage keyed by project/board, with URL
  state taking precedence for shared links.

### Net interaction

- Click event → world point via `camera.screen_to_world`.
- Hover queries the spatial index within a screen-space tolerance (8–12 px)
  and previews the target with a soft halo; clicking selects it.
- Query spatial index for nearest wire segment/label/pin within a screen-
  space tolerance (e.g. 8–12 px), independent of zoom.
- Server-scene `netGraph` returns a net ID; client asks/paints all items with
  that net ID on the overlay:
  - wires/polylines: bright outline/glow in the net color;
  - labels: rounded highlight behind the text;
  - pins/pads/vias: ring marker and optional tooltip `REF.pin (net)`;
  - non-selected objects fade (default ~35–45% opacity, desaturated option)
    instead of disappearing; hover never causes focus fade.
- **Highlighted set:** maintain a set of net IDs/names (shift-click adds or
  removes; panel/list multi-select). A Highlighted bar lists chips with fit
  and clear; `Esc` clears in stages (selection, highlight, mode). Highlight
  geometry is computed once per net and reused across split panes.
- Schematic highlights propagate across all sheets carrying the net; sheet
  tree rows receive an indicator dot. PCB highlight can optionally isolate
  the net or show only layers the net uses.
- Selection and highlight are semantic state (net name, ref, item UUIDs), not
  screen coordinates, so they survive zoom, pane changes, live scene refresh
  and (when mapped) schematic ↔ PCB ↔ BOM switches. Deep links serialize the
  active tab/sheet/refs/nets/region/side/mirror/layer/preset/theme/variant.
- `Esc` clears; missing targets after an update clear gracefully with a
  non-blocking toast.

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

## Modern data views

These share the scene/net/link-map data and the selection store rather than
re-parsing files in the browser:

- **Inspector:** client-side view of scene item metadata plus link-map data;
  no extra parse for basic properties.
- **Nets panel:** derived from scene `nets` + routing stats (track length per
  net, layers used, via count) computed during PCB parsing and cached with the
  scene.
- **Variants and BOM:** server resolves KiCad 10 design variants, DNP/BOM
  flags and component fields into a compact variant/BOM payload. Variant
  choice is client state; effective visibility updates without reparsing.
- **Stackup:** parsed board setup/stackup metadata exposed as a dedicated
  scene section, rendered as a cross-section in the UI.
- **ERC/DRC findings:** cached `kicad-cli` JSON reports normalized to
  findings `{id, severity, rule, message, file, sheet/position, itemRefs,
  fingerprint}`. Markers rendered on the overlay; clicking focuses/zooms;
  findings survive scene updates by fingerprint.
- **Measurement and insets:** pure client-side tools over the scene geometry
  and spatial index. Snapping prefers pad/via center, then nearby pad/via/
  track end/edge corner, then nearest point on track/edge. Insets open a
  second lightweight viewport controller sharing the same scene buffers and
  selection store (capped, LRU-closed, with source pin/pad connector lines).
- **3D (P2):** server or client converts board + STEP/GLB models into a mesh
  descriptor/artifact; 3D pane reads the same theme, variant, net highlight
  and layer visibility, supports stackup separation and net X-ray/isolate.
- **Revision comparison (P2):** server composes semantic diffs per revision
  pair (components, nets, rules, layout/docs, BOM, stackup, fab) so the client
  can render a review queue and composite/side-by-side/old-new views without
  recomputing connectivity.

## Performance and progressive loading

- Scene geometry is stored in typed arrays; GPU buffers are built once per
  scene and kept across pan/zoom/layer changes.
- Layer visibility, color, opacity, filters and presets are uniform/attribute
  updates in the renderer, not buffer rebuilds.
- Text uses a cached glyph atlas bucketed by font size; schematic text is not
  DOM nodes.
- For very large boards (P1), scenes can stream in stages/facets: outline and
  body first, then primitives/footprints/findings; the client shows stage
  progress and keeps the last complete revision interactive.
- Target 60 fps on typical laptops for 100k+ primitives, 120 fps on capable
  GPUs for dense multi-layer boards; highlight updates < 100 ms.
- Static assets long-cached with hashed names; scenes versioned by hash with
  ETag; live scenes `no-store` while SSE is active.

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
