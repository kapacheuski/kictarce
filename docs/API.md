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
| `GET` | `/api/projects/{id}/bom` | Optional BOM view derived from schematic/PCB |
| `GET` | `/api/events?projects=…` | SSE stream of updates |

Project `id` is a path-safe identifier such as `uls-aihw/ulspcba-pc-g3-rx`
or a configured alias. Server maps it to a directory under allowed roots;
never accepts arbitrary filesystem paths.

### Example project detail

```json
{
  "id": "uls-aihw/ulspcba-pc-g3-rx",
  "title": "ProCopter G3 receiver — revision B",
  "revision": 42,
  "git": {"branch": "main", "commit": "6bb9a17", "dirty": false},
  "files": [
    {"path": "ulspcba-pc-g3-rx.kicad_sch", "kind": "schematic", "hash": "sha256:…", "status": "ready"},
    {"path": "ir_amp.kicad_sch", "kind": "schematic", "hash": "sha256:…", "status": "ready"},
    {"path": "ulspcba-pc-g3-rx.kicad_pcb", "kind": "board", "hash": "sha256:…", "status": "ready"}
  ],
  "errors": []
}
```

## Scene

Response headers: `ETag` = scene hash, `Cache-Control: private, no-store`
while live-updating (or `max-age=0, must-revalidate`). Query parameter `?rev=`
may pin a revision.

Scene fields as in [`ARCHITECTURE.md`](ARCHITECTURE.md#scene-format-draft).
For schematic sheets, include:

- sheet path/instance info and child sheet links;
- symbol/reference/value/footprint/DNP properties;
- pins with `ref`, number, name, net ID;
- wires/labels/junctions/no-connects with bounding boxes;
- `netGraph.byItem` and `netGraph.byPoint`/`segments` for fast click hit-testing.

For PCB:

- layer table with colors, types and visibility defaults;
- footprints with reference/value/position/rotation/layer and pads;
- tracks/arcs/vias/zones/filled polygons with net IDs;
- `nets` table indexed by ID with names;
- optional DRC markers from cached `kicad-cli` reports.

## Link map for synchronized split view

`GET /api/projects/{id}/link-map?rev=42` returns the schematic ↔ PCB mapping
at the requested (or current) revision:

```json
{
  "projectId": "uls-aihw/ulspcba-pc-g3-rx",
  "revision": 42,
  "status": "matched",
  "mismatch": [],
  "refs": {
    "U5": {"symbols":[{"uuid":"…","sheet":"root"}],"footprints":[{"uuid":"…","ref":"U5","board":"ulspcba-pc-g3-rx.kicad_pcb"}]},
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

## Events (SSE)

```http
GET /api/events?projects=uls-aihw/ulspcba-pc-g3-rx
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

## Future endpoints (not in P0)

- `POST /api/projects/{id}/annotations` for comments — requires auth and
  persistence; not part of read-only viewer baseline.
- `GET /api/projects/{id}/diff?from=…&to=…` for revision comparison.
- WebSocket `/ws/presence` for live cursors/comments.
