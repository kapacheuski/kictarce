# Product plan

## Goal

A read-only browser for KiCad 10 projects on the UAVLAS server. Engineers can
browse schematics and PCBs from any device on the internal network, inspect
nets and components, and see edits appear without refreshing the page.

The viewer is deliberately **read-only**. KiCad remains the editor and source
of truth. The viewer parses and displays files, but never saves or modifies
KiCad files.

A researched catalog of modern viewer features and sources lives in
[`MODERN-FEATURES.md`](MODERN-FEATURES.md); the roadmap below incorporates it.
Concrete build order, tasks and exit criteria are in
[`IMPLEMENTATION.md`](IMPLEMENTATION.md).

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

- Multi-sheet project hierarchy (root + child sheets, with repeated instances),
  sheet tree with net indicator dots, breadcrumb, `[`/`]` sheet navigation.
- Smooth pan/zoom; **zoom follows the mouse pointer**; fit page/sheet shortcut.
- KiCad-faithful rendering: wires, buses, junctions, labels, global/hierarchical
  labels, sheet pins, power symbols, no-connect flags and KiCad 10 hop-over
  arcs for non-connected crossings. Preserve item-level color/width/line style
  and apply project netclass styles in priority order.
- Click a wire, label, power symbol or pin to **highlight the entire net**;
  highlighted net lights on every sheet it reaches and other objects dim.
  Shift-click adds/removes nets from the highlighted set; a Highlighted bar
  lists nets with fit/clear actions.
- Net search/filter panel; click a result to highlight it and optionally zoom.
- Show net name under cursor and in a small status badge; `Esc` clears.
- Highlight geometry: wires, connected labels, connected pins and sheet pins.
- Visibility filters for symbols, wires, labels, power, sheets, texts and
  findings; toggle DNP parts as ghosted/crossed-out.
- Ref/highlight search for a component; select component and inspect properties.

**PCB**

- Layer groups (copper, solder mask, solder paste, silkscreen, adhesive,
  mechanical, fabrication, documentation, user) with collapsible sections,
  group toggles, plain + KiCad layer names and per-layer color/opacity.
- **Layer transparency:** per-layer opacity multiplied with object opacity
  sliders for tracks, vias, pads and zones; zones translucent by default.
- **Layer presets:** Top, Bottom, All copper, Outer copper, Inner copper,
  Drawings, Front assembly, Usual, Show all, Hide all, plus user-saved presets
  (visibility/opacity/color/filters) with JSON import/export.
- Visibility filters for references, values, footprint text, hidden text, pad
  numbers, net names on pads/tracks/vias; solo a layer with double-click,
  isolate a net/selection, bring active layer to front.
- Top/bottom flip (back mirrored), active-side high contrast and focus fade;
  grid and ratsnest toggles; filled/outline zones; board body from `Edge.Cuts`.
- Net list from KiCad 10 name-only net references, grouped by net class with
  pin count, routed length and layers used; click track/via or choose a net to
  highlight; footprints and BOM list searchable.
- Board bounds, layer legend, background/theme matching the UI, mm/mil units.
- Preserve highlight and camera when switching between schematic and PCB.

**Appearance and theming**

- Light / dark / system theme applied before first paint; shared CSS + canvas
  tokens for UI, schematic, PCB and 3D; KiCad-like default palettes plus
  high-contrast and colorblind-safe options; selectable canvas backgrounds.
- Theme override in URL (`?theme=dark`) for shared links; saved preference in
  browser storage. P1: custom theme editor with live preview, per-net color
  rules by name pattern and per-component-type fills.
- Remember camera, layers, side/mirror, selection, highlighted nets, grid and
  variant per project/board; honor `prefers-reduced-motion`.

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

**Navigation, selection and inspection**

- Shared selection across schematic/PCB panes: hover halo previews the click
  target; selected objects get an accent outline and focus fade dims the rest;
  selection chip shows the path (e.g. `R1/2`, `net:GND`).
- Selection inspector: value, footprint, DNP/BOM flags, custom fields, MPN,
  datasheet, net and net class, UUID/sheet identity; PCB net readout adds
  routed length, layers used, track/via counts.
- Command palette (`Ctrl/⌘+K`) and quick search (`/` or `Ctrl/⌘+F`) for nets,
  references, values, footprints and sheets; `?` opens the shortcut map.
- Deep links encoding revision, tab, sheet, selected refs/nets, framed region,
  side/mirror, layer/preset, theme and split divider; copy-view action.
- Keyboard navigation: `F` fit, `Esc` clear/ascend, `Space` flip top/bottom
  on PCB, `Q`/`E` rotate 90°, `G` grid, `N` ratsnest, `I` isolate, `L` layers,
  `WASD`/arrows pan; touch pinch-zoom, drag-pan and tap on tablets.
- Units mm/mil toggle, cursor coordinates, grid step and selection readouts in
  the status bar.

**Realtime**

- Server watches project directories and rebuilt scenes on file changes.
- Browser updates in place—no full page reload, no flash.
- Show a subtle update notice with timestamp; preserve viewport, selection and
  highlighted net if they still exist after the update.
- Parse errors show a non-blocking error banner while keeping the last good scene.

**Access and deployment**

- Private/internal deployment behind Tailscale/VPN or existing auth.
- Canonical project name, read-only HTTP API, no path traversal.
- Responsive desktop/tablet layout; keyboard shortcuts and accessible
  light/dark/system themes.

### P1 — project browser for the server

- Repository and project browser: list all hardware repositories/projects.
- Git-aware metadata: branch, commit, dirty state; link to commit.
- Synchronized split-view enhancements: optional linked pan/zoom between an
  already aligned schematic sheet and PCB view, hover cross-highlight, and
  “find on sheet/board” from search results.
- Live sheet insets: hover a pin/pad to peek at its counterpart in the other
  document; pin, move, resize and chain insets.
- Trace-net-across-sheets world view: all sheets carrying the net on one
  canvas with curved label/pin links; clickable sheets and chained nets.
- Position bookmarks and saved views; copyable deep links, e.g.
  `/p/uls-aihw/ulspcba-pc-g3-rx?sheet=root&net=SAI_SCK&x=...`.
- Advanced search with query tokens (`net:`, `ref:`, `value:`, `layer:`,
  `is:dnp`) and multi-line AND filters across nets, references, values,
  footprints and BOM fields.
- Custom theme editor with live preview, per-net color rules by name pattern,
  per-component-type fills, user layer presets import/export.
- Measurement tool with pad/via/track/edge snapping, distance/ΔX/ΔY/angle and
  mm/mil toggle; routing stats, net-length estimates and differential pairs.
- KiCad 10 design variants: selector with DNP ghosting, effective BOM and
  assembly visibility; BOM table with selection cross-probe and CSV export.
- Stackup tab: layer cross-section, thickness, copper layers, dielectric,
  finish, via counts and design rules.
- Render ERC/DRC markers from `kicad-cli` JSON with severity, findings list,
  click-to-zoom and show/hide filters.
- Thumbnail/snapshot preview for project list; export visible view as
  SVG/PNG (and optional PDF/netlist).
- Multiple project roots configured in one server instance.

### P2 — collaborative and extended tools

- Comments/threads anchored to a sheet, net, component, point or area, with
  class/severity, rich text, image snips, replies, reactions, resolve and
  revision-aware reattachment; optional GitHub/GitLab issue publishing.
- Optional presence and cursors for live design reviews (WebSocket).
- Git revision/time-travel view (read older commits from a cache or worktree).
- Design comparison between two revisions: schematic/PCB/BOM/stackup/fab
  domains, grouped change queue, composite/side-by-side/old-new views,
  added/removed/modified highlighting, per-change layer focus and CSV export.
- 3D board preview from STEP/GLB models: orbit, stackup separation, realistic
  colors, DNP/part visibility, net X-ray/isolate, 3D measurement; falls back
  gracefully when models are absent.
- Interactive assembly BOM / bench notes and test-point markers stored in
  viewer metadata (never in KiCad files).
- Optional view/embed mode (`?embed=1`) with postMessage API for docs/wikis;
  optional offline client cache or standalone lite build.

## Non-goals for early versions

- Editing schematics or boards in the browser.
- Running arbitrary KiCad Python plugins from the server.
- Replacing KiCad's ERC/DRC engines; we only display their reports.
- Public internet access by default.

## UX principles

- **Canvas first:** one focused viewer with compact collapsible panels; no
  heavy form UI or modal inspection dialogs.
- **Keyboard and touch:** `/` search, `Ctrl/⌘+K` palette, `F` fit page,
  `L` layers, `Esc` clear highlight, `N` net list, `Space` flip PCB side,
  `?` shortcuts; pinch-zoom/drag-pan/tap on tablets.
- **Immediate feedback:** highlight on click with ~120 ms fade; hover preview;
  no modal dialogs for inspection.
- **State survives updates:** updates should not move the camera, change
  layers, close panes or drop the user's current net selection.
- **Clear status:** current project, branch/commit, update time, parse errors,
  and whether a scene is being rebuilt.
- **Accessible by default:** reduced motion, colorblind-safe palettes,
  focus-visible keyboard navigation, never rely on color alone.

## Performance targets

- Initial schematic scene: < 500 ms server cache hit, < 2 s first parse for
  the receiver; browser interactive in < 1 s.
- Realtime update visible: < 1–2 s after file save on local disk (excluding
  expensive ERC/DRC runs).
- Pan/zoom: 60 fps target on a typical laptop for boards with 100k+
  primitives (120 fps on capable GPUs for dense multi-layer boards).
- Highlight click response: < 100 ms including overlay redraw.
- Layer preset / transparency changes redraw in the same frame, no scene
  re-fetch.
- Memory: server scene cache bounded; frontend scene held in typed arrays.

## Delivery phases

1. **Foundation:** repository scaffold, KiCad 10 parser/normaliser, scene
   fixture from `uls-aihw`, Python tests comparing parsed pin nets with the
   exported KiCad netlist.
2. **Schematic MVP:** Svelte + WebGL/Canvas renderer, cursor zoom, net
   highlight, search, sheet tree.
3. **PCB MVP + appearance system:** layer groups, colors, opacity/transparency,
   presets, visibility filters, top/bottom flip, board primitives, footprints,
   net highlight; theme tokens and light/dark/system themes.
4. **Schematic polish + navigation:** netclass styling, hop-over arcs,
   multi-net highlight, focus fade, sheet indicators, command palette, deep
   links, inspector and nets panel.
5. **Synchronized split view:** side-by-side schematic + PCB workbench,
   shared net/component selection, reveal-in-other-pane, link-map validation.
6. **Server realtime:** watchfiles watcher, versioned scenes, SSE updates,
   state preservation, error handling (both split panes stay in sync).
7. **Server browser & data views:** project list, config, auth/VPN deployment,
   snapshots, variants/BOM, stackup, ERC/DRC markers, measurement, insets.
8. **Review and 3D:** revision comparison, comments, 3D board view, embed mode.
9. **Pilot:** use on a real flight-hardware project, collect feedback, tighten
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
