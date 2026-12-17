<script lang="ts">
  import { app } from '../lib/state.svelte';
  import Icon from './Icon.svelte';

  type Category = 'all' | 'schematicNets' | 'pcbNets' | 'schematicRefs' | 'pcbRefs';

  interface ReportItem {
    name: string;
    meta: string;
    detail: string;
    search: string;
  }

  interface ReportSection {
    id: Exclude<Category, 'all'>;
    title: string;
    description: string;
    icon: string;
    tone: 'amber' | 'blue' | 'red';
    items: ReportItem[];
  }

  let query = $state('');
  let filter = $state<Category>('all');

  const matched = $derived.by(() => {
    const out = { total: 0, name: 0, normalized: 0, pins: 0 };
    if (!app.linkMap) return out;
    for (const net of Object.values(app.linkMap.nets)) {
      if (net.schematicNetId == null || net.pcbNetId == null) continue;
      out.total++;
      if (net.matchBy === 'name') out.name++;
      else if (net.matchBy === 'normalized') out.normalized++;
      else if (net.matchBy === 'pins') out.pins++;
    }
    return out;
  });

  const summary = $derived.by(() => {
    const u = app.linkMap?.unmatched;
    return {
      schematicNets: u?.schematicNets.length ?? 0,
      pcbNets: u?.pcbNets.length ?? 0,
      schematicRefs: u?.schematicRefs.length ?? 0,
      pcbRefs: u?.pcbRefs.length ?? 0,
    };
  });

  const totalIssues = $derived(
    summary.schematicNets + summary.pcbNets + summary.schematicRefs + summary.pcbRefs,
  );

  const sections = $derived.by<ReportSection[]>(() => {
    const lm = app.linkMap;
    if (!lm) return [];
    const refs = lm.refs ?? {};

    const schNetItems: ReportItem[] = lm.unmatched.schematicNets.map((net) => {
      const bits: string[] = [];
      if (net.kind) bits.push(net.kind);
      if (net.pinCount != null) bits.push(`${net.pinCount} pin${net.pinCount === 1 ? '' : 's'}`);
      const meta = bits.join(' · ');
      return {
        name: net.name,
        meta,
        detail: `${net.name}${meta ? ` — ${meta}` : ''}`,
        search: `${net.name} ${net.kind || ''} ${meta}`.toLowerCase(),
      };
    });

    const pcbNetItems: ReportItem[] = lm.unmatched.pcbNets.map((net) => {
      const bits: string[] = [];
      if (net.class) bits.push(net.class);
      if (net.pinCount) bits.push(`${net.pinCount} pin${net.pinCount === 1 ? '' : 's'}`);
      if (net.trackCount) bits.push(`${net.trackCount} tracks`);
      if (net.viaCount) bits.push(`${net.viaCount} via${net.viaCount === 1 ? '' : 's'}`);
      if (net.length) bits.push(`${net.length.toFixed(1)} mm`);
      if (net.layers?.length) bits.push(net.layers.join(', '));
      const meta = bits.join(' · ');
      return {
        name: net.name,
        meta,
        detail: `${net.name}${meta ? ` — ${meta}` : ''}`,
        search: `${net.name} ${net.class || ''} ${meta}`.toLowerCase(),
      };
    });

    const schRefItems: ReportItem[] = lm.unmatched.schematicRefs.map((ref) => {
      const info = refs[ref];
      const symbols = info?.symbols ?? [];
      const sym = symbols[0];
      const sheets = [...new Set(symbols.map((s) => s.sheetName).filter((s): s is string => !!s))];
      const bits: string[] = [];
      if (sym?.value) bits.push(sym.value);
      if (sheets.length) bits.push(sheets.join(', '));
      if (sym?.footprint) bits.push(`expected ${sym.footprint}`);
      const meta = bits.join(' · ');
      return {
        name: ref,
        meta,
        detail: `${ref}${meta ? ` — ${meta}` : ''}`,
        search: `${ref} ${sym?.value || ''} ${sym?.footprint || ''} ${sheets.join(' ')}`.toLowerCase(),
      };
    });

    const pcbRefItems: ReportItem[] = lm.unmatched.pcbRefs.map((ref) => {
      const info = refs[ref];
      const fp = info?.footprints?.[0];
      const bits: string[] = [];
      if (fp?.value) bits.push(fp.value);
      if (fp?.libName) bits.push(fp.libName);
      if (fp?.layer) bits.push(fp.layer);
      if (fp?.dnp) bits.push('DNP');
      const meta = bits.join(' · ');
      return {
        name: ref,
        meta,
        detail: `${ref}${meta ? ` — ${meta}` : ''}`,
        search: `${ref} ${fp?.value || ''} ${fp?.libName || ''} ${fp?.layer || ''}`.toLowerCase(),
      };
    });

    return [
      {
        id: 'schematicNets',
        title: 'Schematic nets missing on the board',
        description: 'Schematic connectivity nets with no matching PCB net by name or shared pins.',
        icon: 'schematic',
        tone: 'amber',
        items: schNetItems,
      },
      {
        id: 'pcbNets',
        title: 'Board nets missing in the schematic',
        description: 'PCB nets that have no equivalent schematic net in this revision.',
        icon: 'pcb',
        tone: 'blue',
        items: pcbNetItems,
      },
      {
        id: 'schematicRefs',
        title: 'Schematic symbols without a footprint',
        description: 'Schematic references that do not have a matching footprint on the board.',
        icon: 'schematic',
        tone: 'red',
        items: schRefItems,
      },
      {
        id: 'pcbRefs',
        title: 'Board footprints without a schematic symbol',
        description: 'Board footprints whose reference is not present in the schematic.',
        icon: 'pcb',
        tone: 'red',
        items: pcbRefItems,
      },
    ];
  });

  const visibleSections = $derived.by<ReportSection[]>(() => {
    const q = query.trim().toLowerCase();
    const out: ReportSection[] = [];
    for (const section of sections) {
      if (filter !== 'all' && filter !== section.id) continue;
      const items = q ? section.items.filter((item) => item.search.includes(q)) : section.items;
      if (!items.length) continue;
      out.push({ ...section, items });
    }
    return out;
  });

  function toggleFilter(category: Exclude<Category, 'all'>) {
    filter = filter === category ? 'all' : category;
  }

  function csvEscape(value: unknown): string {
    const s = String(value ?? '');
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  }

  function downloadFile(filename: string, content: string, mime: string) {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function fileStem(): string {
    return (app.projectId || 'project').replace(/[^a-zA-Z0-9._-]+/g, '_');
  }

  function exportCsv() {
    if (!app.linkMap) return;
    const lines = [['Category', 'Name', 'Details', 'Project'].map(csvEscape).join(',')];
    const labels: Record<Exclude<Category, 'all'>, string> = {
      schematicNets: 'Schematic net missing on board',
      pcbNets: 'Board net missing in schematic',
      schematicRefs: 'Schematic symbol without footprint',
      pcbRefs: 'Board footprint without schematic symbol',
    };
    for (const section of sections) {
      for (const item of section.items) {
        lines.push([labels[section.id], item.name, item.meta, app.projectId].map(csvEscape).join(','));
      }
    }
    downloadFile(`${fileStem()}-mismatch-report.csv`, lines.join('\n'), 'text/csv;charset=utf-8');
  }

  function exportJson() {
    const lm = app.linkMap;
    if (!lm) return;
    const payload = {
      projectId: app.projectId,
      title: app.project?.title || '',
      schematicRevision: app.project?.rev || '',
      revision: lm.revision,
      status: lm.status,
      summary: {
        matchedNets: matched.total,
        matchedByName: matched.name,
        matchedByNormalized: matched.normalized,
        matchedByPins: matched.pins,
        issues: {
          schematicNetsMissingOnBoard: summary.schematicNets,
          boardNetsMissingInSchematic: summary.pcbNets,
          schematicSymbolsWithoutFootprint: summary.schematicRefs,
          boardFootprintsWithoutSymbol: summary.pcbRefs,
        },
      },
      messages: lm.mismatch,
      unmatched: lm.unmatched,
    };
    downloadFile(`${fileStem()}-mismatch-report.json`, JSON.stringify(payload, null, 2), 'application/json');
  }
</script>

<div
  class="modal-backdrop mismatch-report-backdrop"
  role="presentation"
  onclick={(e) => {
    if (e.target === e.currentTarget) app.closeMismatchReport();
  }}
>
  <div class="mismatch-report-card" role="dialog" aria-modal="true" aria-label="Schematic and PCB mismatch report">
    <header class="mr-header">
      <div class="mr-heading">
        <span class="mr-heading-icon"><Icon name="warning" size={17} /></span>
        <div>
          <h2>Schematic / PCB mismatch report</h2>
          <p>
            {app.project?.title || app.projectId}
            {#if app.project?.rev} · rev {app.project.rev}{/if}
            {#if app.linkMap?.revision} · revision {app.linkMap.revision.slice(0, 8)}{/if}
          </p>
        </div>
      </div>
      <button class="icon-btn" onclick={() => app.closeMismatchReport()} title="Close" aria-label="Close">
        <Icon name="close" size={15} />
      </button>
    </header>

    <div class="mr-summary">
      <div class="mr-stat matched">
        <span class="mr-num">{matched.total}</span>
        <span class="mr-lbl">Matched nets</span>
        <span class="mr-sub">{matched.name} exact · {matched.normalized} normalized · {matched.pins} by pins</span>
      </div>
      <button
        class="mr-stat issue"
        class:active={filter === 'schematicNets'}
        onclick={() => toggleFilter('schematicNets')}
      >
        <span class="mr-num">{summary.schematicNets}</span>
        <span class="mr-lbl">Schematic nets not on board</span>
      </button>
      <button
        class="mr-stat issue"
        class:active={filter === 'pcbNets'}
        onclick={() => toggleFilter('pcbNets')}
      >
        <span class="mr-num">{summary.pcbNets}</span>
        <span class="mr-lbl">Board nets not in schematic</span>
      </button>
      <button
        class="mr-stat issue"
        class:active={filter === 'schematicRefs'}
        onclick={() => toggleFilter('schematicRefs')}
      >
        <span class="mr-num">{summary.schematicRefs}</span>
        <span class="mr-lbl">Symbols missing footprint</span>
      </button>
      <button
        class="mr-stat issue"
        class:active={filter === 'pcbRefs'}
        onclick={() => toggleFilter('pcbRefs')}
      >
        <span class="mr-num">{summary.pcbRefs}</span>
        <span class="mr-lbl">Footprints missing symbol</span>
      </button>
    </div>

    <div class="mr-toolbar">
      <div class="pb-search">
        <Icon name="search" size={14} />
        <input bind:value={query} placeholder="Filter report by net, reference, value or sheet…" aria-label="Filter report" />
        {#if query}
          <button class="pb-clear" onclick={() => (query = '')} title="Clear search" aria-label="Clear search">
            <Icon name="close" size={12} />
          </button>
        {/if}
      </div>
      {#if filter !== 'all'}
        <button class="mini-btn" onclick={() => (filter = 'all')} title="Show all categories">
          <Icon name="close" size={12} /> All categories
        </button>
      {/if}
    </div>

    <div class="mr-body">
      {#if !visibleSections.length}
        <div class="empty-state">
          <strong>{totalIssues === 0 ? 'No mismatch issues' : 'No issues match the filter'}</strong>
          {#if totalIssues === 0}Schematic and board are fully matched.{:else}Try a different search or category.{/if}
        </div>
      {:else}
        {#each visibleSections as section (section.id)}
          <section class="mr-section">
            <div class="mr-section-head">
              <span class="mr-section-icon {section.tone}"><Icon name={section.icon} size={13} /></span>
              <div>
                <h3>{section.title} <span class="mr-count">{section.items.length}</span></h3>
                <p>{section.description}</p>
              </div>
            </div>
            <div class="mr-items">
              {#each section.items as item (item.name)}
                <div class="mr-item" title={item.detail}>
                  <span class="mr-item-name">{item.name}</span>
                  {#if item.meta}<span class="mr-item-meta">{item.meta}</span>{/if}
                </div>
              {/each}
            </div>
          </section>
        {/each}
      {/if}
    </div>

    <footer class="mr-footer">
      <span class="mr-footer-summary">
        {totalIssues} issue{totalIssues === 1 ? '' : 's'} · {matched.total} matched net{matched.total === 1 ? '' : 's'}
      </span>
      <span class="spacer"></span>
      <button class="mini-btn" onclick={exportJson} title="Download full report as JSON">
        <Icon name="download" size={12} /> Export JSON
      </button>
      <button class="mini-btn active" onclick={exportCsv} title="Download full report as CSV">
        <Icon name="download" size={12} /> Export CSV
      </button>
    </footer>
  </div>
</div>
