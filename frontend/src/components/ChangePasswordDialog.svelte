<script lang="ts">
  import { auth } from '../lib/auth.svelte';
  import { changePasswordRequest } from '../lib/authApi';
  import Icon from './Icon.svelte';

  let current = $state('');
  let next = $state('');
  let confirm = $state('');
  let busy = $state(false);
  let error = $state('');

  function close() {
    if (busy) return;
    auth.passwordDialogOpen = false;
  }

  async function submit(e: Event) {
    e.preventDefault();
    if (busy) return;
    if (!current || !next) {
      error = 'Enter your current and new password.';
      return;
    }
    if (next.length < 8) {
      error = 'New password must be at least 8 characters.';
      return;
    }
    if (next !== confirm) {
      error = 'New password confirmation does not match.';
      return;
    }
    if (next === current) {
      error = 'Choose a password different from your current one.';
      return;
    }
    busy = true;
    error = '';
    try {
      const res = await changePasswordRequest(current, next);
      auth.user = res.user;
      auth.passwordDialogOpen = false;
    } catch (err) {
      error = (err as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<div
  class="modal-backdrop"
  role="presentation"
  onclick={(e) => {
    if (e.target === e.currentTarget) close();
  }}
>
  <div class="account-card" role="dialog" aria-modal="true" aria-label="Change password">
    <header class="account-head">
      <div class="account-heading">
        <span class="account-heading-icon"><Icon name="lock" size={16} /></span>
        <div>
          <h2>Change password</h2>
          <p>Signed in as <strong>{auth.user?.username}</strong>. Other sessions will be signed out.</p>
        </div>
      </div>
      <button class="icon-btn" onclick={close} disabled={busy} title="Close" aria-label="Close">
        <Icon name="close" size={15} />
      </button>
    </header>

    <form class="account-form" onsubmit={submit}>
      <label for="pw-current">Current password</label>
      <input
        id="pw-current"
        type="password"
        bind:value={current}
        autocomplete="current-password"
        disabled={busy}
      />
      <label for="pw-new">New password <span>min. 8 characters</span></label>
      <input
        id="pw-new"
        type="password"
        bind:value={next}
        autocomplete="new-password"
        disabled={busy}
      />
      <label for="pw-confirm">Confirm new password</label>
      <input
        id="pw-confirm"
        type="password"
        bind:value={confirm}
        autocomplete="new-password"
        disabled={busy}
      />

      {#if error}
        <div class="account-error" role="alert"><Icon name="warning" size={13} /><span>{error}</span></div>
      {/if}

      <footer class="account-actions">
        <button type="button" class="mini-btn" onclick={close} disabled={busy}>Cancel</button>
        <button type="submit" class="mini-btn active" disabled={busy}>
          {#if busy}<span class="spinner small"></span> Updating…{:else}<Icon name="check" size={12} /> Update password{/if}
        </button>
      </footer>
    </form>
  </div>
</div>

<style>
  .account-card {
    width: min(440px, calc(100vw - 24px));
    background: var(--panel);
    border: 1px solid var(--border-strong);
    border-radius: 14px;
    box-shadow: 0 24px 70px rgba(0, 0, 0, 0.5);
    overflow: hidden;
  }
  .account-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 12px 15px;
    border-bottom: 1px solid var(--border);
  }
  .account-heading {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  .account-heading-icon {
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
  .account-heading h2 {
    margin: 0;
    font-size: 14px;
    font-weight: 700;
  }
  .account-heading p {
    margin: 2px 0 0;
    font-size: 10.5px;
    color: var(--text-muted);
  }
  .account-form {
    display: flex;
    flex-direction: column;
    gap: 6px;
    padding: 14px 15px 0;
  }
  .account-form label {
    margin-top: 3px;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--text-muted);
  }
  .account-form label span {
    font-weight: 500;
    letter-spacing: 0;
    text-transform: none;
    opacity: 0.75;
  }
  .account-form input {
    width: 100%;
    height: 32px;
    font-size: 12px;
  }
  .account-error {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    margin-top: 6px;
    padding: 7px 9px;
    border-radius: 7px;
    border: 1px solid rgba(255, 107, 116, 0.35);
    background: rgba(255, 107, 116, 0.09);
    color: var(--red);
    font-size: 10.5px;
    line-height: 1.35;
  }
  .account-actions {
    display: flex;
    justify-content: flex-end;
    gap: 7px;
    margin-top: 12px;
    padding: 11px 0 12px;
    border-top: 1px solid var(--border);
  }
  .account-actions .mini-btn {
    height: 26px;
    padding: 0 10px;
  }
  .spinner.small {
    width: 10px;
    height: 10px;
    border-width: 1.5px;
  }
</style>
