<script lang="ts">
  import { onMount, onDestroy, tick, untrack } from 'svelte';
  import { app } from '../lib/state.svelte';
  import { paletteFor } from '../lib/theme';
  import { SceneViewport, type PaneKind, type ViewportState } from '../lib/render/SceneViewport';
  import { copyText } from '../lib/clipboard';
  import { fetchSchematicScene } from '../lib/api';
  import { downloadSchematicSheetsPdf, downloadVectorPdf, type PdfTheme } from '../lib/pdfExport';
  import PdfExportDialog from './PdfExportDialog.svelte';
  import type { HoverInfo, SheetInfo } from '../lib/types';
  import Icon from './Icon.svelte';

  let { kind }: { kind: PaneKind } = $props();

  let host: HTMLDivElement | undefined = $state();
  let viewport: SceneViewport | null = null;
  let initialized = $state(false);
  let zoomPct = $state(100);
  let copied = $state(false);
  let exportingPdf = $state(false);
  let pdfDialogOpen = $state(false);
  let pdfTheme = $state<PdfTheme>('dark');
  let destroyed = false;
  let lastRevealKey = '';

  // Throttled DOM readouts: zoom % ~10 Hz, hover status ~30 Hz.
  let zoomPctTimer: number | null = null;
  let pendingZoomPct = 100;
  let lastZoomPctPush = 0;
  let hoverTimer: number | null = null;
  let pendingHover: HoverInfo | null = null;
  let lastHoverPush = 0;

  function scheduleZoomPct(percent: number): void {
    pendingZoomPct = percent;
    const now = performance.now();
    const wait = 100 - (now - lastZoomPctPush);
    if (wait <= 0 && zoomPctTimer == null) {
      zoomPct = percent;
      lastZoomPctPush = now;
      return;
    }
    if (zoomPctTimer == null) {
      zoomPctTimer = window.setTimeout(() => {
        zoomPctTimer = null;
        zoomPct = pendingZoomPct;
        lastZoomPctPush = performance.now();
      }, Math.max(16, wait));
    }
  }

  function scheduleHoverPush(info: HoverInfo): void {
    pendingHover = info;
    const now = performance.now();
    const wait = 33 - (now - lastHoverPush);
    if (wait <= 0 && hoverTimer == null) {
      app.updateHover(info);
      lastHoverPush = now;
      return;
    }
    if (hoverTimer == null) {
      hoverTimer = window.setTimeout(() => {
        hoverTimer = null;
        if (destroyed) return;
        app.updateHover(pendingHover);
        lastHoverPush = performance.now();
      }, Math.max(8, wait));
    }
  }

  const scene = $derived(kind === 'schematic' ? app.schScene : app.pcbScene);
  const loading = $derived(kind === 'schematic' ? app.loadingSch : app.loadingPcb);
  const unavailable = $derived(kind === 'schematic' ? !app.project?.rootSch : !app.project?.board);

  function currentState(): ViewportState {
    const appearance = kind === 'pcb' ? app.pcbAppearance : null;
    const schAppearance = kind === 'schematic' ? app.schematicAppearance : null;
    return {
      theme: paletteFor(app.resolvedTheme),
      resolvedTheme: app.resolvedTheme,
      highlighted: app.highlighted.map((h) => ({ ...h })),
      selectedRef: app.selectedRef,
      selectedRefs: [...app.selectedRefs],
      selectedPin: app.selectedPin ? { ...app.selectedPin } : null,
      dimStrength: app.dimStrength,
      highlightFill: app.highlightFill,
      highlightColors: app.highlightColors,
      rulerActive: app.rulerMode,
      boxSelectActive: app.boxSelectMode,
      units: app.units,
      pcbAppearance: appearance
        ? {
            ...appearance,
            layerStates: { ...appearance.layerStates },
            objectOpacity: { ...appearance.objectOpacity },
            filters: { ...appearance.filters },
            collapsedGroups: { ...appearance.collapsedGroups },
          }
        : undefined,
      schematicAppearance: schAppearance
        ? { fieldVisibility: { ...schAppearance.fieldVisibility } }
        : undefined,
      meta: {
        projectTitle: app.project?.title || app.projectId,
        projectId: app.projectId,
        revision: app.project?.rev || app.project?.revision || '',
        sheetTotal: app.project?.sheets.length,
      },
    };
  }

  $effect(() => {
    // Track all state fields that affect canvas rendering.
    const snapshot = currentState();
    if (initialized && viewport) {
      viewport.applyState(snapshot);
    }
  });

  $effect(() => {
    // Only react to scene changes; read state untracked so selection/highlight
    // changes never rebuild the static base scene.
    const s = scene;
    if (!initialized || !viewport) return;
    untrack(() => {
      viewport?.setScene(s, currentState());
    });
  });

  $effect(() => {
    // Synchronized split view: reveal selected/highlighted objects in the other pane.
    if (!initialized || !viewport) return;
    if (!app.revealOther || app.viewMode !== 'split' || app.activePane === kind || !app.isPaneVisible(kind)) return;
    const hl = app.highlighted;
    const refs = [...app.selectedRefs];
    const pin = app.selectedPin ? { ...app.selectedPin } : null;
    const signature = JSON.stringify(hl.map((h) => [h.key, h.schId, h.pcbId])) + '|' + refs.join(',') + (pin ? `|${pin.ref}.${pin.number}` : '');
    if (signature === lastRevealKey) return;
    lastRevealKey = signature;
    const ids = new Set<number>();
    for (const h of hl) {
      const id = kind === 'schematic' ? h.schId : h.pcbId;
      if (id != null) ids.add(id);
    }
    if (pin) viewport.fitToPin(pin, ids);
    else if (ids.size) viewport.fitToNetIds(ids);
    else if (refs.length) viewport.fitToRefs(refs);
  });

  /** Panes stay mounted while hidden; global shortcuts only act on visible ones. */
  function paneShown(): boolean {
    return app.isPaneVisible(kind);
  }

  function handleFitAll() {
    if (!viewport || !paneShown()) return;
    if (app.viewMode === 'split' && app.activePane !== kind) return;
    viewport.fitScene();
  }

  function handleFitHighlight() {
    if (!viewport || !paneShown()) return;
    if (app.viewMode === 'split' && app.activePane !== kind) return;
    const ids = new Set<number>();
    for (const h of app.highlighted) {
      const id = kind === 'schematic' ? h.schId : h.pcbId;
      if (id != null) ids.add(id);
    }
    viewport.fitToNetIds(ids);
  }

  function handleRevealRef(e: Event) {
    const detail = (e as CustomEvent).detail as { ref?: string; refs?: string[] } | undefined;
    if (!viewport || !paneShown()) return;
    const refs = detail?.refs?.filter(Boolean) ?? [];
    if (refs.length > 1) viewport.fitToRefs(refs);
    else if (detail?.ref || refs[0]) viewport.fitToRef(detail?.ref || refs[0]);
  }

  function exportFilename(): string {
    const project = (app.projectId.split('/').pop() || 'project').replace(/[^A-Za-z0-9._-]+/g, '_');
    if (kind === 'schematic') {
      const sheet = app.schScene?.sheetName || app.schScene?.file || 'schematic';
      return `${project}-${sheet.replace(/[^A-Za-z0-9._-]+/g, '_')}.pdf`;
    }
    const board = (app.pcbScene?.file || 'pcb').replace(/\.kicad_pcb$/i, '').replace(/[^A-Za-z0-9._-]+/g, '_');
    return `${project}-${board}.pdf`;
  }

  function openPdfDialog() {
    if (!scene || exportingPdf) return;
    pdfTheme = app.resolvedTheme === 'light' ? 'light' : 'dark';
    pdfDialogOpen = true;
  }

  function orderedSchematicSheets(): SheetInfo[] {
    const sheets = app.project?.sheets ?? [];
    const byId = new Map(sheets.map((s) => [s.id, s]));
    const roots = sheets.filter((s) => !s.parent || !byId.has(s.parent));
    const out: SheetInfo[] = [];
    const seen = new Set<string>();
    const walk = (sheet: SheetInfo) => {
      if (seen.has(sheet.id)) return;
      seen.add(sheet.id);
      out.push(sheet);
      for (const childId of sheet.children ?? []) {
        const child = byId.get(childId);
        if (child) walk(child);
      }
    };
    for (const root of roots) walk(root);
    for (const sheet of sheets) walk(sheet);
    return out;
  }

  async function exportPdf(theme: PdfTheme, allSheets = false) {
    if (!viewport || !scene || exportingPdf) return;
    exportingPdf = true;
    try {
      const snapshot = currentState();
      const projectTitle = app.project?.title || app.projectId;
      const exportState = {
        highlighted: snapshot.highlighted,
        selectedRef: snapshot.selectedRef,
        selectedRefs: snapshot.selectedRefs,
        dimStrength: snapshot.dimStrength,
        pcbAppearance: snapshot.pcbAppearance,
        schematicAppearance: snapshot.schematicAppearance,
        meta: {
          projectTitle: app.project?.title || app.projectId,
          projectId: app.projectId,
          revision: app.project?.rev || app.project?.revision || '',
          sheetTotal: kind === 'schematic' ? app.project?.sheets.length : undefined,
        },
      };
      if (kind === 'schematic' && allSheets) {
        const sheets = orderedSchematicSheets();
        if (!sheets.length) throw new Error('No schematic sheets found');
        const scenes = await Promise.all(
          sheets.map((sheet) => fetchSchematicScene(app.projectId, sheet.id)),
        );
        const project = (app.projectId.split('/').pop() || 'project').replace(/[^A-Za-z0-9._-]+/g, '_');
        downloadSchematicSheetsPdf(
          scenes,
          exportState,
          theme,
          `${project}-schematic.pdf`,
          `KicTarce - ${projectTitle} - Schematic (${scenes.length} sheets)`,
        );
      } else {
        const part = kind === 'schematic' ? app.schScene?.sheetName || 'Schematic' : 'PCB';
        downloadVectorPdf(
          scene,
          exportState,
          theme,
          exportFilename(),
          `KicTarce - ${projectTitle} - ${part}`,
        );
      }
      pdfDialogOpen = false;
      app.showToast(allSheets ? `PDF exported (${app.project?.sheets.length ?? 0} sheets)` : 'PDF exported', 'info');
    } catch (err) {
      app.showToast(`PDF export failed: ${(err as Error).message}`, 'error');
    } finally {
      exportingPdf = false;
    }
  }

  async function copyLink() {
    try {
      app.syncUrl();
      const ok = await copyText(window.location.href);
      if (!ok) throw new Error('clipboard unavailable');
      copied = true;
      setTimeout(() => (copied = false), 1400);
      app.showToast('View link copied', 'info');
    } catch {
      app.showToast('Could not copy link', 'warn');
    }
  }

  onMount(async () => {
    if (!host) return;
    const vp = new SceneViewport(host, kind, {
      onActivate: () => app.setActivePane(kind),
      onClick: (hit, additive) => {
        if (kind === 'schematic') app.handleSchematicHit(hit, additive);
        else app.handlePcbHit(hit, additive);
      },
      onBoxSelect: (refs, additive) => app.selectBoxRefs(refs, additive),
      onHover: (hit, world, screen, scale) => {
        scheduleHoverPush({
          pane: kind,
          worldX: world.x,
          worldY: world.y,
          netName: hit?.netName ?? null,
          kind: hit?.kind,
          label: hit?.label,
          scale,
        });
      },
      onCamera: (_scale, percent) => {
        scheduleZoomPct(percent);
      },
    });
    viewport = vp;
    await vp.init();
    if (destroyed) return;
    initialized = true;
    await tick();
    // The component may have been destroyed while awaiting the tick; never
    // register window listeners after onDestroy has already run.
    if (destroyed) return;
    vp.applyState(currentState());
    vp.setScene(kind === 'schematic' ? app.schScene : app.pcbScene);
    window.addEventListener('kv-fit-all', handleFitAll);
    window.addEventListener('kv-fit-highlight', handleFitHighlight);
    window.addEventListener('kv-reveal-ref', handleRevealRef);
  });

  onDestroy(() => {
    destroyed = true;
    if (zoomPctTimer != null) clearTimeout(zoomPctTimer);
    if (hoverTimer != null) clearTimeout(hoverTimer);
    zoomPctTimer = null;
    hoverTimer = null;
    window.removeEventListener('kv-fit-all', handleFitAll);
    window.removeEventListener('kv-fit-highlight', handleFitHighlight);
    window.removeEventListener('kv-reveal-ref', handleRevealRef);
    viewport?.destroy();
    viewport = null;
  });

  const sheetInfo = $derived.by(() => {
    if (kind !== 'schematic' || !app.schScene) return null;
    const path = app.schScene.sheetPath?.length
      ? app.schScene.sheetPath.join(' / ')
      : app.schScene.sheetName || app.schScene.file || 'Schematic';
    return `${path} · p.${app.schScene.page}`;
  });

  const pcbInfo = $derived.by(() => {
    if (kind !== 'pcb' || !app.pcbScene) return null;
    return `${app.pcbScene.file} · ${app.pcbScene.layers.filter((l) => l.group === 'copper').length} Cu`;
  });

  const boardView = $derived(app.boardView);
</script>

<div class="canvas-pane">
  <div class="pane-chrome">
    <div class="pane-badge">
      <Icon name={kind === 'schematic' ? 'schematic' : 'pcb'} size={14} />
      <span>{kind === 'schematic' ? 'Schematic' : 'PCB'}</span>
      <span class="sub">{kind === 'schematic' ? sheetInfo || '' : pcbInfo || ''}</span>
    </div>
    <div class="pane-tools">
      {#if kind === 'pcb' && app.pcbScene}
        <button
          class:active={boardView !== 'top'}
          title="Flip board: Top ↔ Flip (Space)"
          onclick={() => app.flipBoardView()}
        >
          <Icon name="flip" size={13} />
          {boardView === 'top' ? 'Top' : boardView === 'bottom' ? 'Bottom' : 'Flip'}
        </button>
      {/if}
      <button
        class:active={app.boxSelectMode}
        title="Box select: drag to select components (B). Alt/Option-drag works without the tool; Shift adds to the selection; drag right-to-left to include touching parts"
        onclick={() => app.toggleBoxSelect()}
      >
        <Icon name="select" size={13} />
        Select
      </button>
      <button class:active={app.rulerMode} title="Ruler / measure distance (R)" onclick={() => app.toggleRuler()}>
        <Icon name="ruler" size={13} />
        Ruler
      </button>
      <button title="Fit to view (F)" onclick={() => (viewport ? viewport.fitScene() : null)}>
        <Icon name="fit" size={13} />
        Fit
      </button>
      <span class="zoom-readout">{zoomPct}%</span>
      <button
        title="Export this view as PDF"
        disabled={!scene || exportingPdf}
        onclick={openPdfDialog}
      >
        <Icon name="download" size={13} />
        PDF
      </button>
      <button title={copied ? 'Copied!' : 'Copy view link'} onclick={copyLink}>
        <Icon name={copied ? 'check' : 'copy'} size={13} />
      </button>
    </div>
  </div>

  <div class="canvas-host" bind:this={host} role="application" aria-label={kind === 'schematic' ? 'Schematic canvas' : 'PCB canvas'}></div>

  {#if unavailable && !loading}
    <div class="pane-overlay-state">
      <div class="state-card">
        <Icon name="info" size={17} />
        <span>{kind === 'schematic' ? 'No schematic found in this project.' : 'No board file found in this project.'}</span>
      </div>
    </div>
  {:else if !scene && loading}
    <div class="pane-overlay-state">
      <div class="state-card"><span class="spinner"></span><span>Loading {kind === 'schematic' ? 'schematic' : 'board'}…</span></div>
    </div>
  {:else if !scene && !loading && (app.loadingProject || app.projectsLoading)}
    <div class="pane-overlay-state">
      <div class="state-card"><span class="spinner"></span><span>Reading project…</span></div>
    </div>
  {:else if !scene && !loading}
    <div class="pane-overlay-state">
      <div class="state-card"><Icon name="info" size={17} /><span>No scene loaded.</span></div>
    </div>
  {/if}

  {#if pdfDialogOpen}
    <PdfExportDialog
      {kind}
      initialTheme={pdfTheme}
      busy={exportingPdf}
      sheetCount={kind === 'schematic' ? app.project?.sheets.length ?? 0 : 0}
      onExport={exportPdf}
      onClose={() => {
        if (!exportingPdf) pdfDialogOpen = false;
      }}
    />
  {/if}
</div>
