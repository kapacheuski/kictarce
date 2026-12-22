<script lang="ts">
  import { onMount } from 'svelte';
  import { app } from './lib/state.svelte';
  import { auth } from './lib/auth.svelte';
  import TopBar from './components/TopBar.svelte';
  import Toolbar from './components/Toolbar.svelte';
  import LeftSidebar from './components/LeftSidebar.svelte';
  import Workspace from './components/Workspace.svelte';
  import RightSidebar from './components/RightSidebar.svelte';
  import StatusBar from './components/StatusBar.svelte';
  import CommandPalette from './components/CommandPalette.svelte';
  import ProjectBrowser from './components/ProjectBrowser.svelte';
  import ProjectImportDialog from './components/ProjectImportDialog.svelte';
  import MismatchReport from './components/MismatchReport.svelte';
  import ChangePasswordDialog from './components/ChangePasswordDialog.svelte';
  import UserManagementDialog from './components/UserManagementDialog.svelte';
  import GitHubDialog from './components/GitHubDialog.svelte';
  import Icon from './components/Icon.svelte';

  const shortcuts = [
    { keys: ['Ctrl/⌘', 'K'], label: 'Command palette / search' },
    { keys: ['/'], label: 'Open quick search' },
    { keys: ['?'], label: 'Show this shortcut map' },
    { keys: ['1'], label: 'Schematic only' },
    { keys: ['2'], label: 'Synchronized split view' },
    { keys: ['3'], label: 'PCB only' },
    { keys: ['F'], label: 'Fit active pane' },
    { keys: ['Space'], label: 'Flip PCB top / bottom' },
    { keys: ['M'], label: 'Mirror PCB horizontally' },
    { keys: ['T'], label: 'Toggle dark / light theme' },
    { keys: ['P'], label: 'Switch probe type (net / component)' },
    { keys: ['R'], label: 'Toggle ruler / measure tool' },
    { keys: ['B'], label: 'Toggle box select (or Alt/Option-drag)' },
    { keys: ['['], label: 'Previous schematic sheet' },
    { keys: [']'], label: 'Next schematic sheet' },
    { keys: ['Esc'], label: 'Clear highlight / selection / modal' },
    { keys: ['Shift', 'click'], label: 'Add or remove a net from highlight set' },
    { keys: ['Wheel'], label: 'Zoom towards mouse cursor' },
    { keys: ['Drag'], label: 'Pan a pane' },
  ];

  function isTypingTarget(target: EventTarget | null): boolean {
    if (!(target instanceof HTMLElement)) return false;
    const tag = target.tagName.toLowerCase();
    return tag === 'input' || tag === 'textarea' || tag === 'select' || target.isContentEditable;
  }

  function toggleThemeQuick() {
    app.setTheme(app.resolvedTheme === 'dark' ? 'light' : 'dark');
  }

  function moveSheet(delta: number) {
    const sheets = app.project?.sheets ?? [];
    if (!sheets.length) return;
    const idx = sheets.findIndex((s) => s.id === app.sheetId);
    const next = sheets[(idx + delta + sheets.length) % sheets.length];
    if (next) app.loadSheet(next.id);
  }

  function onKeydown(e: KeyboardEvent) {
    const typing = isTypingTarget(e.target);
    const mod = e.metaKey || e.ctrlKey;
    if (e.key === 'Escape') {
      if (auth.passwordDialogOpen) {
        auth.passwordDialogOpen = false;
        return;
      }
      if (auth.usersDialogOpen) {
        auth.usersDialogOpen = false;
        return;
      }
      if (app.commandOpen) {
        app.commandOpen = false;
        return;
      }
      if (app.showShortcuts) {
        app.showShortcuts = false;
        return;
      }
      if (app.showMismatchReport) {
        app.closeMismatchReport();
        return;
      }
      if (app.importDialogOpen) {
        app.closeImportDialog();
        return;
      }
      if (app.githubDialogOpen) {
        app.closeGithubDialog();
        return;
      }
      if (app.projectBrowserOpen) {
        app.closeProjectBrowser();
        return;
      }
      if (!typing) {
        if (app.rulerMode) {
          app.toggleRuler(false);
          return;
        }
        if (app.boxSelectMode) {
          app.toggleBoxSelect(false);
          return;
        }
        app.clearHighlights();
        app.selection = null;
        app.selectedRef = '';
      }
      return;
    }
    if (mod && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      app.commandOpen = true;
      return;
    }
    if (mod && e.key.toLowerCase() === 'f') {
      e.preventDefault();
      app.commandOpen = true;
      return;
    }
    if (
      app.projectBrowserOpen ||
      app.showMismatchReport ||
      app.importDialogOpen ||
      app.githubDialogOpen ||
      auth.passwordDialogOpen ||
      auth.usersDialogOpen
    )
      return;
    if (typing || app.commandOpen) return;
    switch (e.key) {
      case '?':
        e.preventDefault();
        app.showShortcuts = !app.showShortcuts;
        break;
      case '/':
        e.preventDefault();
        app.commandOpen = true;
        break;
      case '1':
        app.togglePane('schematic');
        break;
      case '2':
        app.toggleSplit();
        break;
      case '3':
        app.togglePane('pcb');
        break;
      case '4':
        app.togglePane('3d');
        break;
      case 'f':
      case 'F':
        app.fitAll();
        break;
      case ' ':
        if (app.pcbScene) {
          e.preventDefault();
          app.flipBoardView();
        }
        break;
      case 'm':
      case 'M':
        if (app.pcbScene) app.setMirror(!app.pcbAppearance.mirror);
        break;
      case 't':
      case 'T':
        toggleThemeQuick();
        break;
      case 'p':
      case 'P':
        app.toggleProbeMode();
        break;
      case 'r':
      case 'R':
        app.toggleRuler();
        break;
      case 'b':
      case 'B':
        app.toggleBoxSelect();
        break;
      case '[':
        moveSheet(-1);
        break;
      case ']':
        moveSheet(1);
        break;
    }
  }

  onMount(() => {
    app.init();
    window.addEventListener('keydown', onKeydown);
    return () => window.removeEventListener('keydown', onKeydown);
  });
</script>

<div class="app-shell">
  <TopBar />
  <Toolbar />
  {#if app.errorMessage}
    <div class="error-banner">
      <Icon name="warning" size={14} />
      <span>{app.errorMessage}</span>
      <button onclick={() => (app.errorMessage = '')} title="Dismiss">×</button>
    </div>
  {/if}

  <div class="main-area">
    <LeftSidebar />
    <div
      class="sidebar-resizer left"
      class:hidden={!app.sidebarLeft}
      role="separator"
      aria-orientation="vertical"
      aria-label="Resize left sidebar"
      title="Drag to resize left sidebar · double-click to reset"
      onpointerdown={(e) => app.startSidebarResize('left', e)}
      ondblclick={() => app.resetSidebarWidths()}
    ></div>
    <Workspace />
    <div
      class="sidebar-resizer right"
      class:hidden={!app.sidebarRight}
      role="separator"
      aria-orientation="vertical"
      aria-label="Resize right sidebar"
      title="Drag to resize right sidebar · double-click to reset"
      onpointerdown={(e) => app.startSidebarResize('right', e)}
      ondblclick={() => app.resetSidebarWidths()}
    ></div>
    <RightSidebar />
  </div>

  <StatusBar />
  <CommandPalette />
  {#if app.projectBrowserOpen}
    <ProjectBrowser />
  {/if}
  {#if app.importDialogOpen}
    <ProjectImportDialog />
  {/if}
  {#if app.githubDialogOpen && auth.canImport}
    <GitHubDialog />
  {/if}
  {#if app.showMismatchReport && app.linkMap}
    <MismatchReport />
  {/if}
  {#if auth.passwordDialogOpen}
    <ChangePasswordDialog />
  {/if}
  {#if auth.usersDialogOpen && auth.isAdmin}
    <UserManagementDialog />
  {/if}

  {#if app.showShortcuts}
    <div
      class="modal-backdrop"
      role="presentation"
      onclick={(e) => {
        if (e.target === e.currentTarget) app.showShortcuts = false;
      }}
    >
      <div class="shortcuts-card" role="dialog" aria-modal="true" aria-label="Keyboard shortcuts">
        <header>
          <h2>Keyboard shortcuts</h2>
          <button class="icon-btn" onclick={() => (app.showShortcuts = false)} title="Close">
            <Icon name="close" size={15} />
          </button>
        </header>
        <div class="shortcuts-grid">
          {#each shortcuts as s (s.label)}
            <div class="shortcut-row">
              <span>{s.label}</span>
              <span class="keys">
                {#each s.keys as k (k)}
                  <kbd>{k}</kbd>
                {/each}
              </span>
            </div>
          {/each}
        </div>
      </div>
    </div>
  {/if}

  {#if app.toast}
    <div class="toast-stack">
      <div class="toast {app.toast.kind}">
        <span class="t-dot"></span>
        <span>{app.toast.message}</span>
      </div>
    </div>
  {/if}
</div>
