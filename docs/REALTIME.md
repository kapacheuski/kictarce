# Realtime updates

## Requirement

When a `.kicad_sch`, `.kicad_pcb`, or related project file changes on disk,
any open browser tab showing that project updates within ~1–2 seconds without
a full reload, without losing the current sheet, camera or highlighted net.
Edits come from KiCad saves, `git pull`, scripted schematic generation, or
repository checkout—so updates must be detected reliably across all of them.

## Server-side event flow

```text
watchfiles (inotify)
  └─ raw events (path, action, timestamp)
       │
       ▼
debounce + filter (150–300 ms per project; ignore .git, backups, locks, build)
       │
       ▼
hash changed files (sha256) ── unchanged? drop
       │
       ▼
parse worker (priority: currently viewed files first)
       │
       ├─ success → new Scene cached, revision++, publish event
       └─ failure → keep last good Scene, publish parse.error
       │
       ▼
EventHub (per project, per client)
       │
       ▼
SSE `/api/events` (one-way server → browser)
```

### Watcher specifics

- Use **watchfiles** with a per-project watch root; fallback to polling if the
  filesystem does not report reliable events (e.g. some network mounts).
- Ignore by default: `.git/`, `out/`, `__pycache__/`, `node_modules/`, `*.lck`,
  `*-backups/`, `_autosave-*`, `.kicad_prl`, temp files and editor swap files.
  Include `.kicad_sch`, `.kicad_pcb`, `.kicad_pro`, `.kicad_sym`, `.kicad_mod`
  and project-local libraries. A rename into place (atomic save) is normal in
  KiCad; coalesce rename/create/modify bursts into one project event.
- Watch **roots**, not individual files, so new projects and new sheets are
  discovered automatically.
- Debounce per project, not globally; a large board save in project B must not
  delay a sheet save in project A.
- Content hash prevents duplicate rebuilds from touch/metadata events.

### Revision model

Each project has a monotonic `revision` integer plus file content hashes:

```json
{
  "projectId": "uls-aihw/ulspcba-pc-g3-rx",
  "revision": 42,
  "scenes": {
    "ulspcba-pc-g3-rx.kicad_sch": {"hash": "sha256:…", "status": "ready"},
    "ulspcba-pc-g3-rx.kicad_pcb": {"hash": "sha256:…", "status": "ready"}
  },
  "changedFiles": ["ulspcba-pc-g3-rx.kicad_sch"],
  "updatedAt": "2026-12-16T21:00:00Z"
}
```

A new `version` is committed atomically after each successfully parsed scene
or set of scenes. Clients request the new scene by hash/revision; old scenes
remain readable while a new one renders so there is no blank frame.

## Browser flow

### Channel

Start with **Server-Sent Events** (`text/event-stream`) because updates are
one-way and SSE works through normal proxies without WebSocket upgrade
complexity:

```text
GET /api/events?projects=uls-aihw/ulspcba-pc-g3-rx
```

For the first server release, SSE is enough. Add a WebSocket only when we
need client → server live messages (presence/cursors/comments).

Heartbeat comment every 15–20 s keeps proxies from timing out. On reconnect
(`EventSource` retries automatically), client sends `Last-Event-ID` or fetches
`/api/projects/{id}` and compares revision/hash.

### Proposed events

```text
event: hello
data: {"serverVersion":"0.1","revision":42}

event: project.changed
data: {"projectId":"uls-aihw/ulspcba-pc-g3-rx","revision":43,
       "changedFiles":["ulspcba-pc-g3-rx.kicad_sch"],
       "scenes":[{"file":"ulspcba-pc-g3-rx.kicad_sch","hash":"sha256:…","status":"ready"}]}

event: scene.ready
data: {"projectId":"uls-aihw/ulspcba-pc-g3-rx","file":"ulspcba-pc-g3-rx.kicad_sch",
       "revision":43,"hash":"sha256:…","sceneUrl":"/api/scenes/…/…"}

event: parse.error
data: {"projectId":"uls-aihw/ulspcba-pc-g3-rx","file":"ulspcba-pc-g3-rx.kicad_sch",
       "revision":43,"message":"Unexpected token at line 182","keptRevision":42}

event: heartbeat
data: {"time":"2026-12-16T21:00:15Z"}
```

`project.changed` tells the UI something happened; `scene.ready` supplies the
new scene URL/hash. A single event can combine both for small updates, but
keeping them separate lets the UI show “updating…” while parsing.

### Client-side state preservation

Store per viewer / per pane:

- current project, active pane(s), split orientation and divider position
- schematic sheet/instance; PCB file for the synchronized split
- camera `center`, `zoom`, rotation/flip for **each** pane
- selected item UUID, selected ref and selected net ID/name
- layer visibility/opacity, theme
- search query/filter

In synchronized split view, a project event may include both schematic and
PCB scenes. Fetch and swap the changed pane's buffers atomically; then
recompute/refresh the shared link map from the same `revision` before restoring
selection and highlight in both panes. If only one file changed, keep the
unchanged pane's camera/selection and mark the pair as mismatched until the
other file catches up.

On `scene.ready`:

1. Fetch the new scene while keeping the old canvas visible.
2. Build GPU buffers off-screen.
3. Swap on success.
4. Restore camera; if the sheet changed, keep camera if bounds still valid.
5. Re-resolve selection by UUID; if missing, clear it and toast “selection
   removed”.
6. Re-resolve highlighted net by net name/ID; if missing, clear highlight and
   toast; otherwise reapply highlight to new geometry.
7. Fade/indicate last-updated time in status bar.

Never call `location.reload()` for file changes.

### Parse errors and partial saves

Editors and KiCad can write files over several events or while the file is
temporarily incomplete. Rules:

- Treat parse failure as recoverable: keep the last good scene and highlight
  it as stale (e.g. subtle “last valid 12:04:31” status).
- Retry a parse after a short backoff if the file is still being written;
  re-check content hash first.
- Show error banner with file path and message; allow “show last good scene”.
- Do not emit `scene.ready` for partial/failed content.

### Fallback

If SSE disconnects or is blocked by a reverse proxy:

- show reconnect indicator;
- poll `/api/projects/{id}` every 5–10 s while disconnected;
- on reconnect compare `revision`/hash and fetch any missed scene.

### Synchronized split-view updates

- A project revision event can carry changed schematic and/or PCB files. Fetch
  both needed scenes and the matching `link-map` for the same revision before
  swapping; never leave one pane on revision N and the other on N+1 without an
  explicit “updating / stale” indicator.
- Preserve **each pane's** camera, layer state, selected ref and highlighted
  net across updates. Reapply highlights through the new link-map; if a net or
  ref no longer exists in one pane, clear that pane's highlight and show
  “not found in PCB/schematic”.
- If only `.kicad_sch` changed, update the schematic pane and link-map; keep
  the PCB pane visible, mark the pair as mismatched until the board is saved
  again, and report which items cannot be synchronized.
- If a scene is still being parsed, show the last good pane with an
  “updating…”/stale marker rather than mixing revisions silently.

### Multiple users

Server EventHub keeps a set of subscribers per project; events are broadcast
to all connected browsers. Clients do not own the parse pipeline. No per-user
state is needed on the server for read-only mode; presence/cursors, if added
later, use a separate WebSocket channel and ephemeral in-memory presence map.

## Deployment notes

- Run one Uvicorn worker with watcher+parse pool for a single server; use a
  process manager (systemd/Docker restart policy). If scaling to multiple
  workers, move EventHub to Redis pub/sub and ensure only one watcher parses
  per project.
- Reverse proxy (Caddy/Nginx/Traefik) must disable response buffering for
  `/api/events` and keep read timeout > heartbeat interval.
- Bind only to the Tailscale/VPN interface or protect with auth middleware.
- Persistent cache directory (e.g. `/var/cache/kicad-viewer`) is optional;
  cache can be rebuilt from source files.

## Acceptance tests

1. Save a `.kicad_sch` in KiCad → browser updates within 2 s; camera and net
   highlight unchanged; no page reload.
2. Modify a net label → old highlight cleared gracefully if net disappeared;
   new net selectable by click.
3. Save a malformed/truncated file → last good scene remains; error banner
   appears; fixing file clears error and updates.
4. `git checkout` across branches / `git pull` → batch of file changes
   coalesces into one revision and update.
5. Restart server → SSE reconnects; clients fetch current revision.
6. Two browser tabs on the same project both update.
7. Large board save while another project is viewed → only affected project
   updates; no cross-project stall.
8. Synchronized split view: save a schematic wire/net change → both panes
   refresh, shared net highlight follows the new label/net if still present;
   camera and divider position remain unchanged. Save only one side and confirm
   the mismatch state is shown without losing the other pane's scene.
