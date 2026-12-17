<script lang="ts">
  import { app } from '../lib/state.svelte';
  import Icon from './Icon.svelte';
  import NetsPanel from './NetsPanel.svelte';
  import InspectorPanel from './InspectorPanel.svelte';
  import BomPanel from './BomPanel.svelte';
  import StackupPanel from './StackupPanel.svelte';

  const tabs = [
    { id: 'nets', label: 'Nets', icon: 'net' },
    { id: 'bom', label: 'BOM', icon: 'bom' },
    { id: 'stackup', label: 'Stackup', icon: 'stackup' },
  ] as const;

  const netCount = $derived(app.pcbScene?.nets.length ?? app.schScene?.nets.length ?? 0);
</script>

<aside
  class="sidebar right"
  class:collapsed={!app.sidebarRight}
  style={`width: ${app.rightWidth}px; flex-basis: ${app.rightWidth}px;`}
>
  <div class="right-top">
    <div class="tabs" role="tablist">
      {#each tabs as tab (tab.id)}
        <button
          class="tab-btn"
          class:active={app.rightTab === tab.id}
          role="tab"
          aria-selected={app.rightTab === tab.id}
          onclick={() => app.openRightTab(tab.id)}
        >
          <Icon name={tab.icon} size={13} />
          <span>{tab.label}</span>
          {#if tab.id === 'nets' && netCount}
            <span class="badge">{netCount}</span>
          {/if}
        </button>
      {/each}
    </div>

    <div class="right-content">
      {#if app.rightTab === 'nets'}
        <NetsPanel />
      {:else if app.rightTab === 'bom'}
        <BomPanel />
      {:else if app.rightTab === 'stackup'}
        <StackupPanel />
      {/if}
    </div>
  </div>

  <div
    class="inspector-resizer"
    class:hidden={!app.inspectorExpanded}
    role="separator"
    aria-orientation="horizontal"
    aria-label="Resize inspector panel"
    title="Drag to resize inspector · double-click to reset"
    onpointerdown={(e) => app.startInspectorResize(e)}
    ondblclick={() => app.resetInspectorHeight()}
  ></div>

  <section
    class="inspector-pane"
    class:collapsed={!app.inspectorExpanded}
    style={app.inspectorExpanded ? `height: ${app.inspectorHeight}px; flex-basis: ${app.inspectorHeight}px;` : ''}
  >
    <button
      class="inspector-pane-header"
      onclick={() => app.toggleInspector()}
      aria-expanded={app.inspectorExpanded}
      title={app.inspectorExpanded ? 'Collapse inspector' : 'Expand inspector'}
    >
      <span class="inspector-pane-title">
        <Icon name="inspector" size={13} />
        <span>Inspector</span>
        {#if app.selection}
          <span class="inspector-sel-badge">{app.selection.title}</span>
        {:else}
          <span class="inspector-hint">no selection</span>
        {/if}
      </span>
      <span class="inspector-pane-chevron" class:open={app.inspectorExpanded}>
        <Icon name="chevron" size={11} />
      </span>
    </button>
    {#if app.inspectorExpanded}
      <div class="inspector-pane-content">
        <InspectorPanel />
      </div>
    {/if}
  </section>
</aside>
