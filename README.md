# Schematic & PCB Viewer

Modern, fast browser viewer for KiCad 10 hardware designs. Built to be used as
a self-hosted schematic and PCB browser on the UAVLAS server, with click-to-
highlight nets, cursor-centred zoom, multi-sheet projects, a synchronized
schematic + PCB split view, and live updates when files change on disk.

Status: **planning / architecture**. The pilot target is the ProCopter G3
receiver in `uls-aihw/`.

## Planned stack

- **Browser:** TypeScript, Svelte 5 (or React if preferred), Tailwind CSS,
  PixiJS 8 / WebGL2, overlay canvas for highlights and measurement.
- **Server:** Python 3.13, FastAPI, Uvicorn, `watchfiles` (inotify), KiCad
  command-line tools where useful.
- **Transport:** JSON scene API + Server-Sent Events (SSE) for one-way live
  updates; WebSocket later if collaboration needs it.
- **Deployment:** Linux server behind existing VPN/Tailscale, reverse proxy,
  read-only access, containerised.

## Documents

- [`docs/PLAN.md`](docs/PLAN.md) — product requirements, features and phased roadmap
- [`docs/IMPLEMENTATION.md`](docs/IMPLEMENTATION.md) — step-by-step build order with tasks, files and exit criteria
- [`docs/MODERN-FEATURES.md`](docs/MODERN-FEATURES.md) — researched feature catalog: themes, layer transparency/presets, focus fade, search, 3D, review tools and sources
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — components, data model and rendering design
- [`docs/REALTIME.md`](docs/REALTIME.md) — file watching, cache invalidation and live update protocol
- [`docs/API.md`](docs/API.md) — draft HTTP, scene and event API

## First milestone

Open `uls-aihw/ulspcba-pc-g3-rx/` in the browser with modern light/dark
theming, pan/zoom at the cursor, tune PCB layers with transparency, presets
and visibility filters, click a wire or label on the schematic to highlight
its complete net across sheets, show the schematic and PCB side-by-side with
synchronized net/component selection, and see both panes update automatically
when files change on disk.

## Why this repository exists

KiCanvas is a useful lightweight viewer, but its current implementation is
not enough for our workflow: KiCad 10 board net data parses into an empty net
panel, schematic sheets do not support click-to-highlight nets, and patching
the minified bundle is hard to maintain. This project is a clean, maintained
viewer built around KiCad's files and our server-side tooling.
