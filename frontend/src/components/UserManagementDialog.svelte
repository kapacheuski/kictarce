<script lang="ts">
  import { onMount } from 'svelte';
  import { auth } from '../lib/auth.svelte';
  import {
    createUserRequest,
    deleteUserRequest,
    fetchUsers,
    updateUserRequest,
  } from '../lib/authApi';
  import type { AuthRole, AuthUser } from '../lib/types';
  import Icon from './Icon.svelte';

  let users = $state<AuthUser[]>([]);
  let loading = $state(true);
  let error = $state('');
  let notice = $state('');
  let busy = $state(false);

  // Add user form
  let newUsername = $state('');
  let newDisplayName = $state('');
  let newPassword = $state('');
  let newRole = $state<AuthRole>('viewer');

  // Inline edit form
  let editingId = $state<number | null>(null);
  let editDisplayName = $state('');
  let editRole = $state<AuthRole>('viewer');
  let editDisabled = $state(false);
  let editPassword = $state('');

  onMount(() => {
    void reload();
  });

  async function reload() {
    loading = true;
    try {
      users = await fetchUsers();
    } catch (err) {
      error = (err as Error).message;
    } finally {
      loading = false;
    }
  }

  function close() {
    if (busy) return;
    auth.usersDialogOpen = false;
  }

  async function addUser(e: Event) {
    e.preventDefault();
    if (busy) return;
    error = '';
    notice = '';
    if (!newUsername.trim() || !newPassword) {
      error = 'Username and password are required.';
      return;
    }
    if (newPassword.length < 8) {
      error = 'Password must be at least 8 characters.';
      return;
    }
    busy = true;
    try {
      const user = await createUserRequest({
        username: newUsername.trim(),
        password: newPassword,
        role: newRole,
        displayName: newDisplayName.trim(),
      });
      users = [...users, user].sort((a, b) => a.username.localeCompare(b.username));
      newUsername = '';
      newDisplayName = '';
      newPassword = '';
      newRole = 'viewer';
      notice = `Created ${user.username}.`;
    } catch (err) {
      error = (err as Error).message;
    } finally {
      busy = false;
    }
  }

  function startEdit(user: AuthUser) {
    editingId = user.id;
    editDisplayName = user.displayName || user.username;
    editRole = user.role;
    editDisabled = !!user.disabled;
    editPassword = '';
    error = '';
    notice = '';
  }

  function cancelEdit() {
    editingId = null;
    editPassword = '';
  }

  async function saveEdit(user: AuthUser) {
    if (busy) return;
    error = '';
    notice = '';
    const isSelf = user.id === auth.user?.id;
    const payload: {
      displayName?: string;
      role?: AuthRole;
      disabled?: boolean;
      password?: string;
    } = { displayName: editDisplayName.trim() };
    if (!isSelf) {
      payload.role = editRole;
      payload.disabled = editDisabled;
    }
    if (editPassword) {
      if (editPassword.length < 8) {
        error = 'New password must be at least 8 characters.';
        return;
      }
      payload.password = editPassword;
    }
    busy = true;
    try {
      const updated = await updateUserRequest(user.id, payload);
      users = users.map((u) => (u.id === updated.id ? updated : u));
      if (isSelf) auth.user = updated;
      editingId = null;
      editPassword = '';
      notice = `Saved ${updated.username}.`;
    } catch (err) {
      error = (err as Error).message;
    } finally {
      busy = false;
    }
  }

  async function toggleDisabled(user: AuthUser) {
    if (busy) return;
    error = '';
    notice = '';
    busy = true;
    try {
      const updated = await updateUserRequest(user.id, { disabled: !user.disabled });
      users = users.map((u) => (u.id === updated.id ? updated : u));
      notice = `${updated.username} is now ${updated.disabled ? 'disabled' : 'active'}.`;
    } catch (err) {
      error = (err as Error).message;
    } finally {
      busy = false;
    }
  }

  async function removeUser(user: AuthUser) {
    if (busy) return;
    if (!window.confirm(`Delete user "${user.username}"? This also signs out their sessions.`)) return;
    error = '';
    notice = '';
    busy = true;
    try {
      await deleteUserRequest(user.id);
      users = users.filter((u) => u.id !== user.id);
      if (editingId === user.id) editingId = null;
      notice = `Deleted ${user.username}.`;
    } catch (err) {
      error = (err as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<div
  class="modal-backdrop um-backdrop"
  role="presentation"
  onclick={(e) => {
    if (e.target === e.currentTarget) close();
  }}
>
  <div class="um-card" role="dialog" aria-modal="true" aria-label="Manage users">
    <header class="um-head">
      <div class="um-heading">
        <span class="um-heading-icon"><Icon name="users" size={17} /></span>
        <div>
          <h2>Users &amp; access</h2>
          <p>Administrators can import projects and manage accounts. Viewers have read-only access to the viewer.</p>
        </div>
      </div>
      <button class="icon-btn" onclick={close} disabled={busy} title="Close" aria-label="Close">
        <Icon name="close" size={15} />
      </button>
    </header>

    <form class="um-add" onsubmit={addUser}>
      <div class="um-add-title"><Icon name="plus" size={12} /> Add user</div>
      <div class="um-add-row">
        <input
          bind:value={newUsername}
          placeholder="username"
          aria-label="New username"
          autocomplete="off"
          spellcheck="false"
          disabled={busy}
        />
        <input
          bind:value={newDisplayName}
          placeholder="display name (optional)"
          aria-label="New display name"
          autocomplete="off"
          disabled={busy}
        />
        <input
          bind:value={newPassword}
          type="password"
          placeholder="password (min. 8)"
          aria-label="New password"
          autocomplete="new-password"
          disabled={busy}
        />
        <select bind:value={newRole} aria-label="New role" disabled={busy}>
          <option value="viewer">Viewer</option>
          <option value="admin">Admin</option>
        </select>
        <button type="submit" class="mini-btn active" disabled={busy}>
          <Icon name="plus" size={12} /> Add
        </button>
      </div>
    </form>

    <div class="um-body">
      {#if loading}
        <div class="um-empty"><span class="spinner small"></span> Loading users…</div>
      {:else if !users.length}
        <div class="um-empty">No users found.</div>
      {:else}
        <div class="um-list">
          {#each users as user (user.id)}
            {@const isSelf = user.id === auth.user?.id}
            <div class="um-user" class:disabled={user.disabled} class:editing={editingId === user.id}>
              <div class="um-user-main">
                <span class="um-avatar">{(user.displayName || user.username).slice(0, 2).toUpperCase()}</span>
                <div class="um-user-info">
                  <div class="um-user-name">
                    {user.displayName || user.username}
                    {#if isSelf}<span class="badge accent">you</span>{/if}
                    {#if user.disabled}<span class="badge warn">disabled</span>{/if}
                  </div>
                  <div class="um-user-meta">@{user.username}</div>
                </div>
                <span class="um-role-badge" class:admin={user.role === 'admin'}>{user.role}</span>
                <div class="um-user-actions">
                  {#if editingId === user.id}
                    <button class="mini-btn" onclick={cancelEdit} disabled={busy}>Cancel</button>
                  {:else}
                    <button class="mini-btn" onclick={() => startEdit(user)} disabled={busy} title="Edit user">
                      <Icon name="inspector" size={12} /> Edit
                    </button>
                    {#if !isSelf}
                      <button
                        class="mini-btn"
                        onclick={() => toggleDisabled(user)}
                        disabled={busy}
                        title={user.disabled ? 'Enable account' : 'Disable account'}
                      >
                        <Icon name={user.disabled ? 'check' : 'lock'} size={12} />
                        {user.disabled ? 'Enable' : 'Disable'}
                      </button>
                      <button
                        class="mini-btn danger"
                        onclick={() => removeUser(user)}
                        disabled={busy}
                        title="Delete user"
                        aria-label={`Delete ${user.username}`}
                      >
                        <Icon name="trash" size={12} />
                      </button>
                    {/if}
                  {/if}
                </div>
              </div>

              {#if editingId === user.id}
                <div class="um-edit">
                  <div class="um-edit-field">
                    <label for={`um-name-${user.id}`}>Display name</label>
                    <input id={`um-name-${user.id}`} bind:value={editDisplayName} disabled={busy} autocomplete="off" />
                  </div>
                  <div class="um-edit-field">
                    <label for={`um-role-${user.id}`}>Role</label>
                    <select id={`um-role-${user.id}`} bind:value={editRole} disabled={busy || isSelf}>
                      <option value="viewer">Viewer</option>
                      <option value="admin">Admin</option>
                    </select>
                  </div>
                  <div class="um-edit-field">
                    <label for={`um-pass-${user.id}`}>New password <span>optional</span></label>
                    <input
                      id={`um-pass-${user.id}`}
                      type="password"
                      bind:value={editPassword}
                      placeholder="leave blank to keep"
                      autocomplete="new-password"
                      disabled={busy}
                    />
                  </div>
                  <div class="um-edit-field um-edit-check">
                    <label>
                      <input type="checkbox" bind:checked={editDisabled} disabled={busy || isSelf} />
                      Disabled
                    </label>
                  </div>
                  <div class="um-edit-actions">
                    <button class="mini-btn active" onclick={() => saveEdit(user)} disabled={busy}>
                      {#if busy}<span class="spinner small"></span> Saving…{:else}<Icon name="check" size={12} /> Save{/if}
                    </button>
                  </div>
                </div>
              {/if}
            </div>
          {/each}
        </div>
      {/if}
    </div>

    {#if error}
      <div class="um-msg error" role="alert"><Icon name="warning" size={13} /><span>{error}</span></div>
    {:else if notice}
      <div class="um-msg ok"><Icon name="check" size={13} /><span>{notice}</span></div>
    {/if}

    <footer class="um-foot">
      <span><Icon name="shield" size={12} /> Passwords are hashed with scrypt and never stored in plain text.</span>
      <button class="mini-btn" onclick={close} disabled={busy}>Close</button>
    </footer>
  </div>
</div>

<style>
  .um-backdrop {
    padding-top: 6vh;
    z-index: 85;
  }
  .um-card {
    width: min(820px, calc(100vw - 24px));
    max-height: 86vh;
    display: flex;
    flex-direction: column;
    background: var(--panel);
    border: 1px solid var(--border-strong);
    border-radius: 14px;
    box-shadow: 0 24px 70px rgba(0, 0, 0, 0.5);
    overflow: hidden;
  }
  .um-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 12px 15px;
    border-bottom: 1px solid var(--border);
  }
  .um-heading {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  .um-heading-icon {
    width: 32px;
    height: 32px;
    border-radius: 8px;
    display: grid;
    place-items: center;
    background: var(--accent-soft);
    color: var(--accent-strong);
    border: 1px solid var(--accent-border);
    flex: 0 0 auto;
  }
  .um-heading h2 {
    margin: 0;
    font-size: 14px;
    font-weight: 700;
  }
  .um-heading p {
    margin: 2px 0 0;
    font-size: 10.5px;
    color: var(--text-muted);
  }
  .um-add {
    padding: 11px 15px 12px;
    border-bottom: 1px solid var(--border);
    background: var(--panel-2);
  }
  .um-add-title {
    display: flex;
    align-items: center;
    gap: 5px;
    margin-bottom: 7px;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--text-muted);
  }
  .um-add-row {
    display: grid;
    grid-template-columns: 1.1fr 1.3fr 1.3fr 0.8fr auto;
    gap: 6px;
  }
  .um-add-row input,
  .um-add-row select {
    height: 29px;
    min-width: 0;
    font-size: 11px;
  }
  .um-add-row .mini-btn {
    height: 29px;
    padding: 0 10px;
  }
  .um-body {
    flex: 1 1 auto;
    min-height: 120px;
    overflow-y: auto;
    padding: 10px 12px;
  }
  .um-empty {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 7px;
    padding: 28px 12px;
    color: var(--text-muted);
    font-size: 11px;
  }
  .um-list {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .um-user {
    border: 1px solid var(--border);
    border-radius: 9px;
    background: var(--panel-2);
    padding: 8px 10px;
  }
  .um-user.disabled {
    opacity: 0.72;
  }
  .um-user.editing {
    border-color: var(--accent-border);
  }
  .um-user-main {
    display: flex;
    align-items: center;
    gap: 9px;
  }
  .um-avatar {
    width: 28px;
    height: 28px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    flex: 0 0 auto;
    background: var(--accent-soft);
    border: 1px solid var(--accent-border);
    color: var(--accent-strong);
    font-size: 10px;
    font-weight: 700;
  }
  .um-user-info {
    flex: 1 1 auto;
    min-width: 0;
  }
  .um-user-name {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .um-user-meta {
    margin-top: 1px;
    font-size: 10px;
    color: var(--text-muted);
    font-family: var(--mono);
  }
  .um-role-badge {
    flex: 0 0 auto;
    padding: 2px 6px;
    border-radius: 5px;
    border: 1px solid var(--border);
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--text-muted);
  }
  .um-role-badge.admin {
    color: var(--accent-strong);
    border-color: var(--accent-border);
    background: var(--accent-soft);
  }
  .um-user-actions {
    display: flex;
    align-items: center;
    gap: 5px;
    flex: 0 0 auto;
  }
  .um-user-actions .mini-btn {
    height: 24px;
    padding: 0 7px;
    font-size: 10px;
  }
  .um-edit {
    display: grid;
    grid-template-columns: 1.2fr 0.8fr 1.2fr auto auto;
    align-items: end;
    gap: 8px;
    margin-top: 9px;
    padding-top: 9px;
    border-top: 1px dashed var(--border);
  }
  .um-edit-field {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .um-edit-field label {
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--text-muted);
  }
  .um-edit-field label span {
    font-weight: 500;
    letter-spacing: 0;
    text-transform: none;
    opacity: 0.75;
  }
  .um-edit-field input,
  .um-edit-field select {
    height: 28px;
    min-width: 0;
    font-size: 11px;
  }
  .um-edit-check {
    justify-content: flex-end;
    padding-bottom: 5px;
  }
  .um-edit-check label {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 10.5px;
    text-transform: none;
    letter-spacing: 0;
    color: var(--text-dim);
    cursor: pointer;
  }
  .um-edit-check input[type='checkbox'] {
    width: auto;
    height: auto;
    margin: 0;
  }
  .um-edit-actions .mini-btn {
    height: 28px;
    padding: 0 10px;
  }
  .um-msg {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    margin: 0 15px 8px;
    padding: 7px 9px;
    border-radius: 7px;
    font-size: 10.5px;
    line-height: 1.35;
  }
  .um-msg.error {
    border: 1px solid rgba(255, 107, 116, 0.35);
    background: rgba(255, 107, 116, 0.09);
    color: var(--red);
  }
  .um-msg.ok {
    border: 1px solid rgba(69, 212, 131, 0.3);
    background: rgba(69, 212, 131, 0.08);
    color: var(--green);
  }
  .um-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 9px 15px;
    border-top: 1px solid var(--border);
    background: var(--panel-2);
    color: var(--text-muted);
    font-size: 10px;
  }
  .um-foot span {
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .um-foot .mini-btn {
    height: 25px;
    padding: 0 10px;
  }
  .spinner.small {
    width: 10px;
    height: 10px;
    border-width: 1.5px;
  }
  @media (max-width: 720px) {
    .um-add-row,
    .um-edit {
      grid-template-columns: 1fr 1fr;
    }
    .um-add-row .mini-btn,
    .um-edit-actions {
      grid-column: 1 / -1;
    }
    .um-user-main {
      flex-wrap: wrap;
    }
    .um-user-actions {
      width: 100%;
    }
  }
</style>
