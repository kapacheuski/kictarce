<script lang="ts">
  import { onMount } from 'svelte';
  import { app } from '../lib/state.svelte';
  import { BUILTIN_PRESETS } from '../lib/presets';
  import { cssColorToHex } from '../lib/theme';
  import type { PcbLayer } from '../lib/types';
  import Icon from './Icon.svelte';

  const COLLAPSE_KEY = 'kv-pcb-layers-collapsed';
  let collapsed = $state(false);

  onMount(() => {
    try {
      const raw = localStorage.getItem(COLLAPSE_KEY);
      if (raw != null) collapsed = raw === '1';
    } catch {}
  });

  function toggleCollapsed() {
    collapsed = !collapsed;
    try {
      localStorage.setItem(COLLAPSE_KEY, collapsed ? '1' : '0');
    } catch {}
  }

  let presetNameInput = $state('');
  let fileInput: HTMLInputElement | undefined = $state();

  const GROUP_ORDER = [
    { id: 'copper', label: 'Copper' },
    { id: 'silkscreen', label: 'Silkscreen' },
    { id: 'mask', label: 'Solder mask' },
    { id: 'paste', label: 'Solder paste' },
    { id: 'mechanical', label: 'Mechanical' },
    { id: 'fabrication', label: 'Fabrication' },
    { id: 'documentation', label: 'Documentation' },
    { id: 'adhesive', label: 'Adhesive' },
    { id: 'user', label: 'User' },
  ];

  const groups = $derived.by(() => {
    const layers = app.pcbScene?.layers ?? [];
    return GROUP_ORDER.map((g) => ({
      ...g,
      // Display top layer first (physical top-to-bottom order), while the
      // renderer keeps drawing bottom-to-top using each layer's order value.
      layers: layers
        .filter((l) => l.group === g.id)
        .sort((a, b) => b.order - a.order),
    })).filter((g) => g.layers.length > 0);
  });

  const presetOptions = $derived.by(() => {
    const builtin = BUILTIN_PRESETS.map((p) => ({ id: p.id, label: p.label }));
    const users = Object.keys(app.userPresets).map((id) => ({ id, label: `${id} (saved)` }));
    return [...builtin, ...users];
  });

  const boardView = $derived(app.boardView);

  const currentPreset = $derived.by(() => {
    const name = app.pcbAppearance.presetName;
    if (presetOptions.some((p) => p.id === name)) return name;
    return '__custom__';
  });

  function groupVisible(layers: PcbLayer[]): boolean {
    return layers.every((l) => app.pcbAppearance.layerStates[l.technicalName]?.visible);
  }

  function groupVisibleCount(layers: PcbLayer[]): number {
    return layers.filter((l) => app.pcbAppearance.layerStates[l.technicalName]?.visible).length;
  }

  function layerState(tech: string, fallback: PcbLayer) {
    return app.pcbAppearance.layerStates[tech] ?? { visible: fallback.visible, color: fallback.color, opacity: fallback.opacity };
  }

  function onPresetChange(e: Event) {
    const value = (e.currentTarget as HTMLSelectElement).value;
    if (!value || value === '__custom__') return;
    if (app.userPresets[value]) app.applyUserPreset(value);
    else app.applyPreset(value);
  }

  function savePreset() {
    if (!presetNameInput.trim()) return;
    app.saveUserPreset(presetNameInput);
    presetNameInput = '';
  }

  function exportPresets() {
    const blob = new Blob([app.exportUserPresetsJson()], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'kictarce-layer-presets.json';
    a.click();
    URL.revokeObjectURL(url);
  }

  async function importPresets(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      app.importUserPresetsJson(text);
    } finally {
      input.value = '';
    }
  }
</script>

<div class="panel-section">
  <div class="panel-section-header pcb-panel-header">
    <button
      class="pcb-header-toggle"
      onclick={toggleCollapsed}
      title={collapsed ? 'Expand PCB layers and appearance' : 'Collapse PCB layers and appearance'}
      aria-label={collapsed ? 'Expand PCB layers and appearance' : 'Collapse PCB layers and appearance'}
      aria-expanded={!collapsed}
    >
      <span class="collapse-btn pcb-chevron" class:open={!collapsed}>
        <Icon name="chevron" size={11} />
      </span>
      <span class="panel-title">
        <Icon name="layers" size={13} />
        PCB Layers &amp; Appearance
      </span>
    </button>
    {#if app.pcbScene}
      <span class="count" style="font-family: var(--mono); font-size: 9.5px; color: var(--text-muted);">
        {boardView.toUpperCase()}
      </span>
    {/if}
  </div>
  {#if !collapsed}
  <div class="panel-body">
    {#if !app.pcbScene}
      <div class="empty-state">No PCB board in this project.</div>
    {:else}
      <div class="appearance-toolbar">
        <div class="field-row">
          <label for="layer-preset-select">Preset</label>
          <select id="layer-preset-select" value={currentPreset} onchange={onPresetChange}>
            {#if currentPreset === '__custom__'}
              <option value="__custom__">Custom</option>
            {/if}
            {#each presetOptions as opt (opt.id)}
              <option value={opt.id}>{opt.label}</option>
            {/each}
          </select>
        </div>
        <div class="preset-actions">
          <input
            type="text"
            placeholder="Save preset name…"
            bind:value={presetNameInput}
            onkeydown={(e) => {
              if (e.key === 'Enter') savePreset();
            }}
          />
          <button onclick={savePreset} disabled={!presetNameInput.trim()}>Save</button>
          <button onclick={exportPresets} title="Export saved presets as JSON">
            <Icon name="download" size={12} />
          </button>
          <button onclick={() => fileInput?.click()} title="Import presets JSON">
            <Icon name="upload" size={12} />
          </button>
          <input type="file" accept="application/json" bind:this={fileInput} onchange={importPresets} style="display:none" />
        </div>
        {#if Object.keys(app.userPresets).length}
          <div class="user-push">
            {#each Object.keys(app.userPresets) as name (name)}
              <span class="user-preset-chip" class:active={app.pcbAppearance.presetName === name}>
                <button style="padding:0;border:none;background:none;color:inherit;font:inherit;" onclick={() => app.applyUserPreset(name)} title={`Apply ${name}`}>
                  {name}
                </button>
                <button onclick={() => app.deleteUserPreset(name)} title={`Delete ${name}`}>×</button>
              </span>
            {/each}
          </div>
        {/if}

        <div class="field-row" style="justify-content: space-between;">
          <div class="segmented" role="group" aria-label="Board view">
            <button
              class:active={boardView === 'top'}
              onclick={() => app.setBoardView('top')}
              title="Top side"
            >Top</button>
            <button
              class:active={boardView === 'bottom'}
              onclick={() => app.setBoardView('bottom')}
              title="Bottom side (unmirrored)"
            >Bottom</button>
            <button
              class:active={boardView === 'flip'}
              onclick={() => app.setBoardView('flip')}
              title="Flipped board: bottom side mirrored"
            >Flip</button>
          </div>
          <button
            class="mini-btn"
            class:active={app.pcbAppearance.highContrast}
            title="Dim layers on the opposite side"
            onclick={() => app.setHighContrast(!app.pcbAppearance.highContrast)}
          >
            Contrast
          </button>
        </div>

        <div class="field-row" style="justify-content: space-between;">
          <span style="font-size: 11px; color: var(--text-dim);">Zones</span>
          <div class="segmented" role="group" aria-label="Zone display mode">
            <button class:active={app.pcbAppearance.zoneMode === 'filled'} onclick={() => app.setZoneMode('filled')}>Filled</button>
            <button class:active={app.pcbAppearance.zoneMode === 'outline'} onclick={() => app.setZoneMode('outline')}>Outline</button>
            <button class:active={app.pcbAppearance.zoneMode === 'hidden'} onclick={() => app.setZoneMode('hidden')}>Hidden</button>
          </div>
        </div>
      </div>

      <div class="layer-groups-head">
        <div class="sub-group-title">Layer groups</div>
        {#if app.pcbAppearance.activeLayer}
          <span class="focus-chip" title="Other layers are dimmed (strength: Dim slider in the toolbar)">
            Focus: {app.pcbScene?.layers.find((l) => l.technicalName === app.pcbAppearance.activeLayer)?.name ?? app.pcbAppearance.activeLayer}
          </span>
          <button class="mini-btn focus-clear" onclick={() => app.clearActiveLayer()} title="Clear layer focus (stop dimming other layers)">
            Clear
          </button>
        {/if}
      </div>
      <div class="layer-groups">
        {#each groups as group (group.id)}
          {@const collapsed = !!app.pcbAppearance.collapsedGroups[group.id]}
          {@const allVisible = groupVisible(group.layers)}
          <div class="layer-group">
            <div class="layer-group-header">
              <button
                class="chev {collapsed ? '' : 'open'}"
                style="transform: rotate({collapsed ? 0 : 90}deg)"
                onclick={() => app.toggleGroupCollapsed(group.id)}
                title={collapsed ? 'Expand group' : 'Collapse group'}
              >
                <Icon name="chevron" size={10} />
              </button>
              <span class="g-name">{group.label}</span>
              <span class="count">{groupVisibleCount(group.layers)}/{group.layers.length}</span>
              <button
                class="eye-btn"
                class:on={allVisible}
                onclick={() => app.toggleGroupVisibility(group.id)}
                title={allVisible ? `Hide all ${group.label}` : `Show all ${group.label}`}
              >
                <Icon name={allVisible ? 'eye' : 'eye-off'} size={13} />
              </button>
            </div>
            {#if !collapsed}
              <div class="layer-rows">
                {#each group.layers as layer (layer.technicalName)}
                  {@const st = layerState(layer.technicalName, layer)}
                  {@const isActive = app.pcbAppearance.activeLayer === layer.technicalName}
                  <div
                    class="layer-row"
                    class:dim={!st.visible}
                    class:active-layer={isActive}
                    title={`${layer.name} — ${layer.technicalName}`}
                  >
                    <button
                      class="eye-btn"
                      class:on={st.visible}
                      onclick={() => app.setLayerVisible(layer.technicalName, !st.visible)}
                      title={st.visible ? 'Hide layer' : 'Show layer'}
                    >
                      <Icon name={st.visible ? 'eye' : 'eye-off'} size={12} />
                    </button>
                    <span class="swatch" style={`background: ${cssColorToHex(st.color, layer.color)};`}>
                      <input
                        type="color"
                        value={cssColorToHex(st.color, layer.color)}
                        onchange={(e) => app.setLayerColor(layer.technicalName, (e.currentTarget as HTMLInputElement).value)}
                        title="Layer color"
                      />
                    </span>
                    <button
                      class="l-name"
                      onclick={() => app.activateLayer(layer.technicalName)}
                      title={isActive ? 'Clear focus (click again)' : st.visible ? 'Focus layer: bring to top and dim the others' : 'Show and focus layer: bring to top and dim the others'}
                    >
                      <span class="plain">{layer.name}</span>
                      {#if layer.name !== layer.technicalName}
                        <span class="tech">{layer.technicalName}</span>
                      {/if}
                    </button>
                    <input
                      type="range"
                      min="0"
                      max="100"
                      value={Math.round(st.opacity * 100)}
                      oninput={(e) => app.setLayerOpacity(layer.technicalName, Number((e.currentTarget as HTMLInputElement).value) / 100)}
                      title={`Layer opacity: ${Math.round(st.opacity * 100)}%`}
                    />
                  </div>
                {/each}
              </div>
            {/if}
          </div>
        {/each}
      </div>

      <div class="sub-group-title">Object opacity</div>
      <div class="opacity-grid">
        {#each [['tracks', 'Tracks'], ['vias', 'Vias'], ['pads', 'Pads'], ['zones', 'Zones']] as [key, label] (key)}
          <div class="opacity-control">
            <div class="top">
              <span>{label}</span>
              <span>{Math.round(app.pcbAppearance.objectOpacity[key as keyof typeof app.pcbAppearance.objectOpacity] * 100)}%</span>
            </div>
            <input
              type="range"
              min="0"
              max="100"
              value={Math.round(app.pcbAppearance.objectOpacity[key as keyof typeof app.pcbAppearance.objectOpacity] * 100)}
              oninput={(e) => app.setObjectOpacity(key as any, Number((e.currentTarget as HTMLInputElement).value) / 100)}
            />
          </div>
        {/each}
      </div>

      <div class="sub-group-title">Visibility filters</div>
      <div class="filter-grid">
        {#each [['references', 'References'], ['values', 'Values'], ['footprintText', 'Footprint text'], ['hiddenText', 'Hidden text'], ['trackNetNames', 'Track & pad net names']] as [key, label] (key)}
          <label class="check-row">
            <input
              type="checkbox"
              checked={app.pcbAppearance.filters[key as keyof typeof app.pcbAppearance.filters]}
              onchange={(e) => app.setFilter(key as any, (e.currentTarget as HTMLInputElement).checked)}
            />
            {label}
          </label>
        {/each}
      </div>
    {/if}
  </div>
  {/if}
</div>

<style>
  .pcb-panel-header {
    padding: 6px 12px 6px 7px;
  }
  .pcb-header-toggle {
    display: flex;
    align-items: center;
    gap: 2px;
    min-width: 0;
    flex: 1 1 auto;
    padding: 0;
    color: inherit;
    text-align: left;
  }
  .pcb-header-toggle:hover .panel-title {
    color: var(--text);
  }
  .pcb-chevron {
    width: 18px;
    height: 18px;
    flex: 0 0 auto;
    transform: rotate(0deg);
    transition: transform 120ms ease;
  }
  .pcb-chevron.open {
    transform: rotate(90deg);
  }
  .pcb-header-toggle .panel-title {
    gap: 5px;
  }
  .layer-groups-head {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .focus-chip {
    margin: 9px 0 5px auto;
    font-size: 10px;
    color: var(--accent);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
  }
  .focus-clear {
    margin: 9px 0 5px;
    height: 20px;
    padding: 0 7px;
    font-size: 10px;
  }
</style>
