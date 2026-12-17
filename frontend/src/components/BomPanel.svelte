<script lang="ts">
  import { onMount } from 'svelte';
  import { app } from '../lib/state.svelte';
  import Icon from './Icon.svelte';

  onMount(() => {
    app.loadBom();
  });

  const rows = $derived.by(() => {
    const q = app.bomFilter.trim().toLowerCase();
    const list = app.bom?.rows ?? [];
    return list.filter((r) => {
      if (app.bomDnpOnly && !r.dnp) return false;
      if (!q) return true;
      return [r.reference, r.layer, r.value, r.footprint, r.mpn, r.manufacturer, r.description]
        .join(' ')
        .toLowerCase()
        .includes(q);
    });
  });

  function exportCsv() {
    const list = rows;
    const header = ['Reference', 'Layer', 'Value', 'Footprint', 'Manufacturer', 'MPN', 'DNP', 'InBOM'];
    const escape = (v: unknown) => {
      const s = String(v ?? '');
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const lines = [header.join(',')];
    for (const r of list) {
      lines.push(
        [r.reference, r.layer || '', r.value, r.footprint, r.manufacturer, r.mpn, r.dnp ? 'DNP' : '', r.inBom ? 'yes' : 'no']
          .map(escape)
          .join(','),
      );
    }
    const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${app.projectId.replace(/\//g, '_')}-bom.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }
</script>

<div class="bom-toolbar">
  <div class="search-field">
    <span class="search-icon"><Icon name="search" size={13} /></span>
    <input type="text" placeholder="Filter BOM…" bind:value={app.bomFilter} />
  </div>
  <label class="check-row" title="Show only do-not-populate parts">
    <input type="checkbox" bind:checked={app.bomDnpOnly} /> DNP
  </label>
  <button class="mini-btn" onclick={exportCsv} title="Export filtered BOM as CSV">
    <Icon name="download" size={12} />
  </button>
</div>

<div class="bom-table-wrap">
  {#if app.loadingBom && !app.bom}
    <div class="empty-state"><span class="spinner" style="margin: 0 auto 8px"></span>Loading BOM…</div>
  {:else if !rows.length}
    <div class="empty-state"><strong>No BOM rows</strong>No components match the filter.</div>
  {:else}
    <table class="bom-table">
      <thead>
        <tr>
          <th>Ref</th>
          <th>Layer</th>
          <th>Value</th>
          <th>Footprint</th>
          <th>MPN / Mfr</th>
        </tr>
      </thead>
      <tbody>
        {#each rows as row (row.reference)}
          <tr
            class:selected={app.selectedRef === row.reference}
            onclick={() => {
              app.selectFootprintByRef(row.reference);
              window.dispatchEvent(new CustomEvent('kv-reveal-ref', { detail: { ref: row.reference } }));
            }}
            title={row.description || row.footprint}
          >
            <td>
              <span class="bom-ref">{row.reference}</span>
              {#if row.dnp}<span class="bom-dnp">DNP</span>{/if}
            </td>
            <td>
              {#if row.layer}
                <span class="badge" style="font-size: 9px; white-space: nowrap;">{row.layer}</span>
              {:else}
                <span class="bom-mono">—</span>
              {/if}
            </td>
            <td><span class="bom-value">{row.value}</span></td>
            <td><span class="bom-mono">{row.footprint || '—'}</span></td>
            <td>
              <span class="bom-mono">{row.mpn || '—'}{#if row.manufacturer} · {row.manufacturer}{/if}</span>
              {#if row.hasFootprint === false}
                <div class="bom-mono" style="color: var(--amber)">no PCB footprint</div>
              {/if}
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
  {/if}
</div>
<div style="padding: 6px 10px; border-top: 1px solid var(--border); font-size: 10.5px; color: var(--text-muted); display:flex; justify-content:space-between;">
  <span>{rows.length} of {app.bom?.count ?? 0} components</span>
  <span>Click a row to cross-probe</span>
</div>
