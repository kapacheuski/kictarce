<script lang="ts">
  import { app } from '../lib/state.svelte';
  import Icon from './Icon.svelte';
  import type { SheetInfo } from '../lib/types';

  const hlIds = $derived(new Set(app.highlighted.map((h) => h.schId).filter((id): id is number => id != null)));

  let collapsed = $state<Record<string, boolean>>({});

  function displayName(id: string): string {
    const sheet = app.project?.sheets.find((s) => s.id === id);
    if (!sheet) return '';
    return sheet.root ? 'Root' : sheet.name;
  }

  function hasNet(sheet: { netIds?: number[] }): boolean {
    if (!hlIds.size || !sheet.netIds) return false;
    return sheet.netIds.some((id) => hlIds.has(id));
  }

  function toggleCollapsed(sheetId: string) {
    collapsed = { ...collapsed, [sheetId]: !collapsed[sheetId] };
  }

  type VisibleSheet = { sheet: SheetInfo; depth: number; hasChildren: boolean };

  const visibleSheets = $derived.by<VisibleSheet[]>(() => {
    const sheets = app.project?.sheets ?? [];
    const byId = new Map(sheets.map((s) => [s.id, s]));
    const roots = sheets.filter((s) => !s.parent || !byId.has(s.parent));
    const rows: VisibleSheet[] = [];
    const seen = new Set<string>();
    const walk = (sheet: SheetInfo, depth: number) => {
      if (seen.has(sheet.id)) return;
      seen.add(sheet.id);
      const children = (sheet.children ?? []).map((id) => byId.get(id)).filter((s): s is SheetInfo => !!s);
      rows.push({ sheet, depth, hasChildren: children.length > 0 });
      if (collapsed[sheet.id]) return;
      for (const child of children) walk(child, depth + 1);
    };
    for (const root of roots) walk(root, 0);
    return rows;
  });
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
        {#each visibleSheets as row (row.sheet.id)}
          <div
            class="sheet-row"
            class:active={row.sheet.id === app.sheetId}
            style={`padding-left: ${4 + row.depth * 13}px`}
          >
            {#if row.hasChildren}
              <button
                class="sheet-toggle"
                onclick={(e) => {
                  e.stopPropagation();
                  toggleCollapsed(row.sheet.id);
                }}
                title={collapsed[row.sheet.id] ? 'Expand sub-sheets' : 'Collapse sub-sheets'}
                aria-label={collapsed[row.sheet.id] ? 'Expand sub-sheets' : 'Collapse sub-sheets'}
                aria-expanded={!collapsed[row.sheet.id]}
              >
                <span class="sheet-chevron" class:open={!collapsed[row.sheet.id]}>
                  <Icon name="chevron" size={10} />
                </span>
              </button>
            {:else}
              <span class="sheet-toggle-spacer"></span>
            {/if}
            <button
              class="sheet-main"
              onclick={() => app.loadSheet(row.sheet.id)}
              title={`${row.sheet.name} — ${row.sheet.file}`}
            >
              <span class="sheet-name">{displayName(row.sheet.id)}</span>
              {#if hasNet(row.sheet)}
                <span class="sheet-dot" title="Contains a highlighted net"></span>
              {/if}
              {#if !row.sheet.root}
                <span class="sheet-file">{row.sheet.file}</span>
              {/if}
              <span class="sheet-page">{row.sheet.page}</span>
            </button>
          </div>
        {/each}
      </div>
    {/if}
  </div>
</div>
