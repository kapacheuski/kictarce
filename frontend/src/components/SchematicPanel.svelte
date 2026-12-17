<script lang="ts">
  import { onMount } from 'svelte';
  import { app } from '../lib/state.svelte';
  import { collectSchematicFields, type SchematicFieldInfo } from '../lib/schematicFields';
  import Icon from './Icon.svelte';

  const COLLAPSE_KEY = 'kv-sch-fields-collapsed';
  let collapsed = $state(false);
  let helpOpen = $state(false);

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

  const fields = $derived.by<SchematicFieldInfo[]>(() => collectSchematicFields(app.schScene));

  function isShown(info: SchematicFieldInfo): boolean {
    const explicit = app.schematicAppearance.fieldVisibility[info.name];
    if (explicit === true) return true;
    if (explicit === false) return false;
    return info.visibleCount > 0;
  }

  function setAll(visible: boolean) {
    const next: Record<string, boolean> = {};
    for (const info of fields) next[info.name] = visible;
    app.setSchematicFields(next);
  }

  function summary(info: SchematicFieldInfo): string {
    const bits: string[] = [`${info.count} part${info.count === 1 ? '' : 's'}`];
    if (info.hiddenCount > 0) {
      bits.push(info.visibleCount === 0 ? 'hidden in KiCad' : `${info.hiddenCount} hidden`);
    }
    return bits.join(' · ');
  }
</script>

<div class="panel-section">
  <div class="panel-section-header sch-panel-header">
    <button
      class="sch-header-toggle"
      onclick={toggleCollapsed}
      title={collapsed ? 'Expand schematic text fields' : 'Collapse schematic text fields'}
      aria-label={collapsed ? 'Expand schematic text fields' : 'Collapse schematic text fields'}
      aria-expanded={!collapsed}
    >
      <span class="collapse-btn sch-chevron" class:open={!collapsed}>
        <Icon name="chevron" size={11} />
      </span>
      <span class="panel-title">
        <Icon name="schematic" size={13} />
        Schematic Text &amp; Fields
      </span>
    </button>
    {#if fields.length}
      <span class="count">{fields.filter(isShown).length}/{fields.length}</span>
    {/if}
    <button
      class="collapse-btn sch-help-btn"
      class:active={helpOpen}
      onclick={() => (helpOpen = !helpOpen)}
      title="About schematic field visibility"
      aria-label="Schematic field visibility help"
      aria-expanded={helpOpen}
    >
      <Icon name="info" size={13} />
    </button>
  </div>
  {#if !collapsed}
    <div class="panel-body">
      {#if helpOpen}
        <div class="sch-help-box" role="note">
          Show or hide any component field present on this schematic, including custom fields like Manufacturer, MPN or Rev.
          Hidden KiCad fields become visible when switched on. Power symbols only show their value, never #PWR/#FLG
          references.
        </div>
      {/if}
      {#if !app.project}
        <div class="empty-state">No project selected.</div>
      {:else if !app.schScene}
        <div class="empty-state">No schematic loaded.</div>
      {:else if !fields.length}
        <div class="empty-state">No component fields on this sheet.</div>
      {:else}
        <div class="sch-field-actions">
          <button class="mini-btn" onclick={() => setAll(true)} title="Show every field, including KiCad-hidden ones">
            <Icon name="eye" size={12} /> Show all
          </button>
          <button class="mini-btn" onclick={() => setAll(false)} title="Hide all component fields">
            <Icon name="eye-off" size={12} /> Hide all
          </button>
          <button class="mini-btn" onclick={() => app.resetSchematicFields()} title="Restore KiCad default visibility (component references shown, power symbol references hidden)">
            <Icon name="refresh" size={12} /> Defaults
          </button>
        </div>
        <div class="sch-field-list" role="list" aria-label="Schematic component fields">
          {#each fields as info (info.name)}
            {@const shown = isShown(info)}
            <label class="sch-field-row" class:off={!shown} class:has-hidden={info.hiddenCount > 0}>
              <input
                type="checkbox"
                checked={shown}
                onchange={(e) => app.setSchematicFieldVisible(info.name, (e.currentTarget as HTMLInputElement).checked)}
              />
              <span class="sch-field-name">{info.name}</span>
              <span class="sch-field-meta" title={summary(info)}>
                {info.count}
                {#if info.hiddenCount > 0}
                  <span class="sch-field-hidden-tag" title="Some properties are marked hidden in KiCad">hidden</span>
                {/if}
              </span>
              <span class="sch-field-eye" title={shown ? 'Field visible' : 'Field hidden'}>
                <Icon name={shown ? 'eye' : 'eye-off'} size={12} />
              </span>
            </label>
          {/each}
        </div>
      {/if}
    </div>
  {/if}
</div>

<style>
  .sch-panel-header {
    padding: 6px 12px 6px 7px;
  }
  .sch-header-toggle {
    display: flex;
    align-items: center;
    gap: 2px;
    min-width: 0;
    flex: 1 1 auto;
    padding: 0;
    color: inherit;
    text-align: left;
  }
  .sch-header-toggle:hover .panel-title {
    color: var(--text);
  }
  .sch-chevron {
    width: 18px;
    height: 18px;
    flex: 0 0 auto;
    transform: rotate(0deg);
    transition: transform 120ms ease;
  }
  .sch-chevron.open {
    transform: rotate(90deg);
  }
  .sch-header-toggle .panel-title {
    gap: 5px;
  }
  .sch-help-btn {
    flex: 0 0 auto;
    width: 20px;
    height: 20px;
  }
  .sch-help-btn.active {
    color: var(--accent-strong);
    background: var(--accent-soft);
  }
  .sch-help-box {
    margin: 0 0 8px;
    padding: 7px 8px;
    border: 1px solid var(--border);
    border-radius: 7px;
    background: var(--panel-2);
    font-size: 10px;
    line-height: 1.45;
    color: var(--text-muted);
  }
  .sch-field-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
    margin-bottom: 8px;
  }
  .sch-field-actions .mini-btn {
    height: 23px;
    padding: 0 7px;
    font-size: 9.5px;
  }
  .sch-field-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
    max-height: 260px;
    overflow-y: auto;
  }
  .sch-field-row {
    display: flex;
    align-items: center;
    gap: 6px;
    min-height: 23px;
    padding: 2px 5px;
    border-radius: 5px;
    cursor: pointer;
    font-size: 10.5px;
    color: var(--text-dim);
  }
  .sch-field-row:hover {
    background: var(--hover);
    color: var(--text);
  }
  .sch-field-row.off {
    color: var(--text-muted);
    opacity: 0.68;
  }
  .sch-field-row input {
    width: 12px;
    height: 12px;
    margin: 0;
    flex: 0 0 auto;
    accent-color: var(--accent);
  }
  .sch-field-name {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-family: var(--mono);
    font-size: 10px;
  }
  .sch-field-meta {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    flex: 0 0 auto;
    font-size: 9px;
    color: var(--text-muted);
  }
  .sch-field-hidden-tag {
    padding: 0 4px;
    border-radius: 3px;
    border: 1px solid var(--border);
    font-size: 8px;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: var(--text-muted);
  }
  .sch-field-eye {
    display: grid;
    place-items: center;
    flex: 0 0 auto;
    color: var(--text-muted);
  }
  .sch-field-row:not(.off) .sch-field-eye {
    color: var(--accent-strong);
  }
</style>
