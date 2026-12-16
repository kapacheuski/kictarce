<script lang="ts">
  import { app } from '../lib/state.svelte';
  import Icon from './Icon.svelte';

  function cycleTheme() {
    const order = ['dark', 'light', 'system'] as const;
    const idx = order.indexOf(app.themeMode);
    app.setTheme(order[(idx + 1) % order.length]);
  }

  const liveText = $derived.by(() => {
    if (app.saving) return 'Updating…';
    if (app.liveStatus === 'reconnecting') return 'Reconnecting';
    if (app.liveStatus === 'connecting') return 'Connecting';
    if (app.liveStatus === 'offline') return 'Offline';
    return 'Live';
  });

  function onProjectChange(e: Event) {
    const value = (e.currentTarget as HTMLSelectElement).value;
    if (value && value !== app.projectId) app.openProject(value);
  }
</script>

<header class="topbar">
  <div class="brand">
    <div class="brand-mark">KV</div>
    <div>
      <div class="brand-name">KiCad Viewer</div>
      <div class="brand-sub">Schematic · PCB · Live</div>
    </div>
  </div>

  <div class="project-picker">
    <select class="project-select" value={app.projectId} onchange={onProjectChange} title="Select project">
      {#if !app.projects.length}
        <option value="">No projects found</option>
      {/if}
      {#each app.projects as p (p.id)}
        <option value={p.id}>{p.title || p.id} — {p.id}</option>
      {/each}
    </select>
    {#if app.revision}
      <span class="rev-badge" title="Schematic revision">{app.revision}</span>
    {/if}
  </div>

  <button class="topbar-search" onclick={() => (app.commandOpen = true)} title="Search nets, references, commands">
    <Icon name="search" size={14} />
    <span>Search nets, refs, commands…</span>
    <kbd>⌘K</kbd>
  </button>

  <div class="view-switch" role="group" aria-label="View mode">
    <button class:active={app.viewMode === 'schematic'} onclick={() => app.setViewMode('schematic')} title="Schematic only (1)">
      <Icon name="schematic" size={13} /> Schematic
    </button>
    <button class:active={app.viewMode === 'split'} onclick={() => app.setViewMode('split')} title="Synchronized split view (2)">
      <Icon name="split" size={13} /> Split
    </button>
    <button class:active={app.viewMode === 'pcb'} onclick={() => app.setViewMode('pcb')} title="PCB only (3)">
      <Icon name="pcb" size={13} /> PCB
    </button>
  </div>

  <div class="topbar-actions">
    <div class="live-pill" class:saving={app.saving} title={`Realtime: ${liveText}`}>
      <span class="live-dot {app.liveStatus}"></span>
      <span>{liveText}</span>
    </div>
    <button class="icon-btn" class:active={app.sidebarLeft} onclick={() => app.toggleSidebar('left')} title="Toggle left sidebar">
      <Icon name="panel" size={16} />
    </button>
    <button class="icon-btn" class:active={app.sidebarRight} onclick={() => app.toggleSidebar('right')} title="Toggle right sidebar">
      <Icon name="panel" size={16} />
    </button>
    <button
      class="icon-btn"
      onclick={cycleTheme}
      title={`Theme: ${app.themeMode} (click to cycle)`}
    >
      <Icon name={app.resolvedTheme === 'dark' ? 'moon' : 'sun'} size={15} />
    </button>
    <button class="icon-btn" onclick={() => (app.showShortcuts = true)} title="Keyboard shortcuts (?)">
      <Icon name="keyboard" size={16} />
    </button>
  </div>
</header>
