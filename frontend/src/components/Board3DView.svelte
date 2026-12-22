<script lang="ts">
  import { onMount } from 'svelte';
  import { app } from '../lib/state.svelte';
  import { fetchBoardModels } from '../lib/api';
  import { modelFileUrl } from '../lib/libraryApi';
  import type { BoardLoadProgress, BoardScene } from '../lib/three/boardScene';

  let host: HTMLDivElement | undefined = $state();
  let scene: BoardScene | null = $state(null);
  let initError = $state('');
  let loadError = $state('');
  let progress = $state<BoardLoadProgress | null>(null);
  let resolving = $state(false);
  let showComponents = $state(true);
  let showSilk = $state(true);
  let missingOpen = $state(false);
  let exporting = $state('');
  let exportNote = $state('');

  async function exportStep() {
    const s = scene;
    if (!s || exporting) return;
    exportNote = '';
    exporting = 'Preparing STEP…';
    try {
      const { parseStepPart, writeStep } = await import('../lib/three/stepExport');
      const { board, instances, skipped } = s.stepExportInputs();
      const urls = [...new Set(instances.map((i) => i.url))];
      const parts = new Map<string, import('../lib/three/stepExport').ParsedStepPart>();
      const failed: string[] = [];
      let done = 0;
      const queue = [...urls];
      const worker = async () => {
        while (queue.length) {
          const url = queue.shift()!;
          try {
            const res = await fetch(url, { credentials: 'same-origin' });
            if (!res.ok) throw new Error(`${res.status}`);
            const text = new TextDecoder('latin1').decode(await res.arrayBuffer());
            parts.set(url, parseStepPart(text));
          } catch {
            failed.push(url);
          }
          done += 1;
          exporting = `Collecting parts ${done}/${urls.length}…`;
        }
      };
      await Promise.all([worker(), worker(), worker(), worker()]);
      exporting = 'Writing STEP…';
      await new Promise((r) => setTimeout(r, 0));
      const name = (app.pcbScene?.file || 'board').replace(/\.kicad_pcb$/i, '');
      const placed = instances.filter((i) => parts.has(i.key));
      const chunks = writeStep({ name, board, instances: placed, parts });
      const blob = new Blob(chunks, { type: 'model/step' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `${name}.step`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 10000);
      const left = skipped.length + (instances.length - placed.length);
      exportNote = `STEP: board + ${placed.length} parts` + (left ? ` · ${left} left out (VRML-only or unreadable)` : '');
    } catch (err) {
      exportNote = `STEP export failed: ${(err as Error).message}`;
    } finally {
      exporting = '';
    }
  }
  let abort: AbortController | null = null;

  const shown = $derived(app.isPaneVisible('3d'));

  onMount(() => {
    let disposed = false;
    import('../lib/three/boardScene')
      .then(({ BoardScene }) => {
        if (disposed || !host) return;
        try {
          const s = new BoardScene(host, app.resolvedTheme === 'dark');
          s.onPick = (ref, additive) => {
            if (ref && additive) app.toggleRefSelection(ref);
            else if (ref) app.selectFootprintByRef(ref);
            else if (!additive && app.selectedRefs.length) app.selectRefs([]);
          };
          scene = s;
        } catch (err) {
          initError = `3D view unavailable: ${(err as Error).message}`;
        }
      })
      .catch((err) => {
        initError = `Could not load the 3D viewer: ${(err as Error).message}`;
      });
    const onFit = () => {
      if (app.viewMode === '3d') scene?.fit();
    };
    window.addEventListener('kv-fit-all', onFit);
    return () => {
      disposed = true;
      window.removeEventListener('kv-fit-all', onFit);
      abort?.abort();
      scene?.dispose();
      scene = null;
    };
  });

  $effect(() => {
    scene?.setTheme(app.resolvedTheme === 'dark');
  });

  $effect(() => {
    scene?.setToggles({ components: showComponents, silkscreen: showSilk });
  });

  // (Re)build when the board changes.
  $effect(() => {
    const s = scene;
    const pcb = app.pcbScene;
    const projectId = app.projectId;
    if (!s || !pcb) return;
    abort?.abort();
    const ctrl = new AbortController();
    abort = ctrl;
    loadError = '';
    progress = null;
    missingOpen = false;
    try {
      s.buildBoard(pcb);
    } catch (err) {
      loadError = `Board outline: ${(err as Error).message}`;
    }
    s.fit();
    resolving = true;
    fetchBoardModels(projectId, ctrl.signal)
      .then((res) => {
        if (ctrl.signal.aborted) return;
        resolving = false;
        return s.loadModels(pcb, res.models, modelFileUrl, (p) => {
          if (!ctrl.signal.aborted) progress = p;
        }, ctrl.signal);
      })
      .then(() => {
        if (!ctrl.signal.aborted) s.highlight(app.selectedRefs);
      })
      .catch((err) => {
        if (ctrl.signal.aborted) return;
        resolving = false;
        loadError = `3D models: ${(err as Error).message}`;
      });
  });

  $effect(() => {
    const refs = app.selectedRefs;
    void progress?.placed;
    scene?.highlight(refs);
  });

  // Canvas size is 0 while hidden; refit the first time the view is shown.
  let fittedVisible = false;
  $effect(() => {
    if (shown && scene && !fittedVisible) {
      fittedVisible = true;
      requestAnimationFrame(() => scene?.fit());
    }
  });

  const status = $derived.by(() => {
    if (!app.pcbScene) return '';
    if (resolving) return 'Resolving 3D models…';
    if (!progress) return '';
    const base = `${progress.placed}/${progress.total} models`;
    const tri = progress.triangles ? ` · ${progress.triangles.toLocaleString()} triangles` : '';
    return progress.done ? `${base}${tri}` : `Loading ${base}…`;
  });

  const missingGroups = $derived.by(() => {
    const groups = new Map<string, { path: string; reason: string; refs: string[] }>();
    for (const m of progress?.missing ?? []) {
      const key = `${m.path}\u0000${m.reason}`;
      const g = groups.get(key) ?? { path: m.path, reason: m.reason, refs: [] };
      g.refs.push(m.ref);
      groups.set(key, g);
    }
    return [...groups.values()].sort((a, b) => b.refs.length - a.refs.length);
  });

  const noModelCount = $derived(app.pcbScene ? app.pcbScene.footprints.filter((f) => !(f.models || []).some((m) => !m.hide)).length : 0);
</script>

<div class="b3-shell">
  <div class="b3-toolbar">
    <span class="b3-title">{app.pcbScene?.file || '3D view'}</span>
    <span class="b3-spacer"></span>
    {#if status}<span class="b3-status" title={status}>{status}</span>{/if}
    {#if progress && progress.missing.length}
      <button class="b3-btn warn" class:active={missingOpen} onclick={() => (missingOpen = !missingOpen)} title="Models that could not be shown">
        {progress.missing.length} missing
      </button>
    {/if}
    <span class="b3-sep"></span>
    <button class="b3-btn" class:active={showComponents} onclick={() => (showComponents = !showComponents)} title="Show component models">Parts</button>
    <button class="b3-btn" class:active={showSilk} onclick={() => (showSilk = !showSilk)} title="Show silkscreen">Silk</button>
    <span class="b3-sep"></span>
    <button class="b3-btn" onclick={() => scene?.topView()} title="Top view">Top</button>
    <button class="b3-btn" onclick={() => scene?.bottomView()} title="Bottom view">Bottom</button>
    <button class="b3-btn" onclick={() => scene?.fit()} title="Fit to view (F)">Fit</button>
    <span class="b3-sep"></span>
    <button
      class="b3-btn"
      onclick={exportStep}
      disabled={!scene || !app.pcbScene || !!exporting || !progress?.done}
      title={progress?.done ? 'Download the board and its STEP part models as one STEP assembly' : 'Available when all models have loaded'}
    >{exporting ? 'Exporting…' : 'STEP'}</button>
  </div>
  <div class="b3-canvas" bind:this={host}>
    {#if initError}
      <div class="b3-state error">{initError}</div>
    {:else if !app.pcbScene}
      <div class="b3-state">{app.loadingPcb || app.loadingProject ? 'Loading board…' : 'This project has no board'}</div>
    {/if}
    {#if (resolving || (progress && !progress.done)) && !initError}
      <div class="b3-chip"><span class="b3-spinner"></span>{status || 'Loading…'}</div>
    {/if}
    {#if exporting}
      <div class="b3-chip"><span class="b3-spinner"></span>{exporting}</div>
    {/if}
    {#if loadError}
      <div class="b3-errors">{loadError}</div>
    {/if}
    {#if exportNote && !exporting}
      <button class="b3-note" onclick={() => (exportNote = '')} title="Dismiss">{exportNote}</button>
    {/if}
    {#if missingOpen && progress}
      <div class="b3-missing">
        <div class="b3-missing-head">
          <strong>Models not shown</strong>
          <button class="b3-close" onclick={() => (missingOpen = false)} aria-label="Close">×</button>
        </div>
        {#each missingGroups as g (g.path + g.reason)}
          <div class="b3-missing-row">
            <div class="b3-missing-path" title={g.path}>{g.path}</div>
            <div class="b3-missing-meta">
              <span class="b3-reason">{g.reason}</span>
              <span class="b3-refs">
                {#each g.refs.slice(0, 12) as r, i (i)}<button class="b3-ref" onclick={() => app.selectFootprintByRef(r)}>{r}</button>{/each}{#if g.refs.length > 12}<span> +{g.refs.length - 12}</span>{/if}
              </span>
            </div>
          </div>
        {/each}
        {#if noModelCount}
          <div class="b3-missing-note">{noModelCount} footprint{noModelCount === 1 ? '' : 's'} have no 3D model assigned.</div>
        {/if}
      </div>
    {/if}
    <div class="b3-hint">Drag to orbit · right-drag / two fingers to pan · wheel / pinch to zoom · click a part to select · Shift-click to add</div>
  </div>
</div>

<style>
  .b3-shell {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    min-height: 0;
    background: var(--bg);
  }
  .b3-toolbar {
    flex: 0 0 auto;
    min-height: 32px;
    display: flex;
    align-items: center;
    gap: 4px;
    padding: 3px 8px;
    min-width: 0;
    border-bottom: 1px solid var(--border);
    background: color-mix(in srgb, var(--panel) 80%, transparent);
    overflow-x: auto;
    scrollbar-width: none;
  }
  .b3-title {
    font-family: var(--mono);
    font-size: 11px;
    font-weight: 600;
    color: var(--text);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 40px;
  }
  .b3-spacer {
    flex: 1 1 auto;
  }
  .b3-sep {
    flex: 0 0 1px;
    align-self: stretch;
    margin: 4px 2px;
    background: var(--border);
  }
  .b3-status {
    font-family: var(--mono);
    font-size: 9.5px;
    color: var(--text-muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
    flex: 0 1 auto;
  }
  .b3-btn {
    flex: 0 0 auto;
    height: 22px;
    padding: 0 8px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: var(--panel-2);
    color: var(--text-dim);
    font-size: 10.5px;
    font-weight: 600;
  }
  .b3-btn:hover {
    color: var(--text);
    border-color: var(--border-strong);
  }
  .b3-btn.active {
    color: var(--text);
    border-color: var(--accent);
  }
  .b3-btn.warn {
    color: var(--amber);
  }
  .b3-canvas {
    position: relative;
    flex: 1 1 auto;
    min-height: 0;
    overflow: hidden;
  }
  .b3-state {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    font-size: 12px;
    color: var(--text-muted);
    pointer-events: none;
  }
  .b3-state.error {
    color: var(--amber);
  }
  .b3-chip {
    position: absolute;
    top: 10px;
    left: 10px;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 8px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: color-mix(in srgb, var(--panel) 90%, transparent);
    color: var(--text-dim);
    font-size: 10px;
    pointer-events: none;
  }
  .b3-errors {
    position: absolute;
    left: 10px;
    right: 10px;
    bottom: 26px;
    padding: 6px 8px;
    border-radius: 6px;
    border: 1px solid rgba(255, 107, 116, 0.35);
    background: color-mix(in srgb, var(--panel) 92%, transparent);
    color: var(--red);
    font-size: 10.5px;
  }
  .b3-btn:disabled {
    opacity: 0.5;
  }
  .b3-note {
    position: absolute;
    left: 10px;
    top: 10px;
    padding: 4px 8px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: color-mix(in srgb, var(--panel) 92%, transparent);
    color: var(--text-dim);
    font-size: 10px;
  }
  .b3-missing {
    position: absolute;
    top: 8px;
    right: 8px;
    width: min(440px, calc(100% - 16px));
    max-height: calc(100% - 40px);
    overflow: auto;
    padding: 8px 10px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: color-mix(in srgb, var(--panel) 96%, transparent);
    font-size: 10.5px;
    color: var(--text-dim);
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.25);
  }
  .b3-missing-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 6px;
    color: var(--text);
  }
  .b3-close {
    border: none;
    background: none;
    color: var(--text-muted);
    font-size: 15px;
    line-height: 1;
  }
  .b3-missing-row {
    padding: 5px 0;
    border-top: 1px solid var(--border);
  }
  .b3-missing-path {
    font-family: var(--mono);
    font-size: 10px;
    color: var(--text);
    overflow-wrap: anywhere;
  }
  .b3-missing-meta {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    margin-top: 2px;
  }
  .b3-reason {
    color: var(--amber);
  }
  .b3-refs {
    display: inline-flex;
    flex-wrap: wrap;
    gap: 3px;
  }
  .b3-ref {
    border: 1px solid var(--border);
    background: var(--panel-2);
    color: var(--text-dim);
    border-radius: 4px;
    padding: 0 4px;
    font-family: var(--mono);
    font-size: 9.5px;
  }
  .b3-ref:hover {
    color: var(--text);
  }
  .b3-missing-note {
    padding-top: 6px;
    border-top: 1px solid var(--border);
    color: var(--text-muted);
  }
  .b3-spinner {
    width: 11px;
    height: 11px;
    border-radius: 50%;
    border: 1.5px solid var(--border);
    border-top-color: var(--accent);
    animation: b3-spin 0.8s linear infinite;
    display: inline-block;
  }
  @keyframes b3-spin {
    to {
      transform: rotate(360deg);
    }
  }
  .b3-hint {
    position: absolute;
    right: 10px;
    bottom: 6px;
    font-size: 9px;
    color: var(--text-muted);
    pointer-events: none;
    text-align: right;
  }
  @media (max-width: 700px) {
    .b3-hint {
      display: none;
    }
  }
</style>
