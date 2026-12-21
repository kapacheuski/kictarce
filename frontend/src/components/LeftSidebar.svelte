<script lang="ts">
  import { app } from '../lib/state.svelte';
  import SheetsPanel from './SheetsPanel.svelte';
  import SchematicPanel from './SchematicPanel.svelte';
  import LayersPanel from './LayersPanel.svelte';

  // Prefer counts from the loaded PCB scene; the summary only carries them
  // when the backend already had the board scene cached.
  const boardStats = $derived.by(() => {
    const pcb = app.pcbScene;
    if (pcb) {
      return {
        layers: pcb.layers.length,
        footprints: pcb.footprints.length,
        tracks: pcb.tracks.length + pcb.arcs.length,
        nets: pcb.nets.length,
      };
    }
    return app.project?.boardStats ?? null;
  });
</script>

<aside
  class="sidebar left"
  class:collapsed={!app.sidebarLeft}
  style={`width: ${app.leftWidth}px; flex-basis: ${app.leftWidth}px;`}
>
  <div class="sidebar-scroll">
    {#if app.project}
      <SheetsPanel />
      <SchematicPanel />
      <LayersPanel />
      {#if boardStats}
        <div class="panel-section">
          <div class="panel-section-header">
            <div class="panel-title">Board facts</div>
          </div>
          <div class="panel-body">
            <div class="stat-grid">
              <div class="stat-card">
                <div class="num">{boardStats.layers}</div>
                <div class="lbl">Layers</div>
              </div>
              <div class="stat-card">
                <div class="num">{boardStats.footprints}</div>
                <div class="lbl">Footprints</div>
              </div>
              <div class="stat-card">
                <div class="num">{boardStats.tracks}</div>
                <div class="lbl">Tracks</div>
              </div>
              <div class="stat-card">
                <div class="num">{boardStats.nets}</div>
                <div class="lbl">Board nets</div>
              </div>
            </div>
          </div>
        </div>
      {/if}
    {:else}
      <div class="empty-state" style="margin-top: 30px;">
        <div class="empty-icon">⌘</div>
        <strong>No project selected</strong>
        Choose a KiCad project from the top bar to begin.
      </div>
    {/if}
  </div>
</aside>
