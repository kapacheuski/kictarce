<script lang="ts">
  import { app } from '../lib/state.svelte';
  import { auth } from '../lib/auth.svelte';
  import Icon from './Icon.svelte';
  import UserMenu from './UserMenu.svelte';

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

  type PickerOption = { id: string; title: string; starred: boolean; current?: boolean };

  const pickerOptions = $derived.by<PickerOption[]>(() => {
    const out: PickerOption[] = [];
    const seen = new Set<string>();
    if (app.projectId && !app.isStarred(app.projectId)) {
      const cur = app.projects.find((p) => p.id === app.projectId) || app.project;
      out.push({ id: app.projectId, title: cur?.title || app.projectId, starred: false, current: true });
      seen.add(app.projectId);
    }
    for (const p of app.projects) {
      if (!app.isStarred(p.id) || seen.has(p.id)) continue;
      out.push({ id: p.id, title: p.title || p.id, starred: true });
      seen.add(p.id);
    }
    if (app.projectId && app.isStarred(app.projectId) && !seen.has(app.projectId)) {
      const cur = app.project || app.projects.find((p) => p.id === app.projectId);
      out.push({ id: app.projectId, title: cur?.title || app.projectId, starred: true });
    }
    return out;
  });

  function optionLabel(p: PickerOption): string {
    return `${p.starred ? '★ ' : ''}${p.title} — ${p.id}${p.current ? ' (current)' : ''}`;
  }

  function openLibraryWindow() {
    const params = new URLSearchParams();
    if (app.projectId) params.set('project', app.projectId);
    const qs = params.toString();
    window.open(`/library${qs ? `?${qs}` : ''}`, '_blank', 'noopener');
  }

  function onProjectChange(e: Event) {
    const select = e.currentTarget as HTMLSelectElement;
    const value = select.value;
    if (value === '__browse__') {
      select.value = app.projectId;
      app.openProjectBrowser();
      return;
    }
    if (value === '__import__') {
      select.value = app.projectId;
      app.openImportDialog();
      return;
    }
    if (value && value !== app.projectId) app.openProject(value);
  }
</script>

<header class="topbar">
  <div class="brand">
    <div class="brand-mark">KT</div>
    <div>
      <div class="brand-name">KicTarce</div>
      <div class="brand-sub">Schematic · PCB · Live</div>
    </div>
  </div>

  <div class="project-picker">
    <select class="project-select" value={app.projectId} onchange={onProjectChange} title="Starred projects — choose Browse to open another">
      {#if !app.projects.length && !app.projectId}
        <option value="">{app.projectsLoading ? 'Loading projects…' : 'No projects found'}</option>
      {/if}
      {#if !pickerOptions.length && app.projects.length}
        <option value="">No starred projects</option>
      {/if}
      {#each pickerOptions as p (p.id)}
        <option value={p.id}>{optionLabel(p)}</option>
      {/each}
      <option value="__browse__">Browse projects…</option>
      {#if auth.canImport}
        <option value="__import__">Add project (Git / ZIP)…</option>
      {/if}
    </select>
    <button
      class="icon-btn project-tool-btn"
      onclick={() => app.openProjectBrowser()}
      title="Browse all projects"
      aria-label="Browse all projects"
    >
      <Icon name="folder" size={15} />
    </button>
    {#if auth.canImport}
      <button
        class="icon-btn project-tool-btn"
        onclick={() => app.openImportDialog()}
        title="Add project from Git or ZIP"
        aria-label="Add project from Git or ZIP"
      >
        <Icon name="plus" size={15} />
      </button>
    {/if}
    {#if app.projectId}
      <button
        class="icon-btn project-tool-btn star-btn"
        class:active={app.isStarred(app.projectId)}
        onclick={() => app.toggleStarProject(app.projectId)}
        title={app.isStarred(app.projectId) ? 'Remove current project from starred fast menu' : 'Star current project for fast menu'}
        aria-label={app.isStarred(app.projectId) ? 'Unstar current project' : 'Star current project'}
        aria-pressed={app.isStarred(app.projectId)}
      >
        <Icon name="star" size={15} filled={app.isStarred(app.projectId)} />
      </button>
    {/if}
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
    <button class:active={app.viewMode === '3d' || (app.viewMode === 'split' && app.split3d)} onclick={() => app.toggle3d()} title={app.viewMode === 'split' ? 'Show the 3D board under the PCB (4)' : '3D board view (4)'} disabled={!!app.project && !app.project.board}>
      <Icon name="cube" size={13} /> 3D
    </button>
  </div>

  <div class="topbar-actions">
    <button
      class="icon-btn text"
      onclick={openLibraryWindow}
      title="Explore KiCad symbols and footprints in a new window"
    >
      <Icon name="library" size={14} />
      Library
    </button>
    {#if auth.canImport}
      <button
        class="icon-btn text"
        onclick={() => app.openGithubDialog()}
        title="GitHub connection and repository sync"
      >
        <Icon name="github" size={14} />
        GitHub
      </button>
    {/if}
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
    <UserMenu />
  </div>
</header>
