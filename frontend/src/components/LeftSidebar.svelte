<script lang="ts">
  import { app } from '../lib/state.svelte';
  import SheetsPanel from './SheetsPanel.svelte';
  import SchematicPanel from './SchematicPanel.svelte';
  import LayersPanel from './LayersPanel.svelte';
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
      {#if app.project.boardStats}
        <div class="panel-section">
          <div class="panel-section-header">
            <div class="panel-title">Board facts</div>
          </div>
          <div class="panel-body">
            <div class="stat-grid">
              <div class="stat-card">
                <div class="num">{app.project.boardStats.layers}</div>
                <div class="lbl">Layers</div>
              </div>
              <div class="stat-card">
                <div class="num">{app.project.boardStats.footprints}</div>
                <div class="lbl">Footprints</div>
              </div>
              <div class="stat-card">
                <div class="num">{app.project.boardStats.tracks}</div>
                <div class="lbl">Tracks</div>
              </div>
              <div class="stat-card">
                <div class="num">{app.project.boardStats.nets}</div>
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
