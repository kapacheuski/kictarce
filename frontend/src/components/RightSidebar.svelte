<script lang="ts">
  import { app } from '../lib/state.svelte';
  import Icon from './Icon.svelte';
  import NetsPanel from './NetsPanel.svelte';
  import InspectorPanel from './InspectorPanel.svelte';
  import BomPanel from './BomPanel.svelte';
  import StackupPanel from './StackupPanel.svelte';

  const tabs = [
    { id: 'nets', label: 'Nets', icon: 'net' },
    { id: 'inspector', label: 'Inspector', icon: 'inspector' },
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
    {:else if app.rightTab === 'inspector'}
      <InspectorPanel />
    {:else if app.rightTab === 'bom'}
      <BomPanel />
    {:else if app.rightTab === 'stackup'}
      <StackupPanel />
    {/if}
  </div>
</aside>
