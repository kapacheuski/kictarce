<script lang="ts">
  import { onMount } from 'svelte';
  import { fetchProjects } from './lib/api';
  import { copyText } from './lib/clipboard';
  import {
    fetchFootprintPreview,
    fetchLibraries,
    fetchLibraryFootprints,
    fetchLibrarySymbols,
    fetchSymbolPreview,
  } from './lib/libraryApi';
  import type {
    FootprintPreview,
    FootprintSummary,
    LibrariesResponse,
    SymbolPreview,
    SymbolSummary,
  } from './lib/libraryTypes';
  import type { ProjectDetail } from './lib/types';
  import { applyTheme, type ResolvedTheme, type ThemeMode } from './lib/theme';
  import { parseKicadText } from './lib/kicadText';
  import LibraryPreview from './components/LibraryPreview.svelte';
  import Icon from './components/Icon.svelte';

  let projects = $state<ProjectDetail[]>([]);
  let loadingProjects = $state(true);
  let projectId = $state('');
  let libraries = $state<LibrariesResponse | null>(null);
  let loadingLibraries = $state(false);
  let error = $state('');

  let mode = $state<'symbols' | 'footprints'>('symbols');
  let libraryFilter = $state('');
  let selectedLibrary = $state('');
  let itemFilter = $state('');
  let symbolItems = $state<SymbolSummary[]>([]);
  let footprintItems = $state<FootprintSummary[]>([]);
  let loadingItems = $state(false);
  let selectedItem = $state('');
  let preview = $state<SymbolPreview | FootprintPreview | null>(null);
  let loadingPreview = $state(false);
  let previewError = $state('');
  let copied = $state(false);

  let themeMode = $state<ThemeMode>('system');
  let resolvedTheme = $state<ResolvedTheme>('dark');

  let libSeq = 0;
  let itemSeq = 0;
  let previewSeq = 0;
  let copyTimer: number | null = null;

  const libraryList = $derived.by(() => {
    const list = mode === 'symbols' ? libraries?.symbolLibraries ?? [] : libraries?.footprintLibraries ?? [];
    const q = libraryFilter.trim().toLowerCase();
    if (!q) return list;
    return list.filter((lib) => `${lib.name} ${lib.description}`.toLowerCase().includes(q));
  });

  const filteredSymbols = $derived.by<SymbolSummary[]>(() => {
    if (mode !== 'symbols') return [];
    const q = itemFilter.trim().toLowerCase();
    if (!q) return symbolItems;
    return symbolItems.filter((s) =>
      `${s.name} ${s.value} ${s.description} ${s.keywords} ${s.footprint}`.toLowerCase().includes(q),
    );
  });

  const filteredFootprints = $derived.by<FootprintSummary[]>(() => {
    if (mode !== 'footprints') return [];
    const q = itemFilter.trim().toLowerCase();
    if (!q) return footprintItems;
    return footprintItems.filter((f) =>
      `${f.name} ${f.description} ${f.tags} ${f.layer}`.toLowerCase().includes(q),
    );
  });

  const symbolPreview = $derived(mode === 'symbols' && preview ? (preview as SymbolPreview) : null);
  const footprintPreview = $derived(mode === 'footprints' && preview ? (preview as FootprintPreview) : null);

  const symbolProperties = $derived(
    symbolPreview
      ? Object.entries(symbolPreview.properties).filter(([key]) => !key.startsWith('ki_'))
      : [],
  );
  const footprintProperties = $derived(
    footprintPreview
      ? Object.entries(footprintPreview.properties).filter(([key]) => !key.startsWith('ki_'))
      : [],
  );
  const footprintTags = $derived(
    footprintPreview?.tags ? footprintPreview.tags.split(/\s+/).filter(Boolean) : [],
  );

  const symbolLibCount = $derived(libraries?.symbolLibraries.length ?? 0);
  const footprintLibCount = $derived(libraries?.footprintLibraries.length ?? 0);
  const totalSymbolCount = $derived(
    libraries ? libraries.symbolLibraries.reduce((sum, lib) => sum + (lib.symbolCount ?? 0), 0) : 0,
  );
  const totalFootprintCount = $derived(
    libraries
      ? libraries.footprintLibraries.reduce((sum, lib) => sum + (lib.footprintCount ?? 0), 0)
      : 0,
  );

  function isTypingTarget(target: EventTarget | null): boolean {
    if (!(target instanceof HTMLElement)) return false;
    const tag = target.tagName.toLowerCase();
    return tag === 'input' || tag === 'textarea' || tag === 'select' || target.isContentEditable;
  }

  function onKeydown(e: KeyboardEvent) {
    if (isTypingTarget(e.target)) return;
    if (e.key === 'f' || e.key === 'F' || e.key === '0') {
      window.dispatchEvent(new CustomEvent('lib-fit'));
    }
  }

  function cycleTheme() {
    const order: ThemeMode[] = ['dark', 'light', 'system'];
    const next = order[(order.indexOf(themeMode) + 1) % order.length];
    setTheme(next);
  }

  function setTheme(next: ThemeMode) {
    themeMode = next;
    resolvedTheme = applyTheme(next);
    try {
      localStorage.setItem('kv-theme', next);
    } catch {}
  }

  function syncUrl() {
    const params = new URLSearchParams(window.location.search);
    if (projectId) params.set('project', projectId);
    const qs = params.toString();
    window.history.replaceState(null, '', `${window.location.pathname}${qs ? `?${qs}` : ''}`);
  }

  function resetPreview() {
    previewSeq++;
    preview = null;
    previewError = '';
    loadingPreview = false;
    selectedItem = '';
    copied = false;
  }

  async function loadLibraries() {
    const seq = ++libSeq;
    itemSeq++;
    loadingLibraries = true;
    error = '';
    libraries = null;
    selectedLibrary = '';
    symbolItems = [];
    footprintItems = [];
    loadingItems = false;
    resetPreview();
    try {
      const data = await fetchLibraries(projectId);
      if (seq !== libSeq) return;
      libraries = data;
      const list = mode === 'symbols' ? data.symbolLibraries : data.footprintLibraries;
      if (list.length) {
        await selectLibrary(list[0].name);
      }
    } catch (err) {
      if (seq === libSeq) error = `Could not load libraries: ${(err as Error).message}`;
    } finally {
      if (seq === libSeq) loadingLibraries = false;
    }
  }

  function setMode(next: 'symbols' | 'footprints') {
    if (mode === next) return;
    mode = next;
    libraryFilter = '';
    itemFilter = '';
    symbolItems = [];
    footprintItems = [];
    resetPreview();
    const list = libraries ? (next === 'symbols' ? libraries.symbolLibraries : libraries.footprintLibraries) : [];
    if (list.length) void selectLibrary(list[0].name);
    else selectedLibrary = '';
  }

  async function selectLibrary(name: string) {
    selectedLibrary = name;
    itemFilter = '';
    symbolItems = [];
    footprintItems = [];
    resetPreview();
    const seq = ++itemSeq;
    loadingItems = true;
    try {
      if (mode === 'symbols') {
        const res = await fetchLibrarySymbols(projectId, name);
        if (seq !== itemSeq) return;
        symbolItems = res.symbols;
        loadingItems = false;
        if (res.symbols.length) {
          selectedItem = res.symbols[0].name;
          await loadPreview(res.symbols[0].name);
        }
      } else {
        const res = await fetchLibraryFootprints(projectId, name);
        if (seq !== itemSeq) return;
        footprintItems = res.footprints;
        loadingItems = false;
        if (res.footprints.length) {
          selectedItem = res.footprints[0].name;
          await loadPreview(res.footprints[0].name);
        }
      }
    } catch (err) {
      if (seq === itemSeq) {
        loadingItems = false;
        previewError = `Could not load library: ${(err as Error).message}`;
      }
    } finally {
      if (seq === itemSeq) loadingItems = false;
    }
  }

  function selectItem(name: string) {
    if (selectedItem === name) return;
    selectedItem = name;
    copied = false;
    void loadPreview(name);
  }

  async function loadPreview(name: string) {
    const seq = ++previewSeq;
    loadingPreview = true;
    previewError = '';
    const library = selectedLibrary;
    const currentMode = mode;
    try {
      const data =
        currentMode === 'symbols'
          ? await fetchSymbolPreview(projectId, library, name)
          : await fetchFootprintPreview(projectId, library, name);
      if (seq !== previewSeq) return;
      preview = data;
    } catch (err) {
      if (seq === previewSeq) {
        preview = null;
        previewError = `Could not load preview: ${(err as Error).message}`;
      }
    } finally {
      if (seq === previewSeq) loadingPreview = false;
    }
  }

  function onProjectChange(e: Event) {
    const value = (e.currentTarget as HTMLSelectElement).value;
    if (!value || value === projectId) return;
    projectId = value;
    syncUrl();
    void loadLibraries();
  }

  async function copyFullName() {
    if (!selectedLibrary || !selectedItem) return;
    try {
      if (await copyText(`${selectedLibrary}:${selectedItem}`)) {
        copied = true;
        if (copyTimer) window.clearTimeout(copyTimer);
        copyTimer = window.setTimeout(() => (copied = false), 1600);
      }
    } catch {}
  }

  function formatSize(w: number, h: number): string {
    return `${w.toFixed(2)} × ${h.toFixed(2)} mm`;
  }

  onMount(() => {
    document.title = 'KicTarce Library';
    let saved: ThemeMode = 'system';
    try {
      saved = (localStorage.getItem('kv-theme') as ThemeMode) || 'system';
    } catch {}
    if (!['dark', 'light', 'system'].includes(saved)) saved = 'system';
    themeMode = saved;
    resolvedTheme = applyTheme(saved);
    const media = window.matchMedia('(prefers-color-scheme: light)');
    const onMedia = () => {
      if (themeMode === 'system') resolvedTheme = applyTheme('system');
    };
    media.addEventListener('change', onMedia);
    window.addEventListener('keydown', onKeydown);
    void init();
    return () => {
      media.removeEventListener('change', onMedia);
      window.removeEventListener('keydown', onKeydown);
      if (copyTimer) window.clearTimeout(copyTimer);
    };
  });

  async function init() {
    loadingProjects = true;
    try {
      projects = await fetchProjects();
    } catch (err) {
      error = `Could not list projects: ${(err as Error).message}`;
      loadingProjects = false;
      return;
    }
    loadingProjects = false;
    const params = new URLSearchParams(window.location.search);
    const urlProject = params.get('project');
    let last = '';
    let starred: string[] = [];
    try {
      last = localStorage.getItem('kv-last-project') || '';
      const rawStars = localStorage.getItem('kv-starred-projects');
      if (rawStars) {
        const parsed = JSON.parse(rawStars);
        if (Array.isArray(parsed)) starred = parsed.filter((v): v is string => typeof v === 'string');
      }
    } catch {}
    const findProject = (value: string | null) => {
      if (!value) return undefined;
      return (
        projects.find((p) => p.id === value) ||
        projects.find((p) => p.id.endsWith('/' + value) || p.id.split('/').pop() === value)
      );
    };
    const chosen =
      findProject(urlProject)?.id ||
      findProject(last)?.id ||
      starred.find((id) => projects.some((p) => p.id === id)) ||
      projects[0]?.id ||
      '';
    if (!chosen) {
      error = 'No KiCad projects found in configured roots.';
      return;
    }
    projectId = chosen;
    syncUrl();
    await loadLibraries();
  }
</script>

{#snippet kicadHtmlText(raw: string)}
  {#each parseKicadText(raw) as seg, idx (idx)}
    <span class:lib-overline={seg.overbar}>{seg.text}</span>
  {/each}
{/snippet}

<div class="libpage">
  <header class="libtopbar">
    <div class="libbrand">
      <div class="libbrand-mark">KT</div>
      <div>
        <div class="libbrand-name">KicTarce Library</div>
        <div class="libbrand-sub">KiCad Symbols · Footprints</div>
      </div>
    </div>

    <div class="lib-project-picker">
      <label for="lib-project-select">Project</label>
      <select
        id="lib-project-select"
        value={projectId}
        onchange={onProjectChange}
        disabled={loadingProjects || !projects.length}
        title="Project libraries source"
      >
        {#if !projects.length}
          <option value="">{loadingProjects ? 'Loading projects…' : 'No projects found'}</option>
        {/if}
        {#each projects as p (p.id)}
          <option value={p.id}>{p.title || p.id} — {p.id}</option>
        {/each}
      </select>
    </div>

    <div class="lib-stats">
      <span><strong>{symbolLibCount}</strong> symbol libs · {totalSymbolCount} symbols</span>
      <span><strong>{footprintLibCount}</strong> footprint libs · {totalFootprintCount} footprints</span>
    </div>

    <div class="lib-top-actions">
      <a
        class="lib-link-btn"
        href={projectId ? `/?project=${encodeURIComponent(projectId)}` : '/'}
        target="_blank"
        rel="noopener"
        title="Open this project in the main viewer"
      >Open Viewer</a>
      <button
        class="lib-icon-btn"
        onclick={cycleTheme}
        title={`Theme: ${themeMode} (click to cycle)`}
        aria-label="Cycle theme"
      >
        <Icon name={resolvedTheme === 'dark' ? 'moon' : 'sun'} size={15} />
      </button>
    </div>
  </header>

  {#if error}
    <div class="liberror">
      <Icon name="warning" size={14} />
      <span>{error}</span>
      <button onclick={() => (error = '')} title="Dismiss">×</button>
    </div>
  {/if}

  <div class="libbody">
    <aside class="libcol liblibs">
      <div class="lib-segmented" role="group" aria-label="Library type">
        <button class:active={mode === 'symbols'} onclick={() => setMode('symbols')}>
          <Icon name="schematic" size={12} /> Symbols
        </button>
        <button class:active={mode === 'footprints'} onclick={() => setMode('footprints')}>
          <Icon name="pcb" size={12} /> Footprints
        </button>
      </div>
      <div class="lib-col-title">
        <span>{mode === 'symbols' ? 'Symbol libraries' : 'Footprint libraries'}</span>
        <span class="lib-col-count">{libraryList.length}</span>
      </div>
      <div class="lib-search">
        <span class="lib-search-icon"><Icon name="search" size={13} /></span>
        <input placeholder="Filter libraries…" bind:value={libraryFilter} />
      </div>
      <div class="lib-scroll">
        {#if loadingLibraries}
          <div class="lib-empty"><span class="lib-spinner"></span>Loading libraries…</div>
        {:else if !libraryList.length}
          <div class="lib-empty">
            <strong>No libraries</strong>
            {#if libraryFilter}Try a different filter.{:else}This project has no library tables or entries.{/if}
          </div>
        {:else}
          {#each libraryList as lib (lib.name)}
            <button
              class="lib-lib-row"
              class:active={selectedLibrary === lib.name}
              onclick={() => selectLibrary(lib.name)}
              title={lib.description || lib.name}
            >
              <span class="lib-lib-name">{lib.name}</span>
              <span class="lib-lib-count">
                {mode === 'symbols' ? lib.symbolCount ?? 0 : lib.footprintCount ?? 0}
              </span>
            </button>
          {/each}
        {/if}
      </div>
    </aside>

    <aside class="libcol libitems">
      <div class="lib-col-title">
        <span>{mode === 'symbols' ? 'Symbols' : 'Footprints'}</span>
        <span class="lib-col-count">
          {mode === 'symbols'
            ? `${filteredSymbols.length}/${symbolItems.length}`
            : `${filteredFootprints.length}/${footprintItems.length}`}
        </span>
      </div>
      <div class="lib-search">
        <span class="lib-search-icon"><Icon name="search" size={13} /></span>
        <input
          placeholder={mode === 'symbols' ? 'Filter symbols…' : 'Filter footprints…'}
          bind:value={itemFilter}
        />
      </div>
      <div class="lib-scroll">
        {#if loadingItems}
          <div class="lib-empty"><span class="lib-spinner"></span>Loading items…</div>
        {:else if !selectedLibrary}
          <div class="lib-empty">Choose a library on the left.</div>
        {:else if mode === 'symbols' && !filteredSymbols.length}
          <div class="lib-empty"><strong>No symbols</strong>{#if itemFilter}No match for this filter.{/if}</div>
        {:else if mode === 'footprints' && !filteredFootprints.length}
          <div class="lib-empty"><strong>No footprints</strong>{#if itemFilter}No match for this filter.{/if}</div>
        {:else if mode === 'symbols'}
          {#each filteredSymbols as item (item.name)}
            <button
              class="lib-item-row"
              class:active={selectedItem === item.name}
              onclick={() => selectItem(item.name)}
              title={item.description}
            >
              <span class="lib-item-name">{item.name}</span>
              <span class="lib-item-sub">
                {item.value}{#if item.value && item.pinCount} · {/if}{#if item.pinCount}{item.pinCount} pin{item.pinCount === 1 ? '' : 's'}{/if}
              </span>
            </button>
          {/each}
        {:else}
          {#each filteredFootprints as item (item.name)}
            <button
              class="lib-item-row"
              class:active={selectedItem === item.name}
              onclick={() => selectItem(item.name)}
              title={item.description}
            >
              <span class="lib-item-name">{item.name}</span>
              <span class="lib-item-sub">{item.padCount} pad{item.padCount === 1 ? '' : 's'} · {item.layer}</span>
            </button>
          {/each}
        {/if}
      </div>
    </aside>

    <main class="libmain">
      {#if preview}
        <LibraryPreview
          kind={mode === 'symbols' ? 'symbol' : 'footprint'}
          symbol={symbolPreview}
          footprint={footprintPreview}
          {resolvedTheme}
        />
        {#if loadingPreview}
          <div class="lib-loading-chip"><span class="lib-spinner small"></span>Loading…</div>
        {/if}
      {:else if loadingPreview || loadingItems}
        <div class="lib-main-state"><span class="lib-spinner"></span>Loading preview…</div>
      {:else if previewError}
        <div class="lib-main-state error"><Icon name="warning" size={18} />{previewError}</div>
      {:else if !selectedLibrary}
        <div class="lib-main-state">
          <Icon name="folder" size={22} />
          Choose a library and item to preview.
        </div>
      {:else}
        <div class="lib-main-state">
          <Icon name={mode === 'symbols' ? 'schematic' : 'pcb'} size={22} />
          Select a {mode === 'symbols' ? 'symbol' : 'footprint'} to preview it.
        </div>
      {/if}
    </main>

    <aside class="libcol libdetails">
      {#if symbolPreview}
        <div class="lib-detail-head">
          <div class="lib-detail-badges">
            <span class="lib-badge accent">{symbolPreview.library}</span>
            {#if symbolPreview.power}<span class="lib-badge">power</span>{/if}
            <span class="lib-badge">{symbolPreview.unitCount} unit{symbolPreview.unitCount === 1 ? '' : 's'}</span>
            <span class="lib-badge">{symbolPreview.pinCount} pin{symbolPreview.pinCount === 1 ? '' : 's'}</span>
          </div>
          <div class="lib-detail-title">{symbolPreview.name}</div>
          <button class="lib-copy-btn" onclick={copyFullName}>{copied ? 'Copied!' : 'Copy library:name'}</button>
        </div>
        <div class="lib-detail-scroll">
          {#if symbolPreview.properties.Description || symbolPreview.properties.ki_description}
            <p class="lib-desc">
              {symbolPreview.properties.Description || symbolPreview.properties.ki_description}
            </p>
          {/if}
          <section class="lib-section">
            <h3>Properties <span>{symbolProperties.length}</span></h3>
            <dl class="lib-props">
              {#each symbolProperties as [key, value] (key)}
                <dt>{key}</dt>
                <dd>
                  {#if /^https?:\/\//i.test(value)}
                    <a href={value} target="_blank" rel="noopener">{value}</a>
                  {:else if value}
                    {@render kicadHtmlText(value)}
                  {:else}
                    —
                  {/if}
                </dd>
              {/each}
            </dl>
          </section>
          <section class="lib-section">
            <h3>Pins <span>{symbolPreview.pins.length}</span></h3>
            <table class="lib-data-table">
              <thead><tr><th>Pin</th><th>Name</th><th>Type</th></tr></thead>
              <tbody>
                {#each symbolPreview.pins as pin (`${pin.number}:${pin.name}:${pin.x}:${pin.y}`)}
                  <tr>
                    <td class="mono">{pin.number || '—'}</td>
                    <td>{#if pin.name}{@render kicadHtmlText(pin.name)}{:else}—{/if}</td>
                    <td class="muted">{pin.kind}</td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </section>
        </div>
      {:else if footprintPreview}
        <div class="lib-detail-head">
          <div class="lib-detail-badges">
            <span class="lib-badge accent">{footprintPreview.library}</span>
            <span class="lib-badge">{footprintPreview.layer}</span>
            <span class="lib-badge">{footprintPreview.padCount} pad{footprintPreview.padCount === 1 ? '' : 's'}</span>
          </div>
          <div class="lib-detail-title">{footprintPreview.name}</div>
          <button class="lib-copy-btn" onclick={copyFullName}>{copied ? 'Copied!' : 'Copy library:name'}</button>
        </div>
        <div class="lib-detail-scroll">
          {#if footprintPreview.description}
            <p class="lib-desc">{footprintPreview.description}</p>
          {/if}
          {#if footprintTags.length}
            <div class="lib-tags">
              {#each footprintTags as tag (tag)}<span class="lib-tag">{tag}</span>{/each}
            </div>
          {/if}
          {#if footprintPreview.attributes.length}
            <section class="lib-section">
              <h3>Attributes</h3>
              <div class="lib-tags">
                {#each footprintPreview.attributes as attr (attr)}<span class="lib-tag">{attr}</span>{/each}
              </div>
            </section>
          {/if}
          <section class="lib-section">
            <h3>Layers <span>{footprintPreview.layers.length}</span></h3>
            <div class="lib-tags">
              {#each footprintPreview.layers as layer (layer)}<span class="lib-tag mono">{layer}</span>{/each}
            </div>
          </section>
          <section class="lib-section">
            <h3>Properties <span>{footprintProperties.length}</span></h3>
            <dl class="lib-props">
              {#each footprintProperties as [key, value] (key)}
                <dt>{key}</dt>
                <dd>{value || '—'}</dd>
              {/each}
            </dl>
          </section>
          <section class="lib-section">
            <h3>Pads <span>{footprintPreview.pads.length}</span></h3>
            <table class="lib-data-table">
              <thead><tr><th>Pad</th><th>Type</th><th>Shape</th><th>Size</th></tr></thead>
              <tbody>
                {#each footprintPreview.pads as pad, idx (`${idx}:${pad.number}:${pad.x}:${pad.y}`)}
                  <tr>
                    <td class="mono">{pad.number || '—'}</td>
                    <td class="muted">{pad.type}</td>
                    <td class="muted">{pad.shape}</td>
                    <td class="mono">{formatSize(pad.w, pad.h)}</td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </section>
        </div>
      {:else}
        <div class="lib-detail-empty">
          <Icon name="info" size={20} />
          <span>Select a symbol or footprint to inspect its properties, pins or pads.</span>
        </div>
      {/if}
    </aside>
  </div>
</div>

<style>
  .libpage {
    height: 100%;
    display: flex;
    flex-direction: column;
    background: radial-gradient(circle at 15% -10%, rgba(78, 163, 255, 0.1), transparent 36%), var(--bg);
    color: var(--text);
    overflow: hidden;
  }
  .libtopbar {
    flex: 0 0 52px;
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 0 14px;
    background: color-mix(in srgb, var(--panel) 88%, transparent);
    border-bottom: 1px solid var(--border);
    backdrop-filter: blur(14px);
    z-index: 5;
  }
  .libbrand {
    display: flex;
    align-items: center;
    gap: 9px;
    flex: 0 0 auto;
  }
  .libbrand-mark {
    width: 28px;
    height: 28px;
    border-radius: 8px;
    background: linear-gradient(145deg, #35c7ff, #3f7bff 55%, #9b6bff);
    box-shadow: 0 4px 14px rgba(63, 123, 255, 0.35);
    display: grid;
    place-items: center;
    color: white;
    font-weight: 800;
    font-size: 13px;
    letter-spacing: -0.04em;
  }
  .libbrand-name {
    font-size: 13.5px;
    font-weight: 700;
    line-height: 1.1;
  }
  .libbrand-sub {
    font-size: 9px;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--text-muted);
    margin-top: 2px;
  }
  .lib-project-picker {
    display: flex;
    align-items: center;
    gap: 7px;
    min-width: 0;
    flex: 1 1 320px;
    max-width: 520px;
  }
  .lib-project-picker label {
    font-size: 10px;
    font-weight: 600;
    color: var(--text-muted);
    text-transform: uppercase;
    letter-spacing: 0.05em;
    flex: 0 0 auto;
  }
  .lib-project-picker select {
    min-width: 0;
    width: 100%;
    height: 30px;
    padding: 0 24px 0 9px;
    background-color: var(--panel-2);
    border-color: var(--border);
    font-weight: 600;
    font-size: 11.5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .lib-stats {
    display: flex;
    flex-direction: column;
    gap: 1px;
    font-size: 9.5px;
    color: var(--text-muted);
    font-family: var(--mono);
    flex: 0 0 auto;
    white-space: nowrap;
  }
  .lib-stats strong {
    color: var(--text-dim);
  }
  .lib-top-actions {
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: 6px;
    flex: 0 0 auto;
  }
  .lib-link-btn {
    display: inline-flex;
    align-items: center;
    height: 28px;
    padding: 0 10px;
    border-radius: 7px;
    border: 1px solid var(--border);
    background: var(--panel-2);
    color: var(--text-dim);
    font-size: 11px;
    font-weight: 600;
    text-decoration: none;
    white-space: nowrap;
  }
  .lib-link-btn:hover {
    color: var(--text);
    border-color: var(--border-strong);
    background: var(--panel-3);
  }
  .lib-icon-btn {
    width: 30px;
    height: 30px;
    border-radius: 8px;
    display: grid;
    place-items: center;
    color: var(--text-dim);
    border: 1px solid transparent;
  }
  .lib-icon-btn:hover {
    color: var(--text);
    background: var(--hover);
    border-color: var(--border);
  }
  .liberror {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 6px 12px;
    background: rgba(255, 107, 116, 0.1);
    border-bottom: 1px solid rgba(255, 107, 116, 0.3);
    color: var(--red);
    font-size: 11px;
  }
  .liberror button {
    margin-left: auto;
    color: var(--red);
    opacity: 0.75;
    font-weight: 700;
  }
  .libbody {
    flex: 1 1 auto;
    min-height: 0;
    display: grid;
    grid-template-columns: 232px 268px minmax(0, 1fr) 302px;
  }
  .libcol {
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: color-mix(in srgb, var(--panel) 72%, transparent);
    border-right: 1px solid var(--border);
  }
  .libcol.libdetails {
    border-right: none;
    border-left: 1px solid var(--border);
  }
  .liblibs {
    padding: 9px 8px 0;
  }
  .libitems {
    padding: 9px 8px 0;
    background: color-mix(in srgb, var(--panel-2) 52%, transparent);
  }
  .lib-segmented {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 2px;
    padding: 2px;
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 8px;
    margin-bottom: 9px;
    flex: 0 0 auto;
  }
  .lib-segmented button {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 5px;
    height: 26px;
    border-radius: 6px;
    color: var(--text-dim);
    font-size: 10.5px;
    font-weight: 600;
  }
  .lib-segmented button:hover {
    color: var(--text);
    background: var(--hover);
  }
  .lib-segmented button.active {
    color: var(--accent-strong);
    background: var(--accent-soft);
    box-shadow: inset 0 0 0 1px var(--accent-border);
  }
  .lib-col-title {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 0 2px 7px;
    font-size: 9.5px;
    font-weight: 800;
    letter-spacing: 0.07em;
    text-transform: uppercase;
    color: var(--text-muted);
    flex: 0 0 auto;
  }
  .lib-col-count {
    font-family: var(--mono);
    font-size: 9px;
    font-weight: 600;
    letter-spacing: 0;
    color: var(--text-dim);
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 99px;
    padding: 0 5px;
  }
  .lib-search {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 8px;
    margin-bottom: 7px;
    border: 1px solid var(--border);
    border-radius: 7px;
    background: var(--input-bg);
    color: var(--text-muted);
  }
  .lib-search-icon {
    display: grid;
    place-items: center;
    flex: 0 0 auto;
  }
  .lib-search input {
    flex: 1 1 auto;
    min-width: 0;
    border: none;
    background: transparent;
    box-shadow: none;
    padding: 0;
    font-size: 11px;
    color: var(--text);
  }
  .lib-search input:focus {
    box-shadow: none;
    border: none;
  }
  .lib-scroll {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding-bottom: 8px;
  }
  .lib-lib-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 6px 7px;
    border-radius: 6px;
    border: 1px solid transparent;
    color: var(--text-dim);
    text-align: left;
    flex: 0 0 auto;
  }
  .lib-lib-row:hover {
    background: var(--hover);
    color: var(--text);
  }
  .lib-lib-row.active {
    background: var(--accent-soft);
    border-color: var(--accent-border);
    color: var(--text);
  }
  .lib-lib-name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: 11.5px;
    font-weight: 600;
  }
  .lib-lib-count {
    flex: 0 0 auto;
    font-family: var(--mono);
    font-size: 9px;
    color: var(--text-muted);
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 99px;
    padding: 0 4px;
  }
  .lib-item-row {
    display: flex;
    flex-direction: column;
    gap: 1px;
    padding: 5px 7px;
    border-radius: 6px;
    border: 1px solid transparent;
    text-align: left;
    color: var(--text-dim);
    flex: 0 0 auto;
  }
  .lib-item-row:hover {
    background: var(--hover);
    color: var(--text);
  }
  .lib-item-row.active {
    background: var(--accent-soft);
    border-color: var(--accent-border);
    color: var(--text);
  }
  .lib-item-name {
    font-family: var(--mono);
    font-size: 10.5px;
    font-weight: 600;
    color: inherit;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .lib-item-sub {
    font-size: 9.5px;
    color: var(--text-muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .libmain {
    position: relative;
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
    background: var(--bg);
  }
  .lib-main-state {
    flex: 1 1 auto;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 8px;
    padding: 24px;
    text-align: center;
    color: var(--text-muted);
    font-size: 12px;
  }
  .lib-main-state.error {
    color: var(--amber);
  }
  .lib-empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 4px;
    padding: 18px 8px;
    text-align: center;
    color: var(--text-muted);
    font-size: 10.5px;
    line-height: 1.4;
  }
  .lib-empty strong {
    color: var(--text-dim);
    font-size: 11px;
  }
  .lib-spinner {
    width: 16px;
    height: 16px;
    border-radius: 50%;
    border: 2px solid var(--border);
    border-top-color: var(--accent);
    animation: lib-spin 0.8s linear infinite;
    display: inline-block;
  }
  .lib-spinner.small {
    width: 11px;
    height: 11px;
    border-width: 1.5px;
  }
  @keyframes lib-spin {
    to {
      transform: rotate(360deg);
    }
  }
  .lib-loading-chip {
    position: absolute;
    top: 48px;
    left: 12px;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 8px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: color-mix(in srgb, var(--panel) 90%, transparent);
    color: var(--text-dim);
    font-size: 10px;
    pointer-events: none;
  }
  .libdetails {
    min-height: 0;
  }
  .lib-detail-head {
    flex: 0 0 auto;
    padding: 11px 12px 9px;
    border-bottom: 1px solid var(--border);
    background: var(--panel-2);
  }
  .lib-detail-badges {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    margin-bottom: 6px;
  }
  .lib-badge {
    display: inline-flex;
    align-items: center;
    padding: 1px 5px;
    border-radius: 5px;
    border: 1px solid var(--border);
    background: var(--panel);
    color: var(--text-dim);
    font-family: var(--mono);
    font-size: 9px;
    line-height: 1.35;
  }
  .lib-badge.accent {
    color: var(--accent-strong);
    border-color: var(--accent-border);
    background: var(--accent-soft);
  }
  .lib-detail-title {
    font-family: var(--mono);
    font-size: 12.5px;
    font-weight: 700;
    color: var(--text);
    overflow-wrap: anywhere;
    line-height: 1.3;
  }
  .lib-copy-btn {
    margin-top: 7px;
    height: 24px;
    padding: 0 8px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: var(--panel);
    color: var(--text-dim);
    font-size: 10px;
    font-weight: 600;
  }
  .lib-copy-btn:hover {
    color: var(--text);
    border-color: var(--border-strong);
    background: var(--panel-3);
  }
  .lib-detail-scroll {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    padding: 10px 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .lib-desc {
    margin: 0;
    font-size: 11px;
    line-height: 1.45;
    color: var(--text-dim);
    overflow-wrap: anywhere;
  }
  .lib-section h3 {
    margin: 0 0 5px;
    font-size: 9.5px;
    font-weight: 800;
    letter-spacing: 0.07em;
    text-transform: uppercase;
    color: var(--text-muted);
    display: flex;
    align-items: center;
    gap: 5px;
  }
  .lib-section h3 span {
    font-family: var(--mono);
    font-size: 9px;
    font-weight: 600;
    letter-spacing: 0;
    color: var(--text-dim);
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 99px;
    padding: 0 4px;
  }
  .lib-props {
    display: grid;
    grid-template-columns: minmax(70px, 34%) minmax(0, 1fr);
    gap: 3px 8px;
    margin: 0;
    font-size: 10px;
    line-height: 1.35;
  }
  .lib-props dt {
    color: var(--text-muted);
    overflow-wrap: anywhere;
  }
  .lib-props dd {
    margin: 0;
    color: var(--text-dim);
    font-family: var(--mono);
    font-size: 9.5px;
    overflow-wrap: anywhere;
  }
  .lib-props a {
    color: var(--accent-strong);
    text-decoration: none;
  }
  .lib-props a:hover {
    text-decoration: underline;
  }
  .lib-tags {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }
  .lib-tag {
    font-size: 9px;
    color: var(--text-dim);
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 5px;
    padding: 1px 5px;
  }
  .lib-tag.mono {
    font-family: var(--mono);
  }
  .lib-overline {
    text-decoration: overline;
  }
  .lib-data-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 10px;
  }
  .lib-data-table th {
    position: sticky;
    top: 0;
    background: var(--panel-2);
    color: var(--text-muted);
    font-size: 8.5px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    text-align: left;
    padding: 4px 5px;
    border-bottom: 1px solid var(--border);
    z-index: 1;
  }
  .lib-data-table td {
    padding: 3px 5px;
    border-bottom: 1px solid color-mix(in srgb, var(--border) 65%, transparent);
    color: var(--text-dim);
    vertical-align: top;
    overflow-wrap: anywhere;
  }
  .lib-data-table td.mono {
    font-family: var(--mono);
    font-size: 9.5px;
    color: var(--text);
  }
  .lib-data-table td.muted {
    color: var(--text-muted);
  }
  .lib-detail-empty {
    flex: 1 1 auto;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 8px;
    padding: 24px;
    text-align: center;
    color: var(--text-muted);
    font-size: 11px;
    line-height: 1.45;
  }

  @media (max-width: 1220px) {
    .libbody {
      grid-template-columns: 210px 240px minmax(0, 1fr) 260px;
    }
    .lib-stats {
      display: none;
    }
  }
  @media (max-width: 980px) {
    .libbody {
      grid-template-columns: 200px 230px minmax(0, 1fr);
    }
    .libdetails {
      display: none;
    }
    .libbrand-sub {
      display: none;
    }
  }
</style>
