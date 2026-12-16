# Modern viewer features

This document collects the interaction, appearance and workflow features that
make current hardware viewers feel modern, and maps them onto our roadmap.
It is informed by KiCad 10 itself, KiCAD-Prism, pcbjs, BoardRipper,
Altium 365 and the standalone KiCad viewers by Chris Collins.

References at the end.

## Design direction

- **Canvas first, calm chrome.** The drawing is the product. Toolbars and
  panels are compact, collapsible and float over or dock beside the canvas;
  no modal dialogs for inspection.
- **One coherent theme system.** Light / dark / system, KiCad-like palettes,
  custom themes, and canvas colors driven by design tokens — not hard-coded
  colors scattered through components.
- **Layered clarity.** Transparency, opacity sliders, focus fade, solo and
  isolate are first-class tools for reading dense boards.
- **Direct manipulation.** Hover previews what a click selects. Click
  highlights immediately. Selection survives zoom, sheet changes, split-view
  and live file updates.
- **Keyboard and touch are peers.** Power users get shortcuts and a command
  palette; tablets get pinch-zoom, drag-pan and tap selection.

## 1. Theming and visual system

| Feature | What it means | Priority |
| --- | --- | --- |
| Light / dark / system themes | Respect `prefers-color-scheme`; store an explicit override; apply theme before first paint to avoid flash. | P0 |
| Theme tokens | CSS variables for UI and shared canvas palette tokens (`--canvas`, `--substrate`, grid, foreground, accent, selection, warning/error, highlight colors) so 2D, schematic and 3D agree. | P0 |
| KiCad-like palettes | Ship familiar KiCad-style layer colors for schematic and PCB; optional high-contrast and colorblind-safe palettes. | P0 |
| Canvas backgrounds | Dark, black, light, blueprint-style and paper options; schematic paper color and title-block visibility. | P0 |
| Custom themes | User-editable theme stored as JSON, import/export, live preview while editing. Optionally read project color settings from the KiCad project. | P1 |
| Per-net color rules | Color nets by name pattern (e.g. `GND`, `VCC`, `+3V3`, `*_DIFF`) and per-component-type fills (R/C/L/U/Q/D/J); live preview, enable/disable rules globally or per rule. | P1 |
| Theme in URL | `?theme=dark\|light` overrides for a shared link without overwriting the viewer's saved preference. | P0 |
| Accessibility | Focus-visible styles, ARIA labels, keyboard-only operation, reduced-motion mode (disable fades), never rely on color alone (outlines/shapes/labels). | P0 |

## 2. PCB appearance and layer controls

Inspired by the KiCad Appearance panel (Layers / Objects / Nets tabs), KiCAD
Prism's Board display panel and pcbjs's layer rail.

| Feature | What it means | Priority |
| --- | --- | --- |
| Layer groups | Group layers as on the board: copper, solder mask, solder paste, silkscreen, adhesive, mechanical, fabrication, documentation, user. Collapsible groups; group eye toggles all children. | P0 |
| Per-layer controls | Visibility, color swatch, opacity slider, plain name plus KiCad name (`Top` / `F.Cu`), custom KiCad layer names preserved. Opacity multiplies with object opacity like KiCad. | P0 |
| Object opacity | Separate sliders for tracks, vias, pads and zones; zones translucent by default so copper beneath stays readable. | P0 |
| Visibility filters | Toggles for references, values, footprint text, hidden text, pad numbers, net names on pads, net names on tracks/vias. | P0 |
| Layer presets | Built-in presets such as Top, Bottom, All copper, Outer copper, Inner copper, Drawings, Front assembly, Usual, Show all, Hide all. | P0 |
| User presets | Save the current visibility / opacity / color / filter state as a named preset; apply per project or globally; import/export JSON. | P1 |
| Solo and isolate | Double-click a layer to show it alone; isolate a net or selection with `I`; "net layers only" shows the layers a selected net uses. | P0 |
| Layer focus / bring to front | Clicking a layer name makes it the active layer rendered above inner and far-side layers. Hovering a row reveals its eye toggle without visual noise. | P0 |
| Top / bottom flip | One-key flip between top and bottom views; back side mirrored; active side drawn over inner/far layers; box silk reads mirrored on the back. | P0 |
| Mirror and rotate | Mirror left/right; rotate board 90° with keyboard shortcuts; controls in the PCB rail. | P1 |
| High contrast mode | Selected/active side stays vivid while unrelated layers dim; focus fade leaves selected net/component at full color and fades the rest to ~25–45% (optional, adjustable). | P0 |
| Zone display | Filled / outline / hidden zone modes; board body filled from `Edge.Cuts` with cutouts preserved; optional mask/paste openings using pad/footprint/board margins. | P0 |
| Ratsnest and drill | Toggle unrouted connections (ratsnest) with layer-colored gradients; show/hide drill holes and vias; optional via/barrel hints. | P0 |
| Board facts and ruler | Cursor coordinates (mm/mil), grid step readout, selection size, track width/length, via counts, board outline dimensions. | P0 |
| Butterfly view | Top and bottom sides side-by-side in one view for double-sided inspection. | P1 |

## 3. Schematic appearance

| Feature | What it means | Priority |
| --- | --- | --- |
| KiCad-faithful rendering | Wires, buses, junctions, labels, global/hierarchical labels, sheet pins, power symbols, no-connect flags, notes and title block look like KiCad. | P0 |
| Hop-over crossings | Non-connected wire crossings draw as semicircular hop-overs (KiCad 10 style) instead of ambiguous plain crossings. | P0 |
| Netclass styling | Item-level color/width/line style is preserved; otherwise use the project's net classes, netclass flags and netclass patterns in priority order. | P0 |
| Highlight treatment | Highlighted net draws brighter with halo/outline; non-highlighted objects dim; no flood/pulse; ~120 ms fade-in; reduced-motion renders instantly. | P0 |
| Multi-net highlight | Shift-click adds/removes nets from the highlighted set; a top "Highlighted" bar lists chips with fit and clear actions. | P0 |
| Cross-sheet continuity | A highlighted net lights on every sheet it reaches; sheets containing the net get an indicator dot in the hierarchy list. | P0 |
| Sheet hierarchy | Sidebar with sheet tree, sheet thumbnails/dots, breadcrumb, previous/next sheet `[` `]`, parent sheet shortcut, filter by sheet name. | P0 |
| Visibility filters | Toggle or solo symbols, wires, labels, power, sheets, texts and findings (schematic rail). | P0 |
| Variants / DNP | Show DNP parts as ghosted or crossed-out symbols, hide DNP text/fields, switch KiCad 10 design variant. | P1 |
| Trace net across sheets | World view lays out all sheets carrying the traced net on one canvas with curved links between label/pin counterparts; clickable sheets; chain additional nets. | P1 |
| Sheet insets | Hover a schematic pin to peek at the board around its pad in a live inset (and vice versa); pin, move, resize, chain insets. | P1 |
| Bus and diff-pair handling | Highlight a whole bus or member nets; show differential-pair partners as context. | P1 |

## 4. Selection, inspection and search

| Feature | What it means | Priority |
| --- | --- | --- |
| Selection model | Shared selection across schematic, PCB, BOM and 3D; hover halo previews selection; click selects anchor, modifier adds; selection chip shows path (`R1/2`, `net:GND`). | P0 |
| Focus fade | Non-selected objects fade when a net or component is selected/highlighted; hover never fades the canvas. | P0 |
| Selection inspector | Right-side card shows component data (value, footprint, DNP/BOM, custom fields, MPN, datasheet), connectivity (net, net class, pins/pads) and identity (UUID, file, sheet). PCB net selection adds routed length, layers used, track/via counts. | P0 |
| Highlighted nets bar | Persistent bar with highlighted nets, fit-to-selection and clear; survives zoom, tab and pane switches. | P0 |
| Nets panel | Searchable net list grouped by net class; pin/pad counts, routed length, layers, "no copper on board" warning, click to highlight/fit, multi-select. | P0 |
| Search / command palette | `/` or `Ctrl/⌘+F` searches components, values, footprints and nets; `Ctrl/⌘+K` opens a command palette for projects, parts, views and actions; `/`/`?` reveals shortcuts. Query tokens (`net:`, `ref:`, `value:`, `layer:`, `is:dnp`) and multi-line AND filters. | P0 basic, P1 advanced |
| Deep links | URL records project/revision, view/tab, sheet, selected refs/nets, framed region, side/mirror, layer/preset, theme, variant and divider. Copy link restores the same view. | P0 |
| Context menu | Right-click actions: highlight net, isolate, fit, copy net/ref, search web, comment here. | P1 |
| Measure and snap | PCB ruler snapping to pad/via centers, nearby pad/via/track end/edge corner, then nearest point on track/edge; `Shift` places a free point. Shows distance, ΔX, ΔY, angle, both endpoints and mm/mil toggle. | P1 |
| Insets / picture-in-picture | Live small view of the other document opened from a pin/pad, with dashed connector and chained navigation, useful alongside split view. | P1 |
| Dockable panels and tabs | Resizable/collapsible side panels, panel memory per mode, multiple open projects/boards in tabs. | P1 |

## 5. Data views and engineering tools

| Feature | What it means | Priority |
| --- | --- | --- |
| BOM view | Sortable/searchable BOM built from schematic + PCB; reference/value/footprint/quantity/DNP/BOM flags; row selection cross-probes the canvas; CSV export. | P1 |
| Variants | KiCad 10 design-variant selector; effective BOM and DNP visibility follow the variant; variant included in URL and live updates. | P1 |
| Stackup tab | Layer stack cross-section, total thickness, copper layer count, dielectric/prepreg details, copper finish, via counts, design rules. | P1 |
| ERC / DRC findings | Render KiCad CLI JSON markers on schematic/PCB with severity colors/shapes (error/warning/info), findings list with rule name, click to zoom, previous/next, filters; markers survive recompiles by fingerprint. | P1 |
| Routing stats | Routed length, used layers, track/via count per net; optional length target/skew display and differential-pair context. | P1 |
| Export view | Export the visible canvas as SVG or PNG; optional PDF/plot export; export netlist/BOM; copy netlist text. | P1 |
| Interactive assembly BOM | Optional assembly/BOM side panel linked to board highlight (Interactive HTML BOM-style) for bench work. | P2 |
| Test points / bench notes | Optional markers and notes for repair/bench lookup, stored in viewer metadata (not KiCad files). | P2 |

## 6. Review, Git and collaboration

Reference: KiCAD Prism's review workflow and Altium 365's viewer.

| Feature | What it means | Priority |
| --- | --- | --- |
| Revision-aware project browser | Cards with thumbnail, counts, DRC pill; branch/commit/dirty metadata; open any commit or tag from cache. | P1 |
| Design comparison | Compare two revisions across schematic, PCB, BOM, stackup and fabrication: review queue grouped into Components, Nets, Rules & constraints, Layout & documentation; filter by status/owner; composite, side-by-side or old/new presentation; added/removed/modified highlights; layer focus per change; ignore zone refill/page renumbering/UUID noise. | P2 |
| Comments and threads | Comment on a part, net, point or area; class/severity, rich text, image snips/attachments, replies, reactions, resolve; anchored to revision and follow objects across revisions; missing-object warnings. | P2 |
| Issue-tracker bridge | Optional publish comment thread as GitHub/GitLab issue and sync replies/state. | P2 |
| Presence and live review | Optional cursors/selection presence over WebSocket; comments update live; read-only for KiCad files. | P2 |
| View sharing | Share URL for any view, revision, comparison or comment thread; export review queue CSV and discussion Markdown. | P1 basic, P2 full |
| Embed mode | Read-only iframe/embed mode (`?embed=1`) with postMessage API for hover/select/theme/view; useful in docs and wikis. | P2 |

## 7. 3D board view

| Feature | What it means | Priority |
| --- | --- | --- |
| 3D assembly | Render board + STEP/GLB component models; orbit, pan, zoom, perspective/ortho, top/bottom flip, realistic vs simple colors, board substrate toggle. | P2 |
| Layer separation | Explode/separate the stackup (stackup separation slider), show/hide copper layers, layer preset shared with 2D. | P2 |
| Net X-ray / isolate | Highlighted net drawn over everything as X-ray; other copper faint; connected components become see-through shells; `I` isolates the net. | P2 |
| Variant/DNP and part visibility | Show/hide DNP per variant; right-click hide/show-only a component; model placeholders when a 3D model is missing. | P2 |
| 3D measure | Snap to pad/via centers, track ends and layer surfaces; show ΔX, ΔY, ΔZ. | P2 |

## 8. Performance, loading and platform

| Feature | What it means | Priority |
| --- | --- | --- |
| GPU rendering | PixiJS 8 / WebGL2 with GPU buffers, glyph atlas, culling and typed arrays; target 60–120 fps on dense multi-layer boards. | P0 |
| Progressive scene updates | For large projects stream scene facets/stages so the board body appears before full details; show compact build progress. | P1 |
| Live updates | SSE revision push; both split panes advance together; keep camera, panes, selection and highlighted nets. | P0 |
| Offline-friendly client (optional) | IndexedDB cache for recently viewed scenes; optional standalone/lite build later. Server remains source of truth. | P2 |
| Remembered per-board state | Camera, layers, side/mirror, selected item, highlighted nets, variant, grid/ratsnest per project/board. | P0 |
| Touch and tablet | Pinch zoom around fingers, drag pan, tap select, larger hit targets; works over Tailscale/VPN. | P0 basic, P1 polish |
| Reverse-proxy friendliness | Hashed static assets, ETag scenes, SSE buffering disabled, no WebSocket requirement for core features. | P0 |

## 9. Suggested visual design language

- **Dark-first engineering canvas** with a light theme of equal quality;
  neutral surfaces, one accent color, semantic severity colors, thin borders.
- **Compact floating/docked panels:** layer rail and sheet tree on the left,
  selection/inspector and search on the right, status bar at the bottom,
  slim top bar with project/revision/update status.
- **Typography:** clean UI sans for chrome, legible KiCad-like schematic font
  (or bundled outline font) on canvas with cached glyph atlas; monospace for
  coordinates, net names and IDs.
- **Motion:** 100–150 ms ease fades for selection/highlight and panel
  transitions; no pulsing/flood effects; honor `prefers-reduced-motion`.
- **Selection visuals:** hover = soft halo; selected = accent outline plus
  faint fill; highlighted net = bright net color plus halo; non-selected =
  dimmed/desaturated, not hidden.
- **Icons and labels:** icon-only toolbar with tooltips showing shortcut;
  labels in layer panel use plain names plus technical names.
- **Empty and loading states:** skeleton/status line, not blank flashes;
  errors are inline banners, never blocking modals.

## Sources

- KiCad 10 PCB Editor manual — Appearance panel (Layers / Objects / Nets),
  opacity, presets, high-contrast mode, net highlighting:
  <https://docs.kicad.org/10.0/en/pcbnew/pcbnew.html>
- KiCad 10 Schematic Editor manual:
  <https://docs.kicad.org/10.0/en/eeschema/eeschema.html>
- KiCad 10 release notes (dark mode, variants, hop-over display, DRC rules):
  <https://www.kicad.org/blog/2026/03/Version-10.0.0-Released/>
- KiCAD Prism — viewing designs, comments, design comparison:
  <https://krishna-swaroop.github.io/KiCAD-Prism/use/viewing-designs/>
  <https://github.com/krishna-swaroop/KiCAD-Prism>
- pcbjs viewer docs — layer presets, view query, selection, focus fade,
  schematic view, panels, embed API:
  <https://pcbjs.dev/development/interaction/viewer>
  <https://pcbjs.dev/development/interaction/highlight>
- BoardRipper — net highlight, per-net color rules, butterfly view, touch,
  multi-line search, deep links, dockable panels:
  <https://github.com/alexeyinwerp/BoardRipper>
- Altium 365 Web Viewer — schematic/PCB/3D/BOM views, search, cross-probe,
  comments, comparison, measurement, layer graphics:
  <https://altium.com/documentation/altium-365/viewers/web-viewer>
  <https://altium.com/documentation/altium-365/design-data-comparison>
- Chris Collins KiCad board and schematic viewers — net lit across all
  sheets, pins/parts list, sheet dots, measurement, SVG/PNG export:
  <https://geekychris.github.io/tools/kicad-pcb/>
  <https://geekychris.github.io/tools/kicad-sch/>
- KiCad interactive HTML BOM:
  <https://github.com/openscopeproject/InteractiveHtmlBom>
