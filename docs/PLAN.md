# Product plan

## Goal

A read-only browser for KiCad 10 projects on the UAVLAS server. Engineers can
browse schematics and PCBs from any device on the internal network, inspect
nets and components, and see edits appear without refreshing the page.

The viewer is deliberately **read-only**. KiCad remains the editor and source
of truth. The viewer parses and displays files, but never saves or modifies
KiCad files.

## Users and use cases

- **Firmware engineer:** click a schematic net or PCB pad to see every
  connected pin, wire and component; search by reference or net name.
- **Hardware reviewer:** inspect a pull request or live design, check sheets,
  layers and component values, measure board geometry.
- **Production / bench:** look up a component or net in the browser, see its
  BOM/reference and PCB location, avoid opening KiCad on a laptop.
- **Remote collaborator:** open a private link over Tailscale/VPN and review
  a board with the same view state as the author.

## Functional scope

### P0 — first usable viewer (pilot on `uls-aihw`)

**Schematic**

- Multi-sheet project hierarchy (root + child sheets, with repeated instances).
- Smooth pan/zoom; **zoom follows the mouse pointer**; fit page/sheet shortcut.
- Click a wire, label, power symbol or pin to **highlight the entire net**.
- Net search/filter panel; click a result to highlight it and optionally zoom.
- Show net name under cursor and in a small status badge; `Esc` clears.
- Highlight geometry: wires, connected labels, connected pins and sheet pins.
- Ref/highlight search for a component; select component and inspect properties.

**PCB**

- Render copper/silkscreen/outline layers with visibility, opacity and layer presets.
- Net list from KiCad 10 name-only net references; click track/via or choose a
  net to highlight; footprints and BOM list searchable.
- Board bounds, layer legend, background/theme matching the UI.
- Preserve highlight and camera when switching between schematic and PCB.

**Synchronized PCB + schematic split view**

- **Layout:** show schematic and PCB side by side (vertical split) or stacked
  (horizontal split), with a draggable divider, independent pane zoom/pan and
  a single-pane toggle. Each pane keeps its own cursor-centred zoom.
- **Shared selection:** click a wire/label/pin/net in the schematic or a
  track/via/zone/pad in the PCB → the same net highlights in **both** panes.
  Clicking a symbol/footprint selects the same reference in both panes.
- **Reveal in other pane:** selecting an item optionally pans the other pane
  to its bounding box; if it was off-screen or on another sheet/page, zoom to
  fit it. A toolbar toggle controls whether reveal is automatic.
- **Net and component mapping:** schematic symbol instances are linked to PCB
  footprints by reference/UUID; schematic nets are linked to PCB nets by
  canonical net name, with a mismatch report when the schematic and PCB are
  at different revisions (e.g. a partially updated board).
- **Status bar:** shows what is selected, net name, reference, pane sync
  state, and any unmatched schematic/PCB items.
- **Realtime-safe:** live updates replace both scene buffers atomically at the
  same revision; the camera, selected component and highlighted net survive
  if the objects still exist.

**Realtime**

- Server watches project directories and rebuilt scenes on file changes.
- Browser updates in place—no full page reload, no flash.
- Show a subtle update notice with timestamp; preserve viewport, selection and
  highlighted net if they still exist after the update.
- Parse errors show a non-blocking error banner while keeping the last good scene.

**Access and deployment**

- Private/internal deployment behind Tailscale/VPN or existing auth.
- Canonical project name, read-only HTTP API, no path traversal.
- Responsive desktop/tablet layout; keyboard shortcuts and dark/light themes.

### P1 — project browser for the server

- Repository and project browser: list all hardware repositories/projects.
- Git-aware metadata: branch, commit, dirty state; link to commit.
- Synchronized split-view enhancements: optional linked pan/zoom between an
  already aligned schematic sheet and PCB view, hover cross-highlight, and
  “find on sheet/board” from search results.
- Position bookmarks and copyable deep links, e.g.
  `/p/uls-aihw/ulspcba-pc-g3-rx?sheet=root&net=SAI_SCK&x=...`.
- Search across nets, references, values and footprints.
- Thumbnail/snapshot preview for project list.
- Render ERC/DRC markers from `kicad-cli` JSON with show/hide filters.
- BOM export / component table from the parsed schematic and PCB.
- Multiple project roots configured in one server instance.

### P2 — collaborative and extended tools

- Comments/annotations anchored to a sheet, net or component.
- Optional presence and cursors for live design reviews (WebSocket).
- Git revision/time-travel view (read older commits from a cache or worktree).
- Measurement tools, net-length estimates and layer stackup view.
- 3D board preview from STEP/GLB models if the hardware repositories carry
  lightweight model assets; falls back gracefully when models are absent.
- Optional PCB glitch/diff overlay between two revisions.

## Non-goals for early versions

- Editing schematics or boards in the browser.
- Running arbitrary KiCad Python plugins from the server.
- Replacing KiCad's ERC/DRC engines; we only display their reports.
- Public internet access by default.

## UX principles

- **Canvas first:** one focused viewer with a slim side panel; no heavy form UI.
- **Keyboard:** `/` search, `F` fit page, `L` layers, `Esc` clear highlight,
  `N` net list, `Space` drag pan.
- **Immediate feedback:** highlight on click; no modal dialogs for inspection.
- **State survives updates:** updates should not move the camera or drop the
  user's current net selection.
- **Clear status:** current project, branch/commit, update time, parse errors,
  and whether a scene is being rebuilt.

## Performance targets

- Initial schematic scene: < 500 ms server cache hit, < 2 s first parse for
  the receiver; browser interactive in < 1 s.
- Realtime update visible: < 1–2 s after file save on local disk (excluding
  expensive ERC/DRC runs).
- Pan/zoom: 60 fps on a typical laptop for boards with 100k+ primitives.
- Highlight click response: < 100 ms including overlay redraw.
- Memory: server scene cache bounded; frontend scene held in typed arrays.

## Delivery phases

1. **Foundation:** repository scaffold, KiCad 10 parser/normaliser, scene
   fixture from `uls-aihw`, Python tests comparing parsed pin nets with the
   exported KiCad netlist.
2. **Schematic MVP:** Svelte + WebGL/Canvas renderer, cursor zoom, net
   highlight, search, sheet tree.
3. **PCB MVP:** layer stack, board primitives, footprints, net highlight.
4. **Synchronized split view:** side-by-side schematic + PCB workbench,
   shared net/component selection, reveal-in-other-pane, link-map validation.
5. **Server realtime:** watchfiles watcher, versioned scenes, SSE updates,
   state preservation, error handling (both split panes stay in sync).
6. **Server browser:** project list, config, auth/VPN deployment, snapshots,
   ERC/DRC overlay.
7. **Pilot:** use on a real flight-hardware project, collect feedback, tighten
   performance and keyboard workflows.

## Open decisions

1. **Repository owner/hosting:** private `kapacheuski/kicad-viewer` initial
   plan; move to `UAVLAS` organization if this becomes shared company
   infrastructure.
2. **UI framework:** Svelte 5 (recommended for smaller bundle) vs React
   (larger hiring/ecosystem). Rendering core must stay framework-agnostic.
3. **Auth:** Tailscale/VPN-only initially; OIDC/passkey if exposed beyond the
   internal network.
4. **Storage:** filesystem cache initially; SQLite for metadata only if
   project search/history needs it.
5. **3D:** defer until STEP/GLB conversion is proven worthwhile.
