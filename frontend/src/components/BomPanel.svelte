<script lang="ts">
  import { onMount } from 'svelte';
  import { app } from '../lib/state.svelte';
  import type { BomRow } from '../lib/types';
  import Icon from './Icon.svelte';

  onMount(() => {
    app.loadBom();
  });

  interface BomGroup {
    key: string;
    label: string;
    partField: string;
    mpn: string;
    value: string;
    footprint: string;
    manufacturer: string;
    rows: BomRow[];
  }

  const PREFERRED_PART_FIELDS = [
    'MPN',
    'PartNumber',
    'ManufacturerPN',
    'Manufacturer_Part_Number',
    'SupplyerPartNumber',
    'SNAPEDA_PN',
    'DigiKey_Part_Number',
    'Mouser Part Number',
    'MP',
    'Value',
    'Footprint',
  ];

  let expandedGroups = $state<Record<string, boolean>>({});

  const rows = $derived.by(() => {
    const q = app.bomFilter.trim().toLowerCase();
    const list = app.bom?.rows ?? [];
    return list.filter((r) => {
      if (app.bomDnpOnly && !r.dnp) return false;
      if (!q) return true;
      return [
        r.reference,
        r.layer,
        r.value,
        r.footprint,
        r.mpn,
        r.manufacturer,
        r.description,
        Object.values(r.properties ?? {}).join(' '),
      ]
        .join(' ')
        .toLowerCase()
        .includes(q);
    });
  });

  const availableFields = $derived.by(() => {
    const set = new Set<string>();
    for (const row of app.bom?.rows ?? []) {
      for (const [key, value] of Object.entries(row.properties ?? {})) {
        if (String(value ?? '').trim()) set.add(key);
      }
    }
    const preferred = (field: string) => {
      const idx = PREFERRED_PART_FIELDS.indexOf(field);
      return idx === -1 ? PREFERRED_PART_FIELDS.length : idx;
    };
    return [...set].sort((a, b) => preferred(a) - preferred(b) || a.localeCompare(b));
  });

  const autoPartFields = $derived.by(() => {
    const present = availableFields.filter((f) => PREFERRED_PART_FIELDS.includes(f) && f !== 'Value' && f !== 'Footprint');
    if (present.length) return present;
    return ['Value', 'Footprint'].filter((f) => availableFields.includes(f));
  });

  const activePartFields = $derived.by(() => {
    if (app.bomPartFields === null) return autoPartFields;
    return app.bomPartFields.filter((f) => availableFields.includes(f));
  });

  const activeFieldSet = $derived(new Set(activePartFields));

  function togglePartField(field: string, enabled: boolean) {
    const base = app.bomPartFields === null ? [...autoPartFields] : [...app.bomPartFields];
    const next = enabled
      ? base.includes(field)
        ? base
        : [...base, field]
      : base.filter((f) => f !== field);
    app.bomPartFields = next;
  }

  function resetPartFields() {
    app.bomPartFields = null;
  }

  function rowPart(row: BomRow): { value: string; field: string } | null {
    const props = row.properties ?? {};
    if (Object.keys(props).length) {
      for (const field of activePartFields) {
        const value = String(props[field] ?? '').trim();
        if (value) return { value, field };
      }
      return null;
    }
    if (row.mpn) return { value: row.mpn, field: 'MPN' };
    return null;
  }

  function partKey(row: BomRow): string {
    const part = rowPart(row);
    if (part) return `part:${part.value.toLowerCase()}`;
    return `vf:${(row.value || '').trim().toLowerCase()}|${(row.footprint || '').trim().toLowerCase()}`;
  }

  const groups = $derived.by<BomGroup[]>(() => {
    const map = new Map<string, BomGroup>();
    for (const row of rows) {
      const key = partKey(row);
      const part = rowPart(row);
      let group = map.get(key);
      if (!group) {
        group = {
          key,
          label: part?.value || `${row.value || '—'} · ${row.footprint || '—'}`,
          partField: part?.field || '',
          mpn: row.mpn || '',
          value: row.value || '',
          footprint: row.footprint || '',
          manufacturer: row.manufacturer || '',
          rows: [],
        };
        map.set(key, group);
      }
      group.rows.push(row);
      if (!group.manufacturer && row.manufacturer) group.manufacturer = row.manufacturer;
      if (!group.mpn && row.mpn) group.mpn = row.mpn;
    }
    return [...map.values()].sort((a, b) =>
      a.label.localeCompare(b.label, undefined, { numeric: true, sensitivity: 'base' }),
    );
  });

  function isGroupSelected(group: BomGroup): boolean {
    const selected = new Set(app.selectedRefs);
    return group.rows.length > 0 && group.rows.every((r) => selected.has(r.reference));
  }

  function toggleGroup(key: string) {
    expandedGroups = { ...expandedGroups, [key]: !expandedGroups[key] };
  }

  function selectGroup(group: BomGroup, primary?: string) {
    const refs = group.rows.map((r) => r.reference);
    const first = primary || refs[0];
    app.selectRefs(refs, first);
    if (first) window.dispatchEvent(new CustomEvent('kv-reveal-ref', { detail: { ref: first, refs } }));
  }

  function exportCsv() {
    const list = rows;
    const header = ['Reference', 'Layer', 'Value', 'Footprint', 'Manufacturer', 'MPN', 'DNP', 'InBOM'];
    const escape = (v: unknown) => {
      const s = String(v ?? '');
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const lines = [header.join(',')];
    for (const r of list) {
      const part = rowPart(r);
      lines.push(
        [
          r.reference,
          r.layer || '',
          r.value,
          r.footprint,
          r.manufacturer,
          part?.value || '',
          r.dnp ? 'DNP' : '',
          r.inBom ? 'yes' : 'no',
        ]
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
  <button
    class="mini-btn"
    class:active={app.bomGroupByPart}
    onclick={() => (app.bomGroupByPart = !app.bomGroupByPart)}
    title="Group components by part number"
  >
    <Icon name="layers" size={12} />
    Group
  </button>
  <button class="mini-btn" onclick={exportCsv} title="Export filtered BOM as CSV">
    <Icon name="download" size={12} />
  </button>
</div>

<details class="bom-fields-drawer">
  <summary title="Choose which component properties are used to resolve the part number">
    <span>Part number</span>
    <span class="bom-fields-summary">{activePartFields.length ? activePartFields.join(', ') : 'No fields selected'}</span>
  </summary>
  <div class="bom-fields-body">
    <div class="bom-fields-list">
      {#each availableFields as field (field)}
        <label class="check-row bom-field-check" title={field}>
          <input
            type="checkbox"
            checked={activeFieldSet.has(field)}
            onchange={(e) => togglePartField(field, (e.currentTarget as HTMLInputElement).checked)}
          />
          <span class="bom-field-name">{field}</span>
        </label>
      {:else}
        <span class="bom-fields-empty">No component properties found.</span>
      {/each}
    </div>
    <div class="bom-fields-actions">
      <span class="bom-fields-hint">First non-empty selected field is used as the part number.</span>
      <button type="button" class="mini-btn" onclick={resetPartFields} title="Use automatic part-number fields">
        Auto
      </button>
    </div>
  </div>
</details>

<div class="bom-table-wrap">
  {#if app.loadingBom && !app.bom}
    <div class="empty-state"><span class="spinner" style="margin: 0 auto 8px"></span>Loading BOM…</div>
  {:else if !rows.length}
    <div class="empty-state"><strong>No BOM rows</strong>No components match the filter.</div>
  {:else if app.bomGroupByPart}
    <table class="bom-table bom-grouped">
      <thead>
        <tr>
          <th>Part / references</th>
        </tr>
      </thead>
      <tbody>
        {#each groups as group (group.key)}
          {@const open = !!expandedGroups[group.key]}
          {@const selected = isGroupSelected(group)}
          <tr
            class="bom-group-row"
            class:selected
            onclick={() => selectGroup(group)}
            title={`${group.rows.length} component${group.rows.length === 1 ? '' : 's'} · click to select all`}
          >
            <td>
              <div class="bom-group-line">
                <button
                  type="button"
                  class="bom-group-toggle"
                  class:open
                  onclick={(e) => {
                    e.stopPropagation();
                    toggleGroup(group.key);
                  }}
                  title={open ? 'Collapse group' : 'Expand group'}
                  aria-label={open ? 'Collapse group' : 'Expand group'}
                  aria-expanded={open}
                >
                  <Icon name="chevron" size={11} />
                </button>
                <span class="bom-group-count">{group.rows.length}×</span>
                <span class="bom-group-main">
                  <span class="bom-group-part">{group.label}</span>
                  {#if group.partField}
                    <span class="bom-mono bom-group-desc">via {group.partField}</span>
                  {:else if group.manufacturer}
                    <span class="bom-mono">{group.manufacturer}</span>
                  {/if}
                </span>
                <span class="bom-group-refs">{group.rows.map((r) => r.reference).join(', ')}</span>
              </div>
            </td>
          </tr>
          {#if open}
            {#each group.rows as row (row.reference)}
              <tr
                class="bom-member-row"
                class:selected={app.selectedRefs.includes(row.reference)}
                onclick={() => selectGroup(group, row.reference)}
                title={row.description || row.footprint}
              >
                <td>
                  <div class="bom-member-line">
                    <span class="bom-ref">{row.reference}</span>
                    {#if row.dnp}<span class="bom-dnp">DNP</span>{/if}
                    {#if row.layer}<span class="badge" style="font-size: 9px; white-space: nowrap;">{row.layer}</span>{/if}
                    <span class="bom-value">{row.value}</span>
                    <span class="bom-mono">{row.footprint || '—'}</span>
                    <span class="bom-mono">{rowPart(row)?.value || '—'}{#if row.manufacturer}{' · '}{row.manufacturer}{/if}</span>
                    {#if row.hasFootprint === false}
                      <span class="bom-mono" style="color: var(--amber)">no PCB footprint</span>
                    {/if}
                  </div>
                </td>
              </tr>
            {/each}
          {/if}
        {/each}
      </tbody>
    </table>
  {:else}
    <table class="bom-table">
      <thead>
        <tr>
          <th>Ref</th>
          <th>Layer</th>
          <th>Value</th>
          <th>Footprint</th>
          <th>Part number / Mfr</th>
        </tr>
      </thead>
      <tbody>
        {#each rows as row (row.reference)}
          {@const part = rowPart(row)}
          <tr
            class:selected={app.selectedRefs.includes(row.reference)}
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
              <span class="bom-mono" title={part ? `Field: ${part.field}` : ''}>
                {part?.value || '—'}{#if row.manufacturer}{' · '}{row.manufacturer}{/if}
              </span>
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
  <span>
    {#if app.bomGroupByPart}
      {groups.length} part group{groups.length === 1 ? '' : 's'} · {rows.length} of {app.bom?.count ?? 0} components
    {:else}
      {rows.length} of {app.bom?.count ?? 0} components
    {/if}
  </span>
  <span>{app.bomGroupByPart ? 'Click a group to select all its parts' : 'Click a row to cross-probe'}</span>
</div>
