<script lang="ts">
  import { app } from '../lib/state.svelte';

  function fmtCoord(value: number): string {
    if (app.units === 'mil') return `${(value / 0.0254).toFixed(1)} mil`;
    return `${value.toFixed(2)} mm`;
  }

  const lastUpdateText = $derived.by(() => {
    if (!app.lastUpdate) return '';
    return app.lastUpdate.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  });

  const statusText = $derived.by(() => {
    if (app.saving) return 'Updating from disk…';
    if (app.liveStatus === 'connected') return 'Live updates on';
    if (app.liveStatus === 'reconnecting') return 'Live updates reconnecting…';
    if (app.liveStatus === 'connecting') return 'Connecting…';
    return 'Offline';
  });
</script>

<footer class="statusbar">
  <div class="status-item">
    <span class="status-dot {app.liveStatus}" class:reconnecting={app.saving}></span>
    <span>{statusText}</span>
    {#if lastUpdateText}
      <span class="sep">·</span>
      <span class="mono" style="font-family: var(--mono)">synced {lastUpdateText}</span>
    {/if}
  </div>
  <div class="status-item grow mono">
    {#if app.hover}
      <span style="text-transform: uppercase; color: var(--accent-strong); font-weight: 700; font-size: 9.5px">
        {app.hover.pane === 'schematic' ? 'SCH' : 'PCB'}
      </span>
      <span class="coord">X {fmtCoord(app.hover.worldX)}</span>
      <span class="sep">·</span>
      <span class="coord">Y {fmtCoord(app.hover.worldY)}</span>
      {#if app.hover.netName}
        <span class="sep">·</span>
        <span style="color: var(--text)">net {app.hover.netName}</span>
      {:else if app.hover.label}
        <span class="sep">·</span>
        <span>{app.hover.label}</span>
      {/if}
    {:else}
      <span style="color: var(--text-muted)">Move over the canvas to inspect coordinates and nets</span>
    {/if}
  </div>
  <div class="status-item">
    {#if app.selectedRefs.length}
      <span
        class="status-pill active"
        title={app.selectedRefs.length > 1 ? `Selected (${app.selectedRefs.length}): ${app.selectedRefs.join(', ')}` : 'Selected reference'}
      >
        {#if app.selectedRefs.length > 1}
          {app.selectedRefs[0]} +{app.selectedRefs.length - 1}
        {:else}
          {app.selectedRefs[0]}
        {/if}
      </span>
    {/if}
    {#if app.highlighted.length}
      <span class="status-pill" title="Highlighted nets">
        {app.highlighted.length} net{app.highlighted.length === 1 ? '' : 's'} highlighted
      </span>
    {/if}
    {#if app.linkMap?.status === 'mismatch' && app.pcbScene && app.schScene}
      <button
        class="status-pill"
        style="color: var(--amber); border-color: rgba(241,184,91,.35);"
        title={`${app.linkMap.mismatch.join('\n')}\nClick to review mismatch report`}
        onclick={() => app.openMismatchReport()}
      >
        mismatch
      </button>
    {/if}
    <div class="segmented" role="group" aria-label="Units" style="height: 20px;">
      <button class:active={app.units === 'mm'} style="height:16px; padding:0 5px;" onclick={() => app.setUnits('mm')}>mm</button>
      <button class:active={app.units === 'mil'} style="height:16px; padding:0 5px;" onclick={() => app.setUnits('mil')}>mil</button>
    </div>
  </div>
</footer>
