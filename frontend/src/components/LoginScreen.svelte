<script lang="ts">
  import { onMount } from 'svelte';
  import { auth } from '../lib/auth.svelte';
  import { applyTheme, type ThemeMode } from '../lib/theme';
  import Icon from './Icon.svelte';

  let username = $state('');
  let password = $state('');
  let showPassword = $state(false);
  let busy = $state(false);
  let error = $state('');
  let usernameEl: HTMLInputElement | undefined = $state();

  onMount(() => {
    try {
      const saved = (localStorage.getItem('kv-theme') as ThemeMode) || 'system';
      applyTheme(saved);
    } catch {}
    if (auth.needsSetup && !username) username = 'admin';
    usernameEl?.focus();
  });

  const setupMode = $derived(auth.needsSetup);

  function finishLogin() {
    const path = window.location.pathname;
    if (path === '/login') {
      window.location.assign('/');
    } else {
      window.location.reload();
    }
  }

  async function submit(e: Event) {
    e.preventDefault();
    if (busy) return;
    if (!username.trim() || !password) {
      error = 'Enter your username and password.';
      return;
    }
    busy = true;
    error = '';
    try {
      if (auth.needsSetup) {
        await auth.setup(username.trim(), password);
      } else {
        await auth.login(username.trim(), password);
      }
      finishLogin();
    } catch (err) {
      error = (err as Error).message || 'Sign in failed';
      password = '';
    } finally {
      busy = false;
    }
  }
</script>

<div class="login-page">
  <div class="login-glow"></div>
  <div class="login-card">
    <div class="login-brand">
      <div class="brand-mark">KT</div>
      <div>
        <h1>KicTarce</h1>
        <p>Schematic · PCB · Live</p>
      </div>
    </div>

    <div class="login-heading">
      {#if setupMode}
        <h2>First-time setup</h2>
        <p>Create the administrator account for this KicTarce server.</p>
      {:else}
        <h2>Sign in</h2>
        <p>This KicTarce server is protected. Use your account to continue.</p>
      {/if}
    </div>

    <form class="login-form" onsubmit={submit}>
      <label for="login-username">Username</label>
      <div class="login-field">
        <Icon name="user" size={15} />
        <input
          id="login-username"
          bind:this={usernameEl}
          bind:value={username}
          type="text"
          name="username"
          autocomplete="username"
          autocapitalize="none"
          spellcheck="false"
          placeholder="username"
          disabled={busy}
        />
      </div>

      <label for="login-password">Password</label>
      <div class="login-field">
        <Icon name="lock" size={15} />
        <input
          id="login-password"
          bind:value={password}
          type={showPassword ? 'text' : 'password'}
          name="password"
          autocomplete={setupMode ? 'new-password' : 'current-password'}
          placeholder={setupMode ? 'at least 8 characters' : 'password'}
          disabled={busy}
        />
        <button
          type="button"
          class="login-reveal"
          onclick={() => (showPassword = !showPassword)}
          title={showPassword ? 'Hide password' : 'Show password'}
          aria-label={showPassword ? 'Hide password' : 'Show password'}
          tabindex="-1"
        >
          <Icon name={showPassword ? 'eye-off' : 'eye'} size={15} />
        </button>
      </div>

      {#if error}
        <div class="login-error" role="alert">
          <Icon name="warning" size={13} />
          <span>{error}</span>
        </div>
      {/if}

      <button class="login-submit" type="submit" disabled={busy}>
        {#if busy}
          <span class="spinner small"></span> {setupMode ? 'Creating…' : 'Signing in…'}
        {:else if setupMode}
          <Icon name="user" size={15} /> Create administrator
        {:else}
          <Icon name="login" size={15} /> Sign in
        {/if}
      </button>
    </form>

    <div class="login-foot">
      <Icon name="lock" size={12} />
      <span>Access is limited to authorized accounts. Contact an administrator if you need one.</span>
    </div>
  </div>
</div>

<style>
  .login-page {
    position: relative;
    height: 100%;
    overflow: hidden;
    display: grid;
    place-items: center;
    padding: 24px;
    background:
      radial-gradient(circle at 20% 0%, rgba(78, 163, 255, 0.16), transparent 40%),
      radial-gradient(circle at 90% 100%, rgba(155, 107, 255, 0.12), transparent 42%),
      var(--bg);
  }
  .login-glow {
    position: absolute;
    width: 520px;
    height: 520px;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(63, 123, 255, 0.12), transparent 68%);
    filter: blur(8px);
    pointer-events: none;
  }
  .login-card {
    position: relative;
    width: min(400px, calc(100vw - 32px));
    background: var(--panel);
    border: 1px solid var(--border-strong);
    border-radius: 16px;
    padding: 26px 26px 20px;
    box-shadow: 0 24px 70px rgba(0, 0, 0, 0.38);
  }
  .login-brand {
    display: flex;
    align-items: center;
    gap: 11px;
    padding-bottom: 18px;
    border-bottom: 1px solid var(--border);
  }
  .login-brand .brand-mark {
    width: 36px;
    height: 36px;
    font-size: 14px;
  }
  .login-brand h1 {
    margin: 0;
    font-size: 17px;
    letter-spacing: 0.01em;
  }
  .login-brand p {
    margin: 2px 0 0;
    font-size: 10px;
    color: var(--text-muted);
  }
  .login-heading {
    padding: 18px 0 14px;
  }
  .login-heading h2 {
    margin: 0;
    font-size: 14px;
    font-weight: 700;
  }
  .login-heading p {
    margin: 5px 0 0;
    font-size: 11px;
    line-height: 1.45;
    color: var(--text-muted);
  }
  .login-form {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .login-form label {
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--text-muted);
  }
  .login-field {
    display: flex;
    align-items: center;
    gap: 8px;
    height: 36px;
    padding: 0 10px;
    margin-bottom: 6px;
    background: var(--input-bg);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text-muted);
    transition: border-color 120ms ease, box-shadow 120ms ease;
  }
  .login-field:focus-within {
    border-color: var(--accent-border);
    box-shadow: 0 0 0 2px var(--accent-soft);
  }
  .login-field input {
    flex: 1 1 auto;
    min-width: 0;
    height: 100%;
    padding: 0;
    border: none;
    background: transparent;
    box-shadow: none;
    font-size: 12.5px;
  }
  .login-field input:focus {
    box-shadow: none;
  }
  .login-reveal {
    display: grid;
    place-items: center;
    width: 24px;
    height: 24px;
    border-radius: 5px;
    color: var(--text-muted);
  }
  .login-reveal:hover {
    color: var(--text);
    background: var(--hover);
  }
  .login-error {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    padding: 7px 9px;
    margin-bottom: 4px;
    border-radius: 7px;
    border: 1px solid rgba(255, 107, 116, 0.35);
    background: rgba(255, 107, 116, 0.09);
    color: var(--red);
    font-size: 11px;
    line-height: 1.35;
  }
  .login-submit {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 7px;
    height: 36px;
    margin-top: 4px;
    border-radius: 8px;
    background: var(--accent);
    color: #fff;
    font-size: 12px;
    font-weight: 700;
    transition: filter 120ms ease, transform 80ms ease;
  }
  .login-submit:hover:not(:disabled) {
    filter: brightness(1.08);
  }
  .login-submit:active:not(:disabled) {
    transform: translateY(1px);
  }
  .login-foot {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    margin-top: 16px;
    padding-top: 13px;
    border-top: 1px solid var(--border);
    color: var(--text-muted);
    font-size: 10px;
    line-height: 1.45;
  }
  .spinner.small {
    width: 11px;
    height: 11px;
    border-width: 1.5px;
  }
</style>
