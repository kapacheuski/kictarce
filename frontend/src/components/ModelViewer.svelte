<script lang="ts">
  import { onMount, type Snippet } from 'svelte';
  import type { FootprintPreview } from '../lib/libraryTypes';
  import type { ResolvedTheme } from '../lib/theme';
  import type { LoadResult, ModelScene, PlacedModel } from '../lib/three/modelScene';

  let {
    models,
    footprint = null,
    resolvedTheme,
    title = '',
    header,
    hint = true,
  }: {
    models: PlacedModel[];
    /** When set, models are placed with their KiCad offset/rotate/scale over the footprint. */
    footprint?: FootprintPreview | null;
    resolvedTheme: ResolvedTheme;
    title?: string;
    /** Replaces the title at the left of the toolbar (window header). */
    header?: Snippet;
    hint?: boolean;
  } = $props();

  let host: HTMLDivElement | undefined = $state();
  let scene: ModelScene | null = $state(null);
  let loading = $state(false);
  let status = $state('');
  let errors = $state<string[]>([]);
  let initError = $state('');
  let abort: AbortController | null = null;

  const loadKey = $derived(
    JSON.stringify({
      m: models.map((m) => [m.url, m.offset, m.rotate, m.scale]),
      f: footprint ? `${footprint.libraryId ?? footprint.library}:${footprint.name}` : '',
    }),
  );

  onMount(() => {
    let disposed = false;
    import('../lib/three/modelScene')
      .then(({ ModelScene }) => {
        if (disposed || !host) return;
        try {
          scene = new ModelScene(host, resolvedTheme === 'dark');
        } catch (err) {
          initError = `3D view unavailable: ${(err as Error).message}`;
        }
      })
      .catch((err) => {
        initError = `Could not load the 3D viewer: ${(err as Error).message}`;
      });
    const onFit = () => scene?.fit();
    window.addEventListener('lib-fit', onFit);
    return () => {
      disposed = true;
      window.removeEventListener('lib-fit', onFit);
      abort?.abort();
      scene?.dispose();
      scene = null;
    };
  });

  $effect(() => {
    scene?.setTheme(resolvedTheme === 'dark');
  });

  $effect(() => {
    const s = scene;
    void loadKey;
    if (!s) return;
    abort?.abort();
    const ctrl = new AbortController();
    abort = ctrl;
    loading = true;
    status = '';
    errors = [];
    s.load(models, footprint, ctrl.signal)
      .then((res: LoadResult) => {
        if (ctrl.signal.aborted) return;
        errors = res.errors;
        status = res.loaded
          ? `${res.loaded} model${res.loaded === 1 ? '' : 's'} · ${res.triangles.toLocaleString()} triangles`
          : models.length
            ? 'No model could be loaded'
            : 'No 3D model';
      })
      .catch((err) => {
        if (!ctrl.signal.aborted) errors = [(err as Error).message];
      })
      .finally(() => {
        if (abort === ctrl) loading = false;
      });
  });
</script>

<div class="mv-shell">
  <div class="mv-toolbar">
    {#if header}
      {@render header()}
    {:else}
      <span class="mv-title">{title}</span>
      <span class="mv-spacer"></span>
    {/if}
    {#if status}<span class="mv-status" title={status}>{status}</span>{/if}
    <button class="mv-btn" onclick={() => scene?.topView()} title="Top view">Top</button>
    <button class="mv-btn" onclick={() => scene?.fit()} title="Fit to view (F)">Fit</button>
  </div>
  <div class="mv-canvas" bind:this={host}>
    {#if initError}
      <div class="mv-state error">{initError}</div>
    {:else if loading}
      <div class="mv-chip"><span class="mv-spinner"></span>Loading 3D model…</div>
    {/if}
    {#if errors.length}
      <div class="mv-errors">
        {#each errors as e, i (i)}<div>{e}</div>{/each}
      </div>
    {/if}
  </div>
  {#if hint}<div class="mv-hint">Drag to orbit · right-drag / Shift-drag to pan · wheel to zoom</div>{/if}
</div>

<style>
  .mv-shell {
    position: relative;
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .mv-toolbar {
    flex: 0 0 auto;
    min-height: 32px;
    display: flex;
    align-items: center;
    gap: 4px;
    padding: 3px 6px 3px 8px;
    min-width: 0;
    border-bottom: 1px solid var(--border);
    background: color-mix(in srgb, var(--panel) 80%, transparent);
  }
  .mv-title {
    font-family: var(--mono);
    font-size: 11px;
    font-weight: 600;
    color: var(--text);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .mv-spacer {
    flex: 1 1 auto;
  }
  .mv-status {
    font-family: var(--mono);
    font-size: 9.5px;
    color: var(--text-muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
    flex: 0 1 auto;
  }
  .mv-btn {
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
  .mv-btn:hover {
    color: var(--text);
    border-color: var(--border-strong);
  }
  .mv-canvas {
    position: relative;
    flex: 1 1 auto;
    min-height: 0;
    overflow: hidden;
  }
  .mv-state {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    font-size: 12px;
    color: var(--text-muted);
  }
  .mv-state.error {
    color: var(--amber);
  }
  .mv-chip {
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
  .mv-errors {
    position: absolute;
    left: 10px;
    right: 10px;
    bottom: 10px;
    padding: 6px 8px;
    border-radius: 6px;
    border: 1px solid rgba(255, 107, 116, 0.35);
    background: color-mix(in srgb, var(--panel) 92%, transparent);
    color: var(--red);
    font-size: 10.5px;
    overflow-wrap: anywhere;
  }
  .mv-spinner {
    width: 11px;
    height: 11px;
    border-radius: 50%;
    border: 1.5px solid var(--border);
    border-top-color: var(--accent);
    animation: mv-spin 0.8s linear infinite;
    display: inline-block;
  }
  @keyframes mv-spin {
    to {
      transform: rotate(360deg);
    }
  }
  .mv-hint {
    position: absolute;
    right: 10px;
    bottom: 8px;
    font-size: 9px;
    color: var(--text-muted);
    pointer-events: none;
  }
</style>
