<script lang="ts">
  import { onMount } from 'svelte';
  import { app } from '../lib/state.svelte';

  onMount(() => {
    app.loadStackup();
  });

  const layers = $derived(app.stackup?.layers ?? []);
  const total = $derived.by(() => {
    let sum = 0;
    for (const l of layers) {
      const t = Number(l.thickness);
      if (!Number.isNaN(t)) sum += t;
    }
    return sum;
  });
</script>

<div class="right-panel-body stackup-wrap">
  {#if app.loadingStackup && !app.stackup}
    <div class="empty-state"><span class="spinner" style="margin: 0 auto 8px"></span>Loading stackup…</div>
  {:else if !app.stackup || !layers.length}
    <div class="empty-state"><strong>No stackup data</strong>This board does not define a layer stackup.</div>
  {:else}
    <div class="stackup-summary">
      <span class="badge accent">{app.stackup.copperLayers} copper layers</span>
      {#if total > 0}
        <span class="badge">{total.toFixed(2)} mm</span>
      {/if}
      <span class="badge">{app.stackup.netCount} nets</span>
      <span class="badge">{app.stackup.footprintCount} footprints</span>
    </div>
    <div class="stackup-diagram">
      {#each [...layers].reverse() as layer (layer.name + layer.type)}
        {@const isCopper = (layer.type || '').toLowerCase().includes('copper')}
        <div class="stack-layer" class:copper={isCopper} class:dielectric={!isCopper}>
          <span class="lname">{layer.name}</span>
          {#if layer.type}
            <span class="lmeta">{layer.type}</span>
          {/if}
          {#if layer.material}
            <span class="badge" style="font-size:9px;">{layer.material}</span>
          {/if}
          {#if layer.thickness}
            <span class="lmeta">{layer.thickness} mm</span>
          {/if}
          {#if layer.color}
            <span class="lmeta">{layer.color}</span>
          {/if}
        </div>
      {/each}
    </div>
    <div class="stackup-note">
      Cross-section order is from bottom to top. Copper thickness, dielectric materials, prepreg/core types and finish are read from the KiCad board setup. Use the PCB layers panel to show or hide individual layers.
    </div>
  {/if}
</div>
