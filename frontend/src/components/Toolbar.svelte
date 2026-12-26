<script lang="ts">
  import { app } from '../lib/state.svelte';
  import Icon from './Icon.svelte';

  const currentSheet = $derived(app.project?.sheets.find((s) => s.id === app.sheetId));
  const mismatchTitle = $derived(app.linkMap?.mismatch?.join(' · ') || '');
  const matchedCount = $derived(
    app.linkMap ? Object.values(app.linkMap.nets).filter((n) => n.schematicNetId != null && n.pcbNetId != null).length : 0,
  );
</script>

<div class="toolbar">
  <div class="toolbar-group">
    <div class="breadcrumb">
      <strong>{app.project?.title || app.projectId || 'No project'}</strong>
      {#if app.viewMode !== 'pcb' && app.viewMode !== '3d' && currentSheet}
        <span>›</span>
        <span class="breadcrumb-chip">p.{currentSheet.page}</span>
        <span>{currentSheet.name}</span>
      {:else if (app.viewMode === 'pcb' || app.viewMode === '3d') && app.pcbScene}
        <span>›</span>
        <span class="breadcrumb-chip">{app.pcbScene.file}</span>
      {/if}
    </div>
    {#if app.viewMode === 'split' && app.pcbScene}
      <span class="toolbar-divider"></span>
      <button
        class="mini-btn"
        class:active={app.revealOther}
        title="Pan the other pane to selected net/component when needed"
        onclick={() => (app.revealOther = !app.revealOther)}
      >
        <Icon name="target" size={12} />
        Reveal other pane
      </button>
      <button
        class="mini-btn"
        title="Toggle split orientation"
        onclick={() => app.setSplitOrientation(app.splitOrientation === 'vertical' ? 'horizontal' : 'vertical')}
      >
        <Icon name={app.splitOrientation === 'vertical' ? 'split' : 'panels'} size={12} />
        {app.splitOrientation === 'vertical' ? 'Side by side' : 'Stacked'}
      </button>
    {/if}
  </div>

  <span class="toolbar-divider"></span>

  <div class="highlight-bar">
    {#if app.highlighted.length}
      <span class="highlight-label">Highlighted</span>
      {#each app.highlighted as h (h.key)}
        <span
          class="net-chip"
          style={`border-color: ${h.hex}66; background: ${h.hex}14;`}
          title={h.key}
        >
          <span class="dot" style={`background: ${h.hex}; box-shadow: 0 0 6px ${h.hex}88;`}></span>
          <span class="name">{h.name}</span>
          <button class="remove" title="Remove highlight" onclick={() => app.removeHighlight(h.key)}>×</button>
        </span>
      {/each}
      <button class="mini-btn" title="Fit highlighted nets" onclick={() => app.fitHighlight()}>
        <Icon name="fit" size={12} /> Fit
      </button>
      <button class="mini-btn" title="Clear highlight (Esc)" onclick={() => app.clearHighlights()}>
        <Icon name="close" size={12} /> Clear
      </button>
    {:else}
      <span class="panel-note">
        <Icon name="info" size={12} />
        Click a net or component to probe · Shift-click to add · Alt-drag to box-select
      </span>
    {/if}
    <button
      class="mini-btn"
      class:active={app.boxSelectMode}
      title="Box select: drag to select components (B). Alt/Option-drag works without the tool"
      onclick={() => app.toggleBoxSelect()}
    >
      <Icon name="select" size={12} /> Select
    </button>
    <button
      class="mini-btn"
      class:active={app.rulerMode}
      title="Ruler / measure distance (R)"
      onclick={() => app.toggleRuler()}
    >
      <Icon name="ruler" size={12} /> Ruler
    </button>
    <span class="highlight-label" style="margin-left: auto;">Probe</span>
    <div class="segmented" role="group" aria-label="Probe mode" title="Click probe type: Net highlights a net; Component selects and highlights a component (P)">
      <button class:active={app.probeMode === 'net'} onclick={() => app.setProbeMode('net')}>Net</button>
      <button class:active={app.probeMode === 'component'} onclick={() => app.setProbeMode('component')}>Component</button>
    </div>
    <label class="dim-control" title="Dimming of non-highlighted objects when a net is highlighted">
      <span>Dim</span>
      <input
        type="range"
        min="0"
        max="90"
        step="1"
        value={Math.round(app.dimStrength * 100)}
        oninput={(e) => app.setDimStrength(Number((e.currentTarget as HTMLInputElement).value) / 100)}
      />
      <span class="dim-val">{Math.round(app.dimStrength * 100)}%</span>
    </label>
    <label class="dim-control" title="Strength of the copper areas of a highlighted net, all layers together. 0 = only the outline">
      <span>Fill</span>
      <input type="range" min="0" max="100" step="5" data-testid="highlight-fill" value={Math.round(app.highlightFill * 100)} oninput={(e) => app.setHighlightFill(Number((e.currentTarget as HTMLInputElement).value) / 100)} />
      <span class="dim-val">{Math.round(app.highlightFill * 100)}%</span>
    </label>
    <div class="segmented" role="group" aria-label="Colours of a highlighted net" title="Colours of a highlighted net. Layer shows on which layer its copper lies; Net uses one colour for the net">
      <button class:active={app.highlightColors === 'layer'} onclick={() => app.setHighlightColors('layer')}>Layer</button>
      <button class:active={app.highlightColors === 'net'} onclick={() => app.setHighlightColors('net')}>Net</button>
    </div>
    {#if app.linkMap?.status === 'mismatch' && app.pcbScene && app.schScene}
      <button
        class="mini-btn"
        style="color: var(--amber); border-color: rgba(241,184,91,.32);"
        title={`${mismatchTitle}\nClick to review mismatch report`}
        onclick={() => app.openMismatchReport()}
      >
        <Icon name="warning" size={12} />
        {matchedCount} matched · schematic/PCB mismatch
      </button>
    {/if}
  </div>
</div>
