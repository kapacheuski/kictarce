<script lang="ts">
  import { app } from '../lib/state.svelte';
  import Icon from './Icon.svelte';

  const sel = $derived(app.selection);
  const linkRef = $derived.by(() => {
    const ref = sel?.ref;
    if (!ref) return null;
    return app.linkMap?.refs?.[ref] ?? null;
  });

  /** "U5 pin K8 · VDD33" of the clicked pin. */
  const pinText = $derived.by(() => {
    const pin = app.selectedPin;
    if (!pin || pin.ref !== sel?.ref) return '';
    const name = app.schScene?.symbols.filter((s) => s.ref === pin.ref).flatMap((s) => s.pins).find((p) => p.number === pin.number)?.name
      || app.pcbScene?.pads.find((p) => p.ref === pin.ref && p.number === pin.number)?.pinFunction || '';
    return `${pin.ref} pin ${pin.number}${name && name !== '~' && name !== pin.number ? ` · ${name}` : ''}`;
  });

  const propRows = $derived.by(() => {
    if (!sel) return [];
    const props = sel.properties || {};
    if (sel.kind === 'net') {
      const rows: { k: string; v: string; link?: boolean }[] = [];
      rows.push({ k: 'Net class', v: sel.netClass || '—' });
      if (sel.routedLength != null) rows.push({ k: 'Routed length', v: `${sel.routedLength.toFixed(2)} mm` });
      if (sel.layers?.length) rows.push({ k: 'Layers', v: sel.layers.join(', ') });
      if (sel.trackCount != null) rows.push({ k: 'Tracks', v: String(sel.trackCount) });
      if (sel.viaCount != null) rows.push({ k: 'Vias', v: String(sel.viaCount) });
      if (props.pins) rows.push({ k: 'Pins', v: props.pins });
      if (props.schematicNet) rows.push({ k: 'Schematic net', v: props.schematicNet });
      if (props.pcbNet) rows.push({ k: 'PCB net', v: props.pcbNet });
      if (props.match) rows.push({ k: 'Link', v: props.match });
      return rows;
    }
    const priority = ['Value', 'Footprint', 'Manufacturer', 'MPN', 'PartNumber', 'Description', 'Datasheet', 'Sheetfile', 'Sheetname'];
    const entries = Object.entries(props).filter(
      ([k, v]) => v && !k.startsWith('ki_') && !['Reference', 'Footprint'].includes(k) || k === 'Footprint',
    );
    const rows: { k: string; v: string; link?: boolean }[] = [];
    if (sel.value) rows.push({ k: 'Value', v: sel.value });
    if (sel.footprint) rows.push({ k: 'Footprint', v: sel.footprint });
    for (const key of priority) {
      const v = props[key];
      if (!v) continue;
      if (key === 'Value' && sel.value) continue;
      if (key === 'Footprint' && sel.footprint) continue;
      if (rows.some((r) => r.k === key)) continue;
      rows.push({ k: key, v: String(v), link: key === 'Datasheet' && /^https?:/i.test(String(v)) });
    }
    for (const [k, v] of entries) {
      if (!v) continue;
      if (rows.some((r) => r.k === k)) continue;
      if (k === 'Reference') continue;
      rows.push({ k, v: String(v), link: k === 'Datasheet' && /^https?:/i.test(String(v)) });
    }
    return rows;
  });

  function highlightSelectedNet() {
    if (!sel) return;
    if (sel.pane === 'schematic') {
      const net = app.schScene?.nets.find((n) => n.name === sel.netName);
      if (net) {
        app.toggleSchNet(net.id, net.name, false);
        app.fitHighlight();
      }
    } else if (sel.pane === 'pcb') {
      const net = app.pcbScene?.nets.find((n) => n.name === sel.netName);
      if (net) {
        app.togglePcbNet(net.id, net.name, false);
        app.fitHighlight();
      }
    }
  }
</script>

<div class="right-panel-body">
  {#if !sel}
    <div class="empty-state">
      <div class="empty-icon"><Icon name="inspector" size={18} /></div>
      <strong>Nothing selected</strong>
      Click a symbol or footprint to inspect its properties, or click a wire, label, pin, track, pad or net to highlight its connectivity. Selection stays linked between schematic and PCB.
      <div style="margin-top: 12px; display: flex; flex-wrap: wrap; gap: 4px; justify-content: center;">
        <kbd>F</kbd> fit
        <kbd>Space</kbd> flip
        <kbd>1</kbd><kbd>2</kbd><kbd>3</kbd> views
        <kbd>Esc</kbd> clear
      </div>
    </div>
  {:else}
    <div class="inspector-head">
      <div class="inspector-icon">
        <Icon name={sel.kind === 'net' ? 'net' : sel.kind === 'symbol' ? 'schematic' : 'pcb'} size={17} />
      </div>
      <div class="inspector-title">
        <div class="kind">{sel.kind === 'net' ? 'Net' : sel.pane === 'schematic' ? 'Schematic symbol' : 'Board footprint'}</div>
        <h3>{sel.title}</h3>
      </div>
    </div>

    <div class="badge-row">
      {#if sel.ref}
        <span class="badge accent" title={pinText ? 'The clicked pin' : undefined}>{pinText || sel.ref}</span>
      {/if}
      {#if sel.pane}
        <span class="badge">{sel.pane === 'schematic' ? 'SCH' : 'PCB'}</span>
      {/if}
      {#if sel.layer}
        <span class="badge">{sel.layer}</span>
      {/if}
      {#if sel.dnp}
        <span class="badge danger">DNP</span>
      {/if}
      {#if sel.netName}
        <span class="badge accent">{sel.netName}</span>
      {/if}
      {#if linkRef}
        <span class="badge" class:accent={linkRef.matched}>{linkRef.matched ? 'cross-probed' : 'unmatched'}</span>
      {/if}
    </div>

    {#if sel.kind === 'net'}
      <div class="stat-grid">
        {#if sel.routedLength != null}
          <div class="stat-card">
            <div class="num">{sel.routedLength.toFixed(1)} <span style="font-size:10px;font-weight:500;color:var(--text-muted)">mm</span></div>
            <div class="lbl">Routed length</div>
          </div>
        {/if}
        {#if sel.trackCount != null}
          <div class="stat-card">
            <div class="num">{sel.trackCount}</div>
            <div class="lbl">Tracks</div>
          </div>
        {/if}
        {#if sel.viaCount != null}
          <div class="stat-card">
            <div class="num">{sel.viaCount}</div>
            <div class="lbl">Vias</div>
          </div>
        {/if}
        {#if sel.properties?.pins}
          <div class="stat-card">
            <div class="num">{sel.properties.pins}</div>
            <div class="lbl">Pads</div>
          </div>
        {/if}
      </div>
    {:else}
      <div class="stat-grid">
        {#if sel.properties?.pins}
          <div class="stat-card">
            <div class="num">{sel.properties.pins}</div>
            <div class="lbl">Pins</div>
          </div>
        {/if}
        {#if sel.x != null && sel.y != null}
          <div class="stat-card">
            <div class="num">{sel.x.toFixed(1)}, {sel.y.toFixed(1)}</div>
            <div class="lbl">Position (mm)</div>
          </div>
        {/if}
      </div>
    {/if}

    {#if sel.netName && sel.kind !== 'net'}
      <div class="inspector-actions">
        <button class="mini-btn" onclick={highlightSelectedNet}>
          <Icon name="target" size={12} /> Highlight net {sel.netName}
        </button>
      </div>
    {/if}

    {#if propRows.length}
      <div class="prop-section">
        <div class="prop-section-title">{sel.kind === 'net' ? 'Connectivity & routing' : 'Properties'}</div>
        <div class="prop-table">
          {#each propRows as row (row.k)}
            <div class="prop-row">
              <span class="k" title={row.k}>{row.k}</span>
              <span class="v">
                {#if row.link}
                  <a href={row.v} target="_blank" rel="noreferrer">{row.v}</a>
                {:else}
                  {row.v}
                {/if}
              </span>
            </div>
          {/each}
        </div>
      </div>
    {/if}

    {#if sel.pins?.length && sel.kind !== 'net'}
      <div class="prop-section">
        <div class="prop-section-title">Pins</div>
        <div class="prop-table">
          {#each sel.pins.slice(0, 24) as pin (pin.pin)}
            <div class="prop-row">
              <span class="k">{pin.pin}</span>
              <span class="v">{pin.name || '—'}</span>
            </div>
          {/each}
        </div>
      </div>
    {/if}
  {/if}
</div>
