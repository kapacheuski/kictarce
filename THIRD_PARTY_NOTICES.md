# Third-party notices

KicTarce is distributed under the MIT License (see [`LICENSE`](LICENSE)). It
uses the following open-source libraries and tools; their licenses apply to
those components:

## Frontend

- **Svelte** — MIT License — <https://github.com/sveltejs/svelte>
- **PixiJS** — MIT License — <https://github.com/pixijs/pixijs>
- **three.js** (0.188.0) — MIT License — <https://github.com/mrdoob/three.js>
  (3D model viewer, including its OrbitControls and VRMLLoader add-ons;
  loaded lazily in the library explorer).
- **occt-import-js** (0.0.23) — GNU Lesser General Public License v2.1 —
  <https://github.com/kovacsv/occt-import-js>. It bundles **Open CASCADE
  Technology** (LGPL-2.1 with the Open CASCADE exception —
  <https://dev.opencascade.org/resources/licensing>) compiled to WebAssembly.
  KicTarce uses the unmodified npm package: its JavaScript loader and
  `occt-import-js.wasm` are emitted as separate files in the frontend build
  and loaded dynamically in a Web Worker only when a STEP model is opened, so
  they can be replaced with another compatible build. The license texts ship
  in `node_modules/occt-import-js/dist/` (`license.occt-import-js.txt`,
  `license.occt.txt`); source code is available from the repositories above.
- **Vite** — MIT License — <https://github.com/vitejs/vite>
- **TypeScript** — Apache License 2.0 — <https://github.com/microsoft/TypeScript>
- **Vitest** — MIT License — <https://github.com/vitest-dev/vitest>
- **svelte-check** — MIT License — <https://github.com/sveltejs/language-tools>
- **Playwright** — Apache License 2.0 — <https://github.com/microsoft/playwright>

## Backend

- **FastAPI** — MIT License — <https://github.com/fastapi/fastapi>
- **Uvicorn** — BSD 3-Clause License — <https://github.com/encode/uvicorn>
- **Pydantic** — MIT License — <https://github.com/pydantic/pydantic>
- **watchfiles** — MIT License — <https://github.com/samuelcolvin/watchfiles>
- **pytest** — MIT License — <https://github.com/pytest-dev/pytest>
- **httpx** — BSD 3-Clause License — <https://github.com/encode/httpx>

## References and standards

- KiCad file formats and documentation — <https://docs.kicad.org/>
- KiCad is a trademark of the KiCad project / KiCad Services Corporation.
  KicTarce is an independent viewer and is not affiliated with or endorsed by
  the KiCad project.

If you distribute binary builds or bundle dependencies, retain the license
texts shipped in each dependency package.
