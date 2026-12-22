<script lang="ts">
  import { tick } from 'svelte';
  import { app } from '../lib/state.svelte';
  import { auth } from '../lib/auth.svelte';
  import Icon from './Icon.svelte';

  type PaletteItem = {
    id: string;
    category: string;
    title: string;
    sub: string;
    icon: string;
    run: () => void;
  };

  let query = $state('');
  let selected = $state(0);
  let inputEl: HTMLInputElement | undefined = $state();

  const items = $derived.by<PaletteItem[]>(() => {
    const q = query.trim().toLowerCase();
    const out: PaletteItem[] = [];
    const commands: PaletteItem[] = [
      {
        id: 'cmd-view-schematic',
        category: 'Commands',
        title: 'View: Schematic only',
        sub: 'Shortcut 1',
        icon: 'schematic',
        run: () => app.setViewMode('schematic'),
      },
      {
        id: 'cmd-view-split',
        category: 'Commands',
        title: 'View: Split on/off (panes toggled with 1 / 3 / 4)',
        sub: 'Shortcut 2',
        icon: 'split',
        run: () => app.toggleSplit(),
      },
      {
        id: 'cmd-view-pcb',
        category: 'Commands',
        title: 'View: PCB only',
        sub: 'Shortcut 3',
        icon: 'pcb',
        run: () => app.setViewMode('pcb'),
      },
      {
        id: 'cmd-view-3d',
        category: 'Commands',
        title: 'View: 3D board',
        sub: 'Shortcut 4',
        icon: 'cube',
        run: () => app.setViewMode('3d'),
      },
      {
        id: 'cmd-box-select',
        category: 'Commands',
        title: 'Tool: Box select',
        sub: 'Shortcut B · or Alt/Option-drag',
        icon: 'select',
        run: () => app.toggleBoxSelect(),
      },
      {
        id: 'cmd-fit',
        category: 'Commands',
        title: 'Fit active pane',
        sub: 'Shortcut F',
        icon: 'fit',
        run: () => app.fitAll(),
      },
      {
        id: 'cmd-clear',
        category: 'Commands',
        title: 'Clear highlight and selection',
        sub: 'Shortcut Esc',
        icon: 'close',
        run: () => {
          app.clearHighlights();
          app.selection = null;
          app.selectedRef = '';
        },
      },
      {
        id: 'cmd-flip',
        category: 'Commands',
        title: 'Flip board (Top ↔ Flip)',
        sub: 'Shortcut Space',
        icon: 'flip',
        run: () => app.flipBoardView(),
      },
      {
        id: 'cmd-mirror',
        category: 'Commands',
        title: 'Toggle PCB horizontal mirror',
        sub: 'Shortcut M',
        icon: 'flip',
        run: () => app.setMirror(!app.pcbAppearance.mirror),
      },
      {
        id: 'cmd-theme-dark',
        category: 'Commands',
        title: 'Theme: Dark',
        sub: '',
        icon: 'moon',
        run: () => app.setTheme('dark'),
      },
      {
        id: 'cmd-theme-light',
        category: 'Commands',
        title: 'Theme: Light',
        sub: '',
        icon: 'sun',
        run: () => app.setTheme('light'),
      },
      {
        id: 'cmd-theme-system',
        category: 'Commands',
        title: 'Theme: System',
        sub: '',
        icon: 'panel',
        run: () => app.setTheme('system'),
      },
      {
        id: 'cmd-browse-projects',
        category: 'Commands',
        title: 'Browse projects…',
        sub: 'Open the project tree browser',
        icon: 'folder',
        run: () => app.openProjectBrowser(),
      },
      ...(auth.canImport
        ? [
            {
              id: 'cmd-add-project',
              category: 'Commands',
              title: 'Add project from Git or ZIP…',
              sub: 'Import into the internal projects folder',
              icon: 'plus',
              run: () => app.openImportDialog(),
            },
            {
              id: 'cmd-github-sync',
              category: 'Commands',
              title: 'GitHub sync settings…',
              sub: 'Connect GitHub and manage tracked repositories',
              icon: 'github',
              run: () => app.openGithubDialog(),
            },
          ]
        : []),
      {
        id: 'cmd-library',
        category: 'Commands',
        title: 'Open library explorer in new window',
        sub: 'Browse KiCad symbol and footprint libraries',
        icon: 'library',
        run: () => {
          const params = new URLSearchParams();
          if (app.projectId) params.set('project', app.projectId);
          window.open(`/library${params.toString() ? `?${params}` : ''}`, '_blank', 'noopener');
        },
      },
      {
        id: 'cmd-shortcuts',
        category: 'Commands',
        title: 'Keyboard shortcuts',
        sub: 'Shortcut ?',
        icon: 'keyboard',
        run: () => (app.showShortcuts = true),
      },
    ];
    for (const c of commands) {
      if (!q || c.title.toLowerCase().includes(q) || c.sub.toLowerCase().includes(q)) out.push(c);
    }

    if (q) {
      // Nets
      const netMap = new Map<string, { name: string; sub: string }>();
      for (const n of app.schScene?.nets ?? []) {
        netMap.set(n.name, {
          name: n.name,
          sub: `Schematic net · ${n.class || 'Default'}${n.pinCount ? ` · ${n.pinCount} pins` : ''}`,
        });
      }
      for (const n of app.pcbScene?.nets ?? []) {
        if (!netMap.has(n.name)) {
          netMap.set(n.name, {
            name: n.name,
            sub: `PCB net · ${n.class || 'Default'}${n.length ? ` · ${n.length.toFixed(1)} mm` : ''}`,
          });
        }
      }
      let count = 0;
      for (const [name, info] of netMap) {
        if (!name.toLowerCase().includes(q)) continue;
        out.push({
          id: `net:${name}`,
          category: 'Nets',
          title: name,
          sub: info.sub,
          icon: 'net',
          run: () => {
            app.highlightByName(name, true);
            app.openRightTab('nets');
            setTimeout(() => app.fitHighlight(), 30);
          },
        });
        if (++count >= 10) break;
      }

      // Components
      const compMap = new Map<string, { ref: string; value: string; source: string }>();
      for (const sym of app.schScene?.symbols ?? []) {
        if (!sym.ref || sym.ref.startsWith('#') || sym.powerFlag) continue;
        compMap.set(sym.ref, { ref: sym.ref, value: sym.value, source: 'Schematic symbol' });
      }
      for (const fp of app.pcbScene?.footprints ?? []) {
        if (!fp.ref) continue;
        if (!compMap.has(fp.ref)) {
          compMap.set(fp.ref, { ref: fp.ref, value: fp.value, source: 'Board footprint' });
        }
      }
      count = 0;
      for (const [ref, info] of compMap) {
        if (!ref.toLowerCase().includes(q) && !info.value.toLowerCase().includes(q)) continue;
        out.push({
          id: `ref:${ref}`,
          category: 'Components',
          title: `${ref} · ${info.value}`,
          sub: info.source,
          icon: 'inspector',
          run: () => app.selectFootprintByRef(ref),
        });
        if (++count >= 10) break;
      }

      // Sheets
      for (const sh of app.project?.sheets ?? []) {
        if (!sh.name.toLowerCase().includes(q) && !sh.file.toLowerCase().includes(q)) continue;
        out.push({
          id: `sheet:${sh.id}`,
          category: 'Sheets',
          title: sh.name,
          sub: `${sh.file} · page ${sh.page}`,
          icon: 'schematic',
          run: () => app.loadSheet(sh.id),
        });
      }
    }
    return out.slice(0, 60);
  });

  $effect(() => {
    // Focus input when mounted.
    inputEl?.focus();
  });

  $effect(() => {
    // Clamp selection when results change.
    if (selected >= items.length) selected = Math.max(0, items.length - 1);
  });

  function close() {
    app.commandOpen = false;
  }

  function execute(item: PaletteItem | undefined) {
    if (!item) return;
    close();
    item.run();
  }

  async function onKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape') {
      e.preventDefault();
      close();
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (items.length) selected = (selected + 1) % items.length;
      scrollSelected();
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (items.length) selected = (selected - 1 + items.length) % items.length;
      scrollSelected();
    } else if (e.key === 'Enter') {
      e.preventDefault();
      execute(items[selected]);
    }
  }

  async function scrollSelected() {
    await tick();
    document.querySelector('.palette-item.selected')?.scrollIntoView({ block: 'nearest' });
  }
</script>

{#if app.commandOpen}
  <div
    class="modal-backdrop"
    role="presentation"
    onclick={(e) => {
      if (e.target === e.currentTarget) close();
    }}
  >
    <div class="palette" role="dialog" aria-modal="true" aria-label="Command palette">
      <div class="palette-input">
        <Icon name="search" size={16} />
        <input
          bind:this={inputEl}
          bind:value={query}
          onkeydown={onKeydown}
          placeholder="Search nets, components, sheets or run a command…"
          aria-label="Search"
        />
        <kbd>Esc</kbd>
      </div>
      <div class="palette-results">
        {#if !items.length}
          <div class="empty-state">
            <strong>No results</strong>
            Try a net name, reference like <span style="font-family:var(--mono)">U5</span>, sheet name or command like “theme”.
          </div>
        {:else}
          {#each items as item, idx (item.id)}
            {#if idx === 0 || items[idx - 1].category !== item.category}
              <div class="palette-section">{item.category}</div>
            {/if}
            <button
              class="palette-item"
              class:selected={idx === selected}
              onmouseenter={() => (selected = idx)}
              onclick={() => execute(item)}
            >
              <span class="pi-icon"><Icon name={item.icon} size={12} /></span>
              <span class="pi-main">
                <span class="pi-title">{item.title}</span>
                {#if item.sub}<span class="pi-sub">{item.sub}</span>{/if}
              </span>
              {#if idx === selected}<kbd>↵</kbd>{/if}
            </button>
          {/each}
        {/if}
      </div>
      <div class="palette-footer">
        <span><kbd>↑</kbd> <kbd>↓</kbd> navigate</span>
        <span><kbd>↵</kbd> run</span>
        <span><kbd>Esc</kbd> close</span>
        <span class="spacer"></span>
        <span>{items.length} results</span>
      </div>
    </div>
  </div>
{/if}
