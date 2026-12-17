<script lang="ts">
  import { onMount } from 'svelte';
  import { auth } from '../lib/auth.svelte';
  import Icon from './Icon.svelte';

  let open = $state(false);
  let root: HTMLDivElement | undefined = $state();

  function onDocumentClick(e: MouseEvent) {
    if (!open) return;
    if (root && !root.contains(e.target as Node)) open = false;
  }

  function onKeydown(e: KeyboardEvent) {
    if (e.key === 'Escape' && open) open = false;
  }

  onMount(() => {
    document.addEventListener('click', onDocumentClick);
    document.addEventListener('keydown', onKeydown);
    return () => {
      document.removeEventListener('click', onDocumentClick);
      document.removeEventListener('keydown', onKeydown);
    };
  });

  function openPassword() {
    open = false;
    auth.passwordDialogOpen = true;
  }

  function openUsers() {
    open = false;
    auth.usersDialogOpen = true;
  }

  function logout() {
    open = false;
    void auth.logout();
  }

  const label = $derived(auth.user?.displayName || auth.user?.username || '');
  const initials = $derived.by(() => {
    const name = label.trim();
    if (!name) return '?';
    const parts = name.split(/\s+/).filter(Boolean);
    if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
    return name.slice(0, 2).toUpperCase();
  });
</script>

{#if auth.enabled && auth.user}
  <div class="user-menu" bind:this={root}>
    <button
      class="icon-btn text user-menu-btn"
      class:active={open}
      onclick={() => (open = !open)}
      title="Account menu"
      aria-haspopup="menu"
      aria-expanded={open}
    >
      <span class="user-avatar">{initials}</span>
      <span class="user-name">{label}</span>
      <span class="user-role">{auth.user.role}</span>
      <span class="user-caret" class:open><Icon name="chevron-down" size={11} /></span>
    </button>

    {#if open}
      <div class="user-dropdown" role="menu">
        <div class="user-dropdown-head">
          <div class="user-dropdown-name">{auth.user.displayName || auth.user.username}</div>
          <div class="user-dropdown-meta">
            @{auth.user.username} · {auth.user.role === 'admin' ? 'Administrator' : 'Viewer'}
          </div>
        </div>
        <button class="user-dropdown-item" role="menuitem" onclick={openPassword}>
          <Icon name="lock" size={14} />
          <span>Change password</span>
        </button>
        {#if auth.isAdmin}
          <button class="user-dropdown-item" role="menuitem" onclick={openUsers}>
            <Icon name="users" size={14} />
            <span>Manage users</span>
          </button>
        {/if}
        <div class="user-dropdown-sep"></div>
        <button class="user-dropdown-item danger" role="menuitem" onclick={logout}>
          <Icon name="logout" size={14} />
          <span>Sign out</span>
        </button>
      </div>
    {/if}
  </div>
{/if}

<style>
  .user-menu {
    position: relative;
  }
  .user-menu-btn {
    gap: 6px;
    padding: 0 8px 0 5px;
    height: 30px;
  }
  .user-avatar {
    width: 21px;
    height: 21px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    background: var(--accent-soft);
    border: 1px solid var(--accent-border);
    color: var(--accent-strong);
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 0.02em;
  }
  .user-name {
    max-width: 110px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-size: 11px;
    font-weight: 600;
  }
  .user-role {
    font-size: 9px;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--text-muted);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 1px 4px;
  }
  .user-caret {
    display: grid;
    place-items: center;
    color: var(--text-muted);
    transform: rotate(90deg);
    transition: transform 120ms ease;
  }
  .user-caret.open {
    transform: rotate(-90deg);
  }
  .user-dropdown {
    position: absolute;
    top: calc(100% + 7px);
    right: 0;
    width: 218px;
    padding: 5px;
    background: var(--panel);
    border: 1px solid var(--border-strong);
    border-radius: 10px;
    box-shadow: var(--shadow);
    z-index: 60;
  }
  .user-dropdown-head {
    padding: 7px 9px 8px;
    border-bottom: 1px solid var(--border);
    margin-bottom: 4px;
  }
  .user-dropdown-name {
    font-size: 12px;
    font-weight: 700;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .user-dropdown-meta {
    margin-top: 2px;
    font-size: 10px;
    color: var(--text-muted);
  }
  .user-dropdown-item {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
    padding: 7px 9px;
    border-radius: 6px;
    font-size: 11.5px;
    color: var(--text-dim);
    text-align: left;
  }
  .user-dropdown-item:hover {
    background: var(--hover);
    color: var(--text);
  }
  .user-dropdown-item.danger:hover {
    background: rgba(255, 107, 116, 0.1);
    color: var(--red);
  }
  .user-dropdown-sep {
    height: 1px;
    margin: 4px 2px;
    background: var(--border);
  }
  @media (max-width: 1180px) {
    .user-name,
    .user-role {
      display: none;
    }
  }
</style>
