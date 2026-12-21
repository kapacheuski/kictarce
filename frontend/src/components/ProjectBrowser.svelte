<script lang="ts">
  import { onMount, tick, untrack } from 'svelte';
  import { app } from '../lib/state.svelte';
  import { auth } from '../lib/auth.svelte';
  import Icon from './Icon.svelte';
  import type { ProjectDetail } from '../lib/types';

  // The main viewer uses the defaults (app state). Other pages (the library
  // explorer) pass their own project list, current id and callbacks.
  interface Props {
    projects?: ProjectDetail[];
    currentId?: string;
    onOpen?: (projectId: string) => void;
    onClose?: () => void;
    onRefresh?: () => void;
    isStarred?: (projectId: string) => boolean;
    toggleStar?: (projectId: string) => void;
    showImport?: boolean;
    description?: string;
    openLabel?: string;
    loading?: boolean;
  }
  let {
    projects = undefined,
    currentId = undefined,
    onOpen = undefined,
    onClose = undefined,
    onRefresh = undefined,
    isStarred = undefined,
    toggleStar = undefined,
    showImport = true,
    description = 'Select a project to open, or star it to add it to the fast project menu.',
    openLabel = 'Open project',
    loading = false,
  }: Props = $props();

  const list = $derived(projects ?? app.projects);
  const current = $derived(currentId ?? app.projectId);
  const starred = (id: string) => (isStarred ? isStarred(id) : app.isStarred(id));
  const toggle = (id: string) => (toggleStar ? toggleStar(id) : app.toggleStarProject(id));
  const close = () => (onClose ? onClose() : app.closeProjectBrowser());
  const refresh = () => (onRefresh ? onRefresh() : app.openProjectBrowser());

  interface FolderNode {
    kind: 'folder';
    name: string;
    path: string;
    folders: FolderNode[];
    projects: ProjectDetail[];
    count: number;
  }

  type TreeRow =
    | { kind: 'folder'; path: string; name: string; depth: number; count: number; open: boolean }
    | { kind: 'project'; project: ProjectDetail; depth: number };

  function makeFolder(name: string, path: string): FolderNode {
    return { kind: 'folder', name, path, folders: [], projects: [], count: 0 };
  }

  function sortFolder(folder: FolderNode): number {
    folder.folders.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
    folder.projects.sort((a, b) => (a.title || a.id).localeCompare(b.title || b.id, undefined, { numeric: true }));
    folder.count = folder.projects.length + folder.folders.reduce((sum, child) => sum + sortFolder(child), 0);
    return folder.count;
  }

  function buildTree(projects: ProjectDetail[]): FolderNode {
    const root = makeFolder('', '');
    const folders = new Map<string, FolderNode>([['', root]]);
    for (const project of projects) {
      const parts = project.id.split('/').filter(Boolean);
      if (parts.length <= 1) {
        root.projects.push(project);
        continue;
      }
      let parent = root;
      let acc = '';
      for (const part of parts.slice(0, -1)) {
        acc = acc ? `${acc}/${part}` : part;
        let folder = folders.get(acc);
        if (!folder) {
          folder = makeFolder(part, acc);
          folders.set(acc, folder);
          parent.folders.push(folder);
        }
        parent = folder;
      }
      parent.projects.push(project);
    }
    sortFolder(root);
    return root;
  }

  function filterTree(folder: FolderNode, q: string): FolderNode | null {
    const folderMatches = folder.name.toLowerCase().includes(q) || folder.path.toLowerCase().includes(q);
    if (folderMatches) return folder;
    const subFolders = folder.folders
      .map((child) => filterTree(child, q))
      .filter((child): child is FolderNode => child != null);
    const projects = folder.projects.filter((p) =>
      `${p.title || ''} ${p.id} ${p.rev || ''} ${p.revision || ''}`.toLowerCase().includes(q),
    );
    if (!subFolders.length && !projects.length) return null;
    return {
      kind: 'folder',
      name: folder.name,
      path: folder.path,
      folders: subFolders,
      projects,
      count: projects.length + subFolders.reduce((sum, f) => sum + f.count, 0),
    };
  }

  const fullTree = $derived(buildTree(list));
  let query = $state('');
  const isSearching = $derived(!!query.trim());
  const filteredTree = $derived.by(() => {
    const q = query.trim().toLowerCase();
    return q ? filterTree(fullTree, q) : fullTree;
  });
  let expanded = $state<Record<string, boolean>>({});
  let selectedId = $state('');
  let searchEl: HTMLInputElement | undefined = $state();
  const selected = $derived(list.find((p) => p.id === selectedId) || null);

  const rows = $derived.by<TreeRow[]>(() => {
    const out: TreeRow[] = [];
    const walk = (folder: FolderNode, depth: number) => {
      for (const child of folder.folders) {
        const open = expanded[child.path] ?? isSearching;
        out.push({ kind: 'folder', path: child.path, name: child.name, depth, count: child.count, open });
        if (open) walk(child, depth + 1);
      }
      for (const project of folder.projects) {
        out.push({ kind: 'project', project, depth });
      }
    };
    if (filteredTree) walk(filteredTree, 0);
    return out;
  });

  function toggleFolder(path: string) {
    const open = expanded[path] ?? isSearching;
    expanded = { ...expanded, [path]: !open };
  }

  function projectMeta(project: ProjectDetail): string {
    if (project.error) return 'parse error';
    const bits: string[] = [];
    if (project.rev) bits.push(`rev ${project.rev}`);
    if (project.counts?.sheets) bits.push(`${project.counts.sheets} sheet${project.counts.sheets === 1 ? '' : 's'}`);
    if (project.board) bits.push('PCB');
    return bits.join(' · ');
  }

  function openProject(project: ProjectDetail) {
    if (project.error) return;
    if (project.id === current) {
      close();
      return;
    }
    close();
    if (onOpen) onOpen(project.id);
    else void app.openProject(project.id);
  }

  // Expand the top-level folders and the paths to the current/starred
  // projects. Runs once the project list is available (it may still be
  // loading when the dialog opens).
  let expandedInitialized = false;
  function initExpanded() {
    const init: Record<string, boolean> = {};
    for (const folder of fullTree.folders) init[folder.path] = true;
    const expandAncestors = (projectId: string) => {
      const parts = projectId.split('/').filter(Boolean);
      if (parts.length <= 1) return;
      let acc = '';
      for (const part of parts.slice(0, -1)) {
        acc = acc ? `${acc}/${part}` : part;
        init[acc] = true;
      }
    };
    expandAncestors(current);
    for (const p of list) {
      if (starred(p.id)) expandAncestors(p.id);
    }
    expanded = init;
    expandedInitialized = true;
  }

  $effect(() => {
    if (!expandedInitialized && list.length) untrack(initExpanded);
  });

  onMount(() => {
    selectedId = current || '';
    void tick().then(() => searchEl?.focus());
  });
</script>

<div
  class="modal-backdrop project-browser-backdrop"
  role="presentation"
  onclick={(e) => {
    if (e.target === e.currentTarget) close();
  }}
>
  <div class="project-browser-card" role="dialog" aria-modal="true" aria-label="Browse projects">
      <header class="pb-header">
        <div class="pb-heading">
          <span class="pb-heading-icon"><Icon name="folder" size={17} /></span>
          <div>
            <h2>Browse projects</h2>
            <p>{description}</p>
          </div>
        </div>
        <button class="icon-btn" onclick={close} title="Close" aria-label="Close">
          <Icon name="close" size={15} />
        </button>
      </header>

      <div class="pb-toolbar">
        <div class="pb-search">
          <Icon name="search" size={14} />
          <input
            bind:this={searchEl}
            bind:value={query}
            placeholder="Search projects by name or path…"
            aria-label="Search projects"
          />
          {#if query}
            <button class="pb-clear" onclick={() => (query = '')} title="Clear search" aria-label="Clear search">
              <Icon name="close" size={12} />
            </button>
          {/if}
        </div>
        {#if showImport && auth.canImport}
          <button class="mini-btn" onclick={() => app.openImportDialog()} title="Add a project from Git or ZIP archive">
            <Icon name="plus" size={12} /> Add project
          </button>
        {/if}
        <button class="mini-btn" onclick={refresh} title="Rescan project roots">
          <Icon name="refresh" size={12} /> Refresh
        </button>
      </div>

      <div class="pb-tree" role="tree" aria-label="Project tree">
        {#if !rows.length && loading}
          <div class="empty-state">
            <strong>Loading projects…</strong>
            The project list is being scanned; this can take a moment the first time.
          </div>
        {:else if !rows.length}
          <div class="empty-state">
            <strong>No matching projects</strong>
            {#if query}Try a different search term.{:else}No KiCad projects were found in the configured roots.{/if}
          </div>
        {:else}
          {#each rows as row (row.kind === 'folder' ? `f:${row.path}` : `p:${row.project.id}`)}
            {#if row.kind === 'folder'}
              <button
                class="pb-folder"
                style={`padding-left: ${10 + row.depth * 18}px`}
                onclick={() => toggleFolder(row.path)}
                aria-expanded={row.open}
              >
                <span class="pb-chevron" class:open={row.open}><Icon name="chevron" size={11} /></span>
                <Icon name="folder" size={14} />
                <span class="pb-folder-name">{row.name}</span>
                <span class="pb-count">{row.count}</span>
              </button>
            {:else}
              <div
                class="pb-project-row"
                class:selected={row.project.id === selectedId}
                class:is-current={row.project.id === current}
                class:has-error={!!row.project.error}
                style={`padding-left: ${32 + row.depth * 18}px`}
                role="treeitem"
                aria-selected={row.project.id === selectedId}
                tabindex="0"
                onclick={() => (selectedId = row.project.id)}
                ondblclick={() => openProject(row.project)}
                onkeydown={(e) => {
                  if (e.key === 'Enter') openProject(row.project);
                }}
              >
                <span class="pb-project-icon">
                  <Icon name={row.project.board ? 'pcb' : 'schematic'} size={13} />
                </span>
                <span class="pb-project-main">
                  <span class="pb-project-title">
                    {row.project.title || row.project.id}
                    {#if row.project.id === current}<span class="badge accent">current</span>{/if}
                    {#if row.project.error}<span class="badge warn">error</span>{/if}
                  </span>
                  <span class="pb-project-path">{row.project.id}</span>
                </span>
                <span class="pb-project-meta">{projectMeta(row.project)}</span>
                <button
                  class="pb-star"
                  class:active={starred(row.project.id)}
                  onclick={(e) => {
                    e.stopPropagation();
                    toggle(row.project.id);
                  }}
                  title={starred(row.project.id) ? 'Remove from starred fast menu' : 'Star for fast menu'}
                  aria-label={starred(row.project.id) ? `Unstar ${row.project.id}` : `Star ${row.project.id}`}
                  aria-pressed={starred(row.project.id)}
                >
                  <Icon name="star" size={14} filled={starred(row.project.id)} />
                </button>
              </div>
            {/if}
          {/each}
        {/if}
      </div>

      <footer class="pb-footer">
        {#if selected}
          <div class="pb-selected">
            <div class="pb-selected-title">{selected.title || selected.id}</div>
            <div class="pb-selected-meta">
              <span>{selected.id}</span>
              {#if projectMeta(selected)}<span>· {projectMeta(selected)}</span>{/if}
            </div>
            {#if selected.error}
              <div class="pb-selected-error">{selected.error}</div>
            {/if}
          </div>
          <div class="pb-actions">
            <button class="mini-btn" onclick={() => toggle(selected.id)}>
              <Icon name="star" size={12} filled={starred(selected.id)} />
              {starred(selected.id) ? 'Unstar' : 'Star'}
            </button>
            <button
              class="mini-btn active pb-open-btn"
              disabled={!!selected.error || selected.id === current}
              onclick={() => openProject(selected)}
            >
              {selected.id === current ? 'Current project' : openLabel}
            </button>
          </div>
        {:else}
          <div class="pb-hint">Select a project in the tree to open it or add it to the starred fast menu.</div>
        {/if}
      </footer>
  </div>
</div>
