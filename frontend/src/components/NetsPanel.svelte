<script lang="ts">
  import { app } from '../lib/state.svelte';
  import { cssColorToHex } from '../lib/theme';
  import Icon from './Icon.svelte';

  interface NetRow {
    key: string;
    name: string;
    pcbName?: string | null;
    schId: number | null;
    pcbId: number | null;
    className: string;
    pinCount: number;
    length: number;
    layers: string[];
    trackCount: number;
    viaCount: number;
    color: string;
    matched: 'name' | 'pins' | 'normalized' | null;
  }

  // Base rows depend only on scenes / link map / scope; filtering is a
  // separate derived so typing in the filter never rebuilds the join.
  const baseRows = $derived.by<NetRow[]>(() => {
    const pcbScene = app.pcbScene;
    const schScene = app.schScene;
    const lm = app.linkMap;
    const scope = app.netScope;
    const result: NetRow[] = [];
    const seenKeys = new Set<string>();
    const linkEntries = lm ? Object.values(lm.nets) : [];
    // O(1) lookups instead of repeated linear finds.
    const linkByPcbId = new Map<number, (typeof linkEntries)[number]>();
    const linkByPcbName = new Map<string, (typeof linkEntries)[number]>();
    const linkBySchId = new Map<number, (typeof linkEntries)[number]>();
    const linkBySchName = new Map<string, (typeof linkEntries)[number]>();
    for (const l of linkEntries) {
      if (l.pcbNetId != null && !linkByPcbId.has(l.pcbNetId)) linkByPcbId.set(l.pcbNetId, l);
      if (l.pcbName != null && !linkByPcbName.has(l.pcbName)) linkByPcbName.set(l.pcbName, l);
      if (l.schematicNetId != null && !linkBySchId.has(l.schematicNetId)) linkBySchId.set(l.schematicNetId, l);
      if (l.schematicName != null && !linkBySchName.has(l.schematicName)) linkBySchName.set(l.schematicName, l);
    }
    const pcbNetById = new Map<number, NonNullable<typeof pcbScene>['nets'][number]>();
    const pcbNetByName = new Map<string, NonNullable<typeof pcbScene>['nets'][number]>();
    for (const n of pcbScene?.nets ?? []) {
      if (!pcbNetById.has(n.id)) pcbNetById.set(n.id, n);
      if (!pcbNetByName.has(n.name)) pcbNetByName.set(n.name, n);
    }
    const rowBySchId = new Map<number, NetRow>();
    const rowByKey = new Map<string, NetRow>();
    const addRow = (row: NetRow) => {
      result.push(row);
      if (row.schId != null && !rowBySchId.has(row.schId)) rowBySchId.set(row.schId, row);
      if (!rowByKey.has(row.key)) rowByKey.set(row.key, row);
    };

    if (pcbScene && scope !== 'schematic') {
      for (const net of pcbScene.nets) {
        const link = linkByPcbId.get(net.id) || linkByPcbName.get(net.name);
        const name = link?.schematicName || net.name;
        const key = link?.schematicName || net.name;
        const seenKey = key + '|' + (link?.schematicNetId ?? net.id);
        if (seenKeys.has(seenKey)) continue;
        seenKeys.add(seenKey);
        addRow({
          key,
          name,
          pcbName: net.name,
          schId: link?.schematicNetId ?? null,
          pcbId: net.id,
          className: net.class || 'Default',
          pinCount: net.pinCount ?? 0,
          length: net.length ?? 0,
          layers: net.layers ?? [],
          trackCount: net.trackCount ?? 0,
          viaCount: net.viaCount ?? 0,
          color: net.color || '',
          matched: link?.matchBy ?? null,
        });
      }
    }

    if (schScene && scope !== 'pcb') {
      for (const net of schScene.nets) {
        const existing = rowBySchId.get(net.id) || rowByKey.get(net.name);
        const link = linkBySchId.get(net.id) || linkBySchName.get(net.name);
        const pcbNet =
          (link?.pcbNetId != null ? pcbNetById.get(link.pcbNetId) : null) || pcbNetByName.get(net.name);
        if (existing) {
          // Fill routing stats from matching PCB net where the key matched.
          if (pcbNet) {
            existing.pinCount = pcbNet.pinCount ?? existing.pinCount;
            existing.length = pcbNet.length ?? existing.length;
            existing.layers = pcbNet.layers ?? existing.layers;
            existing.trackCount = pcbNet.trackCount ?? existing.trackCount;
            existing.viaCount = pcbNet.viaCount ?? existing.viaCount;
            if (!existing.color) existing.color = pcbNet.color || net.color || '';
          }
          continue;
        }
        addRow({
          key: net.name,
          name: net.name,
          pcbName: pcbNet?.name ?? null,
          schId: net.id,
          pcbId: pcbNet?.id ?? link?.pcbNetId ?? null,
          className: net.class || pcbNet?.class || 'Default',
          pinCount: pcbNet?.pinCount ?? net.pinCount ?? 0,
          length: pcbNet?.length ?? 0,
          layers: pcbNet?.layers ?? [],
          trackCount: pcbNet?.trackCount ?? 0,
          viaCount: pcbNet?.viaCount ?? 0,
          color: net.color || pcbNet?.color || '',
          matched: link?.matchBy ?? null,
        });
      }
    }
    return result.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' }));
  });

  const rows = $derived.by<NetRow[]>(() => {
    const q = app.netFilter.trim().toLowerCase();
    const cls = app.netClassFilter;
    if (!q && !cls) return baseRows;
    return baseRows.filter((r) => {
      if (cls && r.className !== cls) return false;
      if (!q) return true;
      return (
        r.name.toLowerCase().includes(q) ||
        (r.pcbName || '').toLowerCase().includes(q) ||
        r.className.toLowerCase().includes(q)
      );
    });
  });

  // --- simple fixed-row-height windowing for large net lists ---------
  const VIRTUAL_THRESHOLD = 250;
  const OVERSCAN = 12;
  let bodyEl: HTMLDivElement | undefined = $state();
  let listEl: HTMLDivElement | undefined = $state();
  let rowStep = $state(40);
  let scrollTop = $state(0);
  let viewHeight = $state(800);
  let listOffset = $state(0);
  let scrollRaf: number | null = null;
  const virtual = $derived(rows.length > VIRTUAL_THRESHOLD);

  function measureViewport() {
    if (!bodyEl) return;
    scrollTop = bodyEl.scrollTop;
    viewHeight = bodyEl.clientHeight || 800;
    if (listEl) {
      const br = bodyEl.getBoundingClientRect();
      const lr = listEl.getBoundingClientRect();
      listOffset = lr.top - br.top + bodyEl.scrollTop;
    }
  }

  function onBodyScroll() {
    if (!virtual || scrollRaf != null) return;
    scrollRaf = requestAnimationFrame(() => {
      scrollRaf = null;
      measureViewport();
    });
  }

  const windowRange = $derived.by(() => {
    if (!virtual) return { start: 0, end: rows.length };
    const step = Math.max(8, rowStep);
    const first = Math.floor((scrollTop - listOffset) / step) - OVERSCAN;
    const count = Math.ceil(viewHeight / step) + OVERSCAN * 2;
    const start = Math.max(0, Math.min(rows.length, first));
    return { start, end: Math.min(rows.length, start + count) };
  });
  const visibleRows = $derived(virtual ? rows.slice(windowRange.start, windowRange.end) : rows);

  $effect(() => {
    // Re-measure the row pitch and viewport whenever the windowed list changes.
    void visibleRows;
    if (!virtual || !listEl) return;
    const rowsEls = listEl.querySelectorAll<HTMLElement>('.net-row');
    if (rowsEls.length >= 2) {
      const step = rowsEls[1].offsetTop - rowsEls[0].offsetTop;
      if (step > 8 && Math.abs(step - rowStep) > 0.5) rowStep = step;
    }
    measureViewport();
  });

  $effect(() => {
    if (!bodyEl) return;
    const ro = new ResizeObserver(() => measureViewport());
    ro.observe(bodyEl);
    return () => {
      ro.disconnect();
      if (scrollRaf != null) cancelAnimationFrame(scrollRaf);
      scrollRaf = null;
    };
  });

  const classOptions = $derived.by(() => {
    const set = new Set<string>();
    for (const n of app.pcbScene?.nets ?? []) if (n.class) set.add(n.class);
    for (const n of app.schScene?.nets ?? []) if (n.class) set.add(n.class);
    return [...set].sort();
  });

  const highlightedKeys = $derived(new Map(app.highlighted.map((h) => [h.key, h])));
  const hasFilter = $derived(!!app.netFilter.trim() || !!app.netClassFilter);

  function rowHighlightColor(row: NetRow): string | null {
    const exact = highlightedKeys.get(row.key);
    if (exact) return exact.hex;
    for (const h of app.highlighted) {
      if (h.schId != null && h.schId === row.schId) return h.hex;
      if (h.pcbId != null && h.pcbId === row.pcbId) return h.hex;
    }
    return null;
  }

  function isHighlighted(row: NetRow): boolean {
    return rowHighlightColor(row) != null;
  }

  function netColor(row: NetRow): string {
    const hl = rowHighlightColor(row);
    if (hl) return hl;
    const parsed = row.color ? cssColorToHex(row.color, '') : '';
    return parsed || '#7d8fa5';
  }

  function toggleRow(row: NetRow, e: MouseEvent) {
    const additive = e.shiftKey || e.ctrlKey || e.metaKey;
    const preferPcb = app.viewMode === 'pcb' || app.viewMode === '3d' || (row.pcbId != null && row.schId == null) || (!app.schScene && row.pcbId != null);
    if (preferPcb && row.pcbId != null) {
      app.setActivePane('pcb');
      app.togglePcbNet(row.pcbId, row.pcbName || row.name, additive);
      app.selectNet('pcb', row.pcbId, row.pcbName || row.name);
    } else if (row.schId != null) {
      app.setActivePane('schematic');
      app.toggleSchNet(row.schId, row.name, additive);
      app.selectNet('schematic', row.schId, row.name);
    } else if (row.pcbId != null) {
      app.setActivePane('pcb');
      app.togglePcbNet(row.pcbId, row.pcbName || row.name, additive);
      app.selectNet('pcb', row.pcbId, row.pcbName || row.name);
    }
    if (!additive) app.fitHighlight();
  }

  function fitRow(row: NetRow) {
    app.selectNet(row.schId != null ? 'schematic' : 'pcb', row.pcbId ?? row.schId ?? null, row.name);
    if (row.schId != null) app.toggleSchNet(row.schId, row.name, false);
    else if (row.pcbId != null) app.togglePcbNet(row.pcbId, row.pcbName || row.name, false);
    app.fitHighlight();
  }
</script>

<div class="panel-toolbar">
  <div class="search-field">
    <span class="search-icon"><Icon name="search" size={13} /></span>
    <input type="text" placeholder="Filter nets by name or class…" bind:value={app.netFilter} />
  </div>
  <div class="filter-row">
    <div class="segmented" role="group" aria-label="Net scope">
      <button class:active={app.netScope === 'all'} onclick={() => (app.netScope = 'all')}>All</button>
      <button class:active={app.netScope === 'schematic'} onclick={() => (app.netScope = 'schematic')}>Schematic</button>
      <button class:active={app.netScope === 'pcb'} onclick={() => (app.netScope = 'pcb')}>PCB</button>
    </div>
    <select bind:value={app.netClassFilter} title="Filter by net class">
      <option value="">All classes</option>
      {#each classOptions as cls (cls)}
        <option value={cls}>{cls}</option>
      {/each}
    </select>
  </div>
  <div class="panel-note">
    <span>{rows.length} net{rows.length === 1 ? '' : 's'}{hasFilter ? ' matching' : ''}</span>
    <span>·</span>
    <span>Click to highlight · Shift-click multi</span>
  </div>
</div>

{#if app.linkMap?.status === 'mismatch' && app.pcbScene && app.schScene}
  <button
    class="mismatch-banner"
    title={`${app.linkMap.mismatch.join('\n')}\nClick to review mismatch report`}
    onclick={() => app.openMismatchReport()}
  >
    <strong>Revision mismatch · Review report</strong>
    {app.linkMap.mismatch[0]}{#if app.linkMap.mismatch.length > 1} · {app.linkMap.mismatch[1]}{/if}
  </button>
{/if}

<div class="right-panel-body" bind:this={bodyEl} onscroll={onBodyScroll}>
  {#if !app.pcbScene && !app.schScene}
    <div class="empty-state"><strong>No nets yet</strong>Load a project with a schematic or board.</div>
  {:else if !rows.length}
    <div class="empty-state"><strong>No matching nets</strong>Try a different name or class filter.</div>
  {:else}
    <div
      class="net-list"
      class:virtual
      bind:this={listEl}
      style={virtual
        ? `padding-top: ${windowRange.start * rowStep}px; padding-bottom: ${Math.max(0, rows.length - windowRange.end) * rowStep}px;`
        : ''}
    >
      {#each visibleRows as row (row.key + '|' + (row.schId ?? '') + '|' + (row.pcbId ?? ''))}
        {@const hi = isHighlighted(row)}
        <button
          class="net-row"
          class:highlighted={hi}
          style={`--net-color: ${netColor(row)};`}
          onclick={(e) => toggleRow(row, e)}
          ondblclick={() => fitRow(row)}
          title={`${row.name}${row.pcbName && row.pcbName !== row.name ? ` (board: ${row.pcbName})` : ''}\nClass: ${row.className}`}
        >
          <span class="net-color-dot"></span>
          <span class="net-main">
            <span class="net-name">{row.name}</span>
            <span class="net-meta">
              <span class="tag">{row.className}</span>
              {#if row.pinCount}
                <span class="tag pins">{row.pinCount} pin{row.pinCount === 1 ? '' : 's'}</span>
              {/if}
              {#if row.length > 0}
                <span>{row.length.toFixed(1)} mm</span>
              {/if}
              {#if row.layers.length}
                <span>· {row.layers.length} layer{row.layers.length === 1 ? '' : 's'}</span>
              {/if}
              {#if row.matched === 'pins'}
                <span class="tag" title="Matched to board net by shared pins">by pins</span>
              {:else if row.matched === 'normalized'}
                <span class="tag" title="Matched ignoring leading slash / case">normalized name</span>
              {/if}
              {#if row.pcbId == null && app.pcbScene && row.schId != null}
                <span class="tag" title="Not found on this board revision">no PCB net</span>
              {/if}
              {#if row.schId == null && app.schScene && row.pcbId != null}
                <span class="tag" title="Board net not found in schematic">PCB only</span>
              {/if}
            </span>
          </span>
          <span class="net-icon" title={hi ? 'Highlighted — double-click to fit' : 'Click to highlight'}>
            <Icon name={hi ? 'target' : 'net'} size={13} />
          </span>
        </button>
      {/each}
    </div>
    <div class="legend-row">
      <Icon name="info" size={11} />
      Hover a wire, label, track or pad in either canvas and click to highlight its whole net.
    </div>
  {/if}
</div>

<style>
  /* Windowed list: keep every row one line high so the pitch is constant. */
  .net-list.virtual :global(.net-meta) {
    flex-wrap: nowrap;
    overflow: hidden;
  }
</style>
