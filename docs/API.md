# Draft API

Base URL: `/api`. All endpoints are read-only. Authentication uses the
deployment layer (Tailscale/VPN or reverse-proxy auth) first; add OIDC later
if the viewer is exposed beyond the internal network.

## Projects

| Method | Path | Response |
| --- | --- | --- |
| `GET` | `/api/projects` | Project list with id, title, board file, revision, last updated, git branch/commit, thumbnail URL |
| `GET` | `/api/projects/{id}` | Project detail: sheets, board file, revision, scene hashes, git state, parse errors |
| `GET` | `/api/projects/{id}/files` | Safe list of viewable KiCad files (path, kind, size, mtime, hash) |
| `GET` | `/api/projects/{id}/scenes/{file}` | Normalized scene JSON (or binary scene in later version) |
| `GET` | `/api/projects/{id}/nets` | Optional flat net index for search |
| `GET` | `/api/projects/{id}/link-map` | Synchronized schematic ↔ PCB ref/net map at a revision |
| `GET` | `/api/projects/{id}/variants` | KiCad 10 design variants with DNP/BOM overrides |
| `GET` | `/api/projects/{id}/bom?rev=&variant=` | BOM view derived from schematic/PCB and variant |
| `GET` | `/api/projects/{id}/stackup` | Layer stackup, thickness, materials, finish and rules |
| `GET` | `/api/projects/{id}/checks` | Cached normalized ERC/DRC findings (severity, rule, target, fingerprint) |
| `GET` | `/api/events?projects=…` | SSE stream of updates |

Revision/history and review endpoints are P2 and listed at the bottom.

Theme, layer presets, layer visibility/opacity, filters and view state are
**client-side** appearance state (browser storage; URL overrides for shared
links). They do not require server endpoints for P0/P1. The server supplies
design defaults in the scene (layer groups/names/colors/types, netclass
styles, object filters defaults) so a fresh client renders correctly without
a local preset.

Project `id` is a path-safe identifier such as `hardware/demo-board`
or a configured alias. Server maps it to a directory under allowed roots;
never accepts arbitrary filesystem paths.

### Example project detail

```json
{
  "id": "hardware/demo-board",
  "title": "Demo hardware board — revision B",
  "revision": 42,
  "git": {"branch": "main", "commit": "6bb9a17", "dirty": false},
  "files": [
    {"path": "demo-board.kicad_sch", "kind": "schematic", "hash": "sha256:…", "status": "ready"},
    {"path": "ir_amp.kicad_sch", "kind": "schematic", "hash": "sha256:…", "status": "ready"},
    {"path": "demo-board.kicad_pcb", "kind": "board", "hash": "sha256:…", "status": "ready"}
  ],
  "errors": []
}
```

## Scene

Response headers: `ETag` = scene hash, `Cache-Control: private, no-store`
while live-updating (or `max-age=0, must-revalidate`). Query parameters `?rev=`
pin a revision; `?variant=` selects design variant for DNP/BOM state.

Scene fields as in [`ARCHITECTURE.md`](ARCHITECTURE.md#scene-format-draft).
For schematic sheets, include:

- sheet path/instance info and child sheet links;
- symbol/reference/value/footprint/DNP properties;
- pins with `ref`, number, name, net ID;
- wires/labels/junctions/no-connects with bounding boxes;
- `netGraph.byItem` and `netGraph.byPoint`/`segments` for fast click hit-testing.

For PCB:

- layer table with colors, types, groups, custom names, order and visibility
  defaults; `appearance` block with object opacity and visibility-filter
  defaults; zone display defaults (zones translucent); board body from
  `Edge.Cuts` with cutouts;
- footprints with reference/value/position/rotation/layer and pads;
- tracks/arcs/vias/zones/filled polygons with net IDs, plus per-net routing
  stats (track length, layers used, track/via counts);
- `nets` table indexed by ID with names, net classes and netclass color/width;
- `variants` table and variant/DNP flags on components;
- optional DRC markers from cached `kicad-cli` reports (or separate
  `/checks` endpoint).

## Link map for synchronized split view

`GET /api/projects/{id}/link-map?rev=42` returns the schematic ↔ PCB mapping
at the requested (or current) revision:

```json
{
  "projectId": "hardware/demo-board",
  "revision": 42,
  "status": "matched",
  "mismatch": [],
  "refs": {
    "U5": {"symbols":[{"uuid":"…","sheet":"root"}],"footprints":[{"uuid":"…","ref":"U5","board":"demo-board.kicad_pcb"}]},
    "U7": {"symbols":[{"uuid":"…","sheet":"ir_amp"}],"footprints":[{"uuid":"…","ref":"U7"}]}
  },
  "nets": {
    "GND": {"schematicNetId": 1, "pcbNetId": 1, "aliases": []},
    "SAI_SCK": {"schematicNetId": 2, "pcbNetId": 3, "aliases": []}
  },
  "unmatched": {
    "schematicRefs": [],
    "pcbRefs": [],
    "schematicNets": [],
    "pcbNets": []
  }
}
```

The browser uses this map for clicking/highlighting in either pane. If
`status` is `"mismatch"` or an item is unmatched, show a non-blocking warning
and avoid selecting against a wrong net. When schematic and PCB have different
file revisions, include their hashes (or scene `version`s) in the response.

## Modern data views

`GET /api/projects/{id}/bom?rev=&variant=` returns rows with reference,
value, footprint, quantity, DNP/BOM flags, custom fields and optional datasheet
URLs.

`GET /api/projects/{id}/stackup` returns the parsed board stackup: copper
layers, dielectric layers with thickness/material, total thickness, finish,
via counts and design rules.

`GET /api/projects/{id}/checks` returns normalized findings:

```json
{
  "revision": 42,
  "erc": [{"id": "…", "severity": "warning", "rule": "…", "message": "…",
           "sheet": "ir_amp", "x": 120.5, "y": 44.0, "refs": ["U7"],
           "fingerprint": "…"}],
  "drc": [{"id": "…", "severity": "error", "rule": "…", "message": "…",
           "layer": "F.Cu", "x": 71.2, "y": 18.3, "refs": ["C12"],
           "fingerprint": "…"}]
}
```

Findings are cached by revision and refreshed when files change; the browser
maps `sheet`/`x`/`y` or `layer`/`x`/`y` to scene markers and focuses them on
click.

## Library explorer

Project scope (libraries from one project's `sym-lib-table` / `fp-lib-table`;
entries outside the allowed roots are skipped and return `403`):

- `GET /api/libraries?project=…`
- `GET /api/libraries/symbols?project=…&library=…`,
  `GET /api/libraries/symbol?project=…&library=…&symbol=…`
- `GET /api/libraries/footprints?project=…&library=…`,
  `GET /api/libraries/footprint?project=…&library=…&footprint=…` (includes
  `models`, see below)

Catalog (all accessible libraries, independent of projects; library ids are
`<source>:<symbol|footprint>:<name>`, sources `uls`, `kicad`, `extraN`,
`project`):

- `GET /api/catalog` — `sources`, `symbolLibraries`, `footprintLibraries`
  (`id`, `source`, `name`, `count`, `path`, `projects`), `modelRoots`,
  `variables` (resolved path variables) and `stock` directories.
- `GET /api/catalog/symbols?lib=<id>` → `{library, symbols, errors}`;
  `GET /api/catalog/symbol?lib=<id>&name=…` → symbol preview.
- `GET /api/catalog/footprints?lib=<id>` → `{library, footprints, errors}`
  (each footprint has `file` — the name used in `Library:Footprint` — and its
  raw `models`); `GET /api/catalog/footprint?lib=<id>&name=…` → footprint
  preview with `models: [{path, resolved, exists, status
  (ok|embedded|missing|unresolved|outside_roots), unresolved, format, offset,
  scale, rotate, hide, opacity, modelId}]`.
- `GET /api/catalog/component?lib=<id>&name=…[&project=…]` → `{symbol, footprint
  {status (ok|empty|invalid|library_not_found|footprint_not_found), ref,
  message, target, alternatives}, candidates}` — the symbol's resolved
  footprint (with `project`, `lib` is a project library nickname and the
  project's fp-lib-table is used); `candidates` match `ki_fp_filters` when the
  field is empty.
- `GET /api/catalog/footprint-users?lib=<id>&name=…` (or `?ref=Lib:Footprint`)
  → `{ref, users [{libraryId, library, name, source}], scope}`.
- `GET /api/catalog/search?q=…&kind=symbol|footprint|model[&source=a,b][&limit=200]`
  → `{results, total, truncated, elapsedMs, librariesSearched}`. All
  whitespace-separated terms must match (name, value, description, keywords,
  tags; for models the relative path).
- `GET /api/catalog/models?root=<key>[&folder=<rel>]` → folders (with counts)
  and, with `folder`, the model files `{id, name, path, folder, size, format}`.
- `GET /api/catalog/model?id=<modelId>` → file info plus `usedBy` footprints.
- `GET /api/catalog/model-file?id=<modelId>` → the model bytes. Ids are
  `<root key>:<relative path>`; only files with a 3D model extension inside a
  known 3D root or project directory are served.
- `GET /api/catalog/checks[?source=uls,project]` → `{sources (timings),
  summary {total, bySeverity, byKind, bySource}, issues [{severity, kind,
  source, library, libraryName, item, message, target}], truncated}`. Without
  `source`, every source except `kicad` is checked. Results are cached per
  source until a library file changes.

## Events (SSE)

```http
GET /api/events?projects=hardware/demo-board
Accept: text/event-stream
```

Event names and payloads are defined in [`REALTIME.md`](REALTIME.md).
Keep-alive comment every 15–20 s. Add `retry: 3000` hint in stream.
Response buffering must be disabled at the reverse proxy.

## Errors

Use standard HTTP statuses with JSON body:

```json
{"error": {"code": "project_not_found", "message": "Project not configured"}}
```

- `400` invalid path/id
- `403` path outside allowed roots/unauthorized
- `404` project/file/revision not found
- `409` scene currently parsing (client should retry or listen for event)
- `422` scene parse error details (file, message, line/column if available)
- `503` parser busy temporarily

## P1/P2 endpoints

- `GET /api/projects/{id}/revisions` — available commits/tags with metadata
  and cached scene availability.
- `GET /api/projects/{id}/diff?from=…&to=…&domain=sch|pcb|bom|stackup|fab` —
  semantic revision comparison for the review queue.
- `GET /api/projects/{id}/export?view=…&format=svg|png|pdf` — render/export
  current view or derive an export asset.
- `POST /api/projects/{id}/annotations` and comment threads — comments live
  outside KiCad files; requires auth and persistence (P2). Optional
  GitHub/GitLab issue sync.
- `GET /api/projects/{id}/comments` — list/filter review threads; updates
  delivered live.
- WebSocket `/ws/presence` for live cursors/selection presence (P2).
