<script lang="ts">
  import { app } from '../lib/state.svelte';
  import Icon from './Icon.svelte';

  const hlIds = $derived(new Set(app.highlighted.map((h) => h.schId).filter((id): id is number => id != null)));

  function displayName(id: string): string {
    const sheet = app.project?.sheets.find((s) => s.id === id);
    if (!sheet) return '';
    return sheet.root ? 'Root' : sheet.name;
  }

  function hasNet(sheet: { netIds?: number[] }): boolean {
    if (!hlIds.size || !sheet.netIds) return false;
    return sheet.netIds.some((id) => hlIds.has(id));
  }
</script>

<div class="panel-section">
  <div class="panel-section-header">
    <div class="panel-title">
      <Icon name="schematic" size={13} />
      Sheets
      <span class="count">{app.project?.sheets.length || 0}</span>
    </div>
    {#if app.loadingSch}
      <span class="spinner" style="width:11px;height:11px;border-width:1.5px"></span>
    {/if}
  </div>
  <div class="panel-body tight">
    {#if !app.project?.sheets?.length}
      <div class="empty-state">No sheets found</div>
    {:else}
      <div class="sheet-tree">
        {#each app.project.sheets as sheet (sheet.id)}
          <button
            class="sheet-row"
            class:active={sheet.id === app.sheetId}
            style={`padding-left: ${6 + (sheet.path?.length || 0) * 13}px`}
            onclick={() => app.loadSheet(sheet.id)}
            title={`${sheet.name} — ${sheet.file}`}
          >
            {#if sheet.path?.length}
              <span class="sheet-indent" style="color: var(--text-muted)">
                <Icon name="chevron" size={10} />
              </span>
            {/if}
            <span class="sheet-name">{displayName(sheet.id)}</span>
            {#if hasNet(sheet)}
              <span class="sheet-dot" title="Contains a highlighted net"></span>
            {/if}
            {#if sheet.id !== app.project.sheets[0]?.id}
              <span class="sheet-file">{sheet.file}</span>
            {/if}
            <span class="sheet-page">{sheet.page}</span>
          </button>
        {/each}
      </div>
    {/if}
  </div>
</div>
