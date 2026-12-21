<script lang="ts">
  import { fetchChecks } from '../lib/libraryApi';
  import type { CatalogSource, CheckIssue, ChecksResponse, IssueSeverity } from '../lib/libraryTypes';
  import Icon from './Icon.svelte';

  let {
    sources,
    onNavigate,
  }: {
    sources: CatalogSource[];
    onNavigate: (issue: CheckIssue) => void;
  } = $props();

  const KIND_LABELS: Record<string, string> = {
    parse_error: 'File fails to parse',
    symbol_no_footprint: 'Symbol without footprint',
    symbol_footprint_invalid: 'Footprint field not Library:Name',
    footprint_library_not_found: 'Footprint library not found',
    footprint_not_found: 'Footprint not found',
    footprint_case_mismatch: 'Footprint matched ignoring case',
    footprint_no_model: 'Footprint without 3D model',
    model_missing: '3D model missing',
    model_unresolved_var: '3D path variable undefined',
    model_unreferenced: '3D model not used',
    duplicate_symbol: 'Duplicate symbol name',
    duplicate_footprint: 'Duplicate footprint name',
    table_unresolved_var: 'Lib table: undefined variable',
    table_outside_roots: 'Lib table: outside allowed roots',
    table_missing_library: 'Lib table: library missing',
    table_stock_library_unavailable: 'Lib table: KiCad stock library unavailable',
  };
  const SEVERITIES: IssueSeverity[] = ['error', 'warning', 'info'];
  const PAGE = 400;

  let selected = $state<Set<string>>(new Set());
  let initialized = false;
  let running = $state(false);
  let error = $state('');
  let result = $state<ChecksResponse | null>(null);
  let severityOn = $state<Record<IssueSeverity, boolean>>({ error: true, warning: true, info: false });
  let kindFilter = $state('');
  let sourceFilter = $state('');
  let libraryFilter = $state('');
  let textFilter = $state('');
  let shown = $state(PAGE);
  let startedAt = $state(0);
  let elapsed = $state(0);
  let timer: number | null = null;
  let seq = 0;

  $effect(() => {
    if (initialized || !sources.length) return;
    initialized = true;
    selected = new Set(sources.filter((s) => s.kind !== 'kicad').map((s) => s.key));
  });

  function toggleSource(key: string) {
    const next = new Set(selected);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    selected = next;
  }

  async function run() {
    if (!selected.size) return;
    const mySeq = ++seq;
    running = true;
    error = '';
    startedAt = performance.now();
    elapsed = 0;
    if (timer) window.clearInterval(timer);
    timer = window.setInterval(() => (elapsed = (performance.now() - startedAt) / 1000), 250);
    try {
      const order = sources.map((s) => s.key).filter((k) => selected.has(k));
      const res = await fetchChecks(order);
      if (mySeq !== seq) return;
      result = res;
      shown = PAGE;
    } catch (err) {
      if (mySeq === seq) error = (err as Error).message;
    } finally {
      if (mySeq === seq) {
        running = false;
        if (timer) window.clearInterval(timer);
        timer = null;
      }
    }
  }

  $effect(() => () => {
    if (timer) window.clearInterval(timer);
  });

  const sourceLabel = (key: string) => sources.find((s) => s.key === key)?.label ?? key;

  const kinds = $derived(
    result ? Object.entries(result.summary.byKind).sort((a, b) => a[0].localeCompare(b[0])) : [],
  );
  const libraries = $derived.by(() => {
    if (!result) return [] as string[];
    const set = new Set<string>();
    for (const i of result.issues) if (i.libraryName) set.add(i.libraryName);
    return [...set].sort((a, b) => a.localeCompare(b));
  });

  const filtered = $derived.by(() => {
    if (!result) return [] as CheckIssue[];
    const q = textFilter.trim().toLowerCase();
    return result.issues.filter(
      (i) =>
        severityOn[i.severity] &&
        (!kindFilter || i.kind === kindFilter) &&
        (!sourceFilter || i.source === sourceFilter) &&
        (!libraryFilter || i.libraryName === libraryFilter) &&
        (!q || `${i.item ?? ''} ${i.libraryName ?? ''} ${i.message}`.toLowerCase().includes(q)),
    );
  });

  $effect(() => {
    void filtered;
    shown = PAGE;
  });
</script>

<div class="ck">
  <div class="ck-head">
    <div class="ck-sources">
      <span class="ck-label">Sources</span>
      {#each sources as src (src.key)}
        <label class="ck-source" title={src.paths.join('\n')}>
          <input type="checkbox" checked={selected.has(src.key)} onchange={() => toggleSource(src.key)} />
          <span>{src.label}</span>
          {#if src.kind === 'kicad'}<span class="ck-slow" title="Large: the first run parses every stock library">slow</span>{/if}
        </label>
      {/each}
    </div>
    <button class="ck-run" onclick={run} disabled={running || !selected.size}>
      {#if running}<span class="ck-spinner"></span>Checking… {elapsed.toFixed(1)} s{:else}Run checks{/if}
    </button>
  </div>

  {#if error}
    <div class="ck-error"><Icon name="warning" size={13} /> {error}</div>
  {/if}

  {#if result}
    <div class="ck-summary">
      {#each SEVERITIES as sev (sev)}
        <button
          class="ck-sev {sev}"
          class:off={!severityOn[sev]}
          onclick={() => (severityOn = { ...severityOn, [sev]: !severityOn[sev] })}
          title="Show/hide {sev}s"
        >
          <strong>{result.summary.bySeverity[sev] ?? 0}</strong>
          <span>{sev === 'info' ? 'info' : `${sev}s`}</span>
        </button>
      {/each}
      <div class="ck-timing">
        {#each result.sources as s (s.source)}
          <span title={`${s.libraries} libraries · ${s.symbols} symbols · ${s.footprints} footprints · ${s.models} 3D files`}>
            {sourceLabel(s.source)}: {s.issueCount} issues · {(s.computeMs / 1000).toFixed(2)} s{s.cached ? ' (cached)' : ''}
          </span>
        {/each}
      </div>
    </div>

    <div class="ck-kinds">
      {#each kinds as [kind, count] (kind)}
        <button class="ck-kind" class:active={kindFilter === kind} onclick={() => (kindFilter = kindFilter === kind ? '' : kind)}>
          {KIND_LABELS[kind] ?? kind} <span>{count}</span>
        </button>
      {/each}
    </div>

    <div class="ck-filters">
      <select bind:value={sourceFilter} title="Source">
        <option value="">All sources</option>
        {#each result.sources as s (s.source)}<option value={s.source}>{sourceLabel(s.source)}</option>{/each}
      </select>
      <select bind:value={libraryFilter} title="Library">
        <option value="">All libraries</option>
        {#each libraries as lib (lib)}<option value={lib}>{lib}</option>{/each}
      </select>
      <input placeholder="Filter issues…" bind:value={textFilter} />
      <span class="ck-count">{filtered.length} / {result.issues.length}{result.truncated ? '+' : ''}</span>
    </div>

    <div class="ck-table-wrap">
      <table class="ck-table">
        <thead>
          <tr><th>Severity</th><th>Kind</th><th>Library</th><th>Item</th><th>Message</th></tr>
        </thead>
        <tbody>
          {#each filtered.slice(0, shown) as issue, idx (idx)}
            <tr
              class:clickable={!!issue.target}
              onclick={() => issue.target && onNavigate(issue)}
              title={issue.target ? 'Open item' : ''}
            >
              <td><span class="ck-badge {issue.severity}">{issue.severity}</span></td>
              <td class="muted">{KIND_LABELS[issue.kind] ?? issue.kind}</td>
              <td class="mono">{issue.libraryName ?? '—'}</td>
              <td class="mono">{issue.item ?? '—'}</td>
              <td>{issue.message}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      {#if filtered.length > shown}
        <button class="ck-more" onclick={() => (shown += PAGE)}>Show more ({filtered.length - shown} left)</button>
      {/if}
      {#if !filtered.length}
        <div class="ck-empty">No issues match the filters.</div>
      {/if}
    </div>
  {:else if !running}
    <div class="ck-empty big">
      <Icon name="info" size={20} />
      <span>Pick the library sources and run the checks: symbol footprint links, missing or unused 3D models,
        duplicate names, parse errors and library-table problems.</span>
    </div>
  {:else}
    <div class="ck-empty big"><span class="ck-spinner"></span>Indexing libraries and running checks…</div>
  {/if}
</div>

<style>
  .ck {
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 12px 14px;
  }
  .ck-head {
    display: flex;
    align-items: center;
    gap: 12px;
    flex-wrap: wrap;
  }
  .ck-sources {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 12px;
    flex: 1 1 auto;
  }
  .ck-label {
    font-size: 9.5px;
    font-weight: 800;
    letter-spacing: 0.07em;
    text-transform: uppercase;
    color: var(--text-muted);
  }
  .ck-source {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    color: var(--text-dim);
    cursor: pointer;
  }
  .ck-slow {
    font-size: 8.5px;
    color: var(--amber);
    border: 1px solid color-mix(in srgb, var(--amber) 40%, transparent);
    border-radius: 4px;
    padding: 0 3px;
  }
  .ck-run {
    height: 28px;
    padding: 0 12px;
    border-radius: 7px;
    border: 1px solid var(--accent-border);
    background: var(--accent-soft);
    color: var(--accent-strong);
    font-weight: 700;
    font-size: 11px;
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .ck-run:disabled {
    opacity: 0.7;
  }
  .ck-error {
    color: var(--red);
    font-size: 11px;
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .ck-summary {
    display: flex;
    align-items: stretch;
    gap: 8px;
    flex-wrap: wrap;
  }
  .ck-sev {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    min-width: 86px;
    padding: 6px 10px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--panel-2);
    text-align: left;
  }
  .ck-sev strong {
    font-size: 18px;
    line-height: 1.1;
    font-family: var(--mono);
  }
  .ck-sev span {
    font-size: 10px;
    color: var(--text-muted);
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }
  .ck-sev.error strong {
    color: var(--red);
  }
  .ck-sev.warning strong {
    color: var(--amber);
  }
  .ck-sev.info strong {
    color: var(--accent-strong);
  }
  .ck-sev.off {
    opacity: 0.45;
  }
  .ck-timing {
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 2px;
    font-size: 10px;
    color: var(--text-muted);
    font-family: var(--mono);
    margin-left: 6px;
  }
  .ck-kinds {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }
  .ck-kind {
    font-size: 10px;
    padding: 2px 7px;
    border-radius: 99px;
    border: 1px solid var(--border);
    background: var(--panel-2);
    color: var(--text-dim);
  }
  .ck-kind span {
    font-family: var(--mono);
    color: var(--text-muted);
    margin-left: 3px;
  }
  .ck-kind.active {
    color: var(--accent-strong);
    border-color: var(--accent-border);
    background: var(--accent-soft);
  }
  .ck-filters {
    display: flex;
    gap: 6px;
    align-items: center;
  }
  .ck-filters select,
  .ck-filters input {
    height: 28px;
    font-size: 11px;
    min-width: 0;
  }
  .ck-filters input {
    flex: 1 1 auto;
  }
  .ck-count {
    font-family: var(--mono);
    font-size: 10px;
    color: var(--text-muted);
    white-space: nowrap;
  }
  .ck-table-wrap {
    flex: 1 1 auto;
    min-height: 0;
    overflow: auto;
    border: 1px solid var(--border);
    border-radius: 8px;
  }
  .ck-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 10.5px;
  }
  .ck-table th {
    position: sticky;
    top: 0;
    background: var(--panel-2);
    color: var(--text-muted);
    font-size: 9px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    text-align: left;
    padding: 5px 7px;
    border-bottom: 1px solid var(--border);
    z-index: 1;
  }
  .ck-table td {
    padding: 4px 7px;
    border-bottom: 1px solid color-mix(in srgb, var(--border) 65%, transparent);
    color: var(--text-dim);
    vertical-align: top;
    overflow-wrap: anywhere;
  }
  .ck-table td.mono {
    font-family: var(--mono);
    font-size: 10px;
    color: var(--text);
  }
  .ck-table td.muted {
    color: var(--text-muted);
    white-space: nowrap;
  }
  .ck-table tr.clickable {
    cursor: pointer;
  }
  .ck-table tr.clickable:hover td {
    background: var(--hover);
  }
  .ck-badge {
    font-size: 9px;
    font-weight: 700;
    text-transform: uppercase;
    padding: 1px 5px;
    border-radius: 4px;
    border: 1px solid var(--border);
  }
  .ck-badge.error {
    color: var(--red);
    border-color: color-mix(in srgb, var(--red) 40%, transparent);
  }
  .ck-badge.warning {
    color: var(--amber);
    border-color: color-mix(in srgb, var(--amber) 40%, transparent);
  }
  .ck-badge.info {
    color: var(--accent-strong);
    border-color: var(--accent-border);
  }
  .ck-more {
    display: block;
    margin: 8px auto;
    padding: 4px 10px;
    border-radius: 6px;
    border: 1px solid var(--border);
    font-size: 10.5px;
    color: var(--text-dim);
  }
  .ck-empty {
    padding: 18px;
    text-align: center;
    font-size: 11px;
    color: var(--text-muted);
  }
  .ck-empty.big {
    flex: 1 1 auto;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 8px;
    max-width: 520px;
    margin: 0 auto;
    line-height: 1.5;
  }
  .ck-spinner {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    border: 1.5px solid var(--border);
    border-top-color: var(--accent);
    animation: ck-spin 0.8s linear infinite;
    display: inline-block;
  }
  @keyframes ck-spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
