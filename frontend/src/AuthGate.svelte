<script lang="ts">
  import { onMount } from 'svelte';
  import { auth } from './lib/auth.svelte';
  import App from './App.svelte';
  import LibraryApp from './LibraryApp.svelte';
  import LoginScreen from './components/LoginScreen.svelte';

  let { page = 'viewer' }: { page?: 'viewer' | 'library' } = $props();

  onMount(() => {
    void auth.init();
  });
</script>

{#if !auth.ready}
  <div class="auth-splash">
    <div class="brand-mark">KT</div>
    <span>Loading KicTarce…</span>
  </div>
{:else if auth.enabled && !auth.user}
  <LoginScreen />
{:else if page === 'library'}
  <LibraryApp />
{:else}
  <App />
{/if}

<style>
  .auth-splash {
    height: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 12px;
    background: var(--bg);
    color: var(--text-muted);
    font-size: 12px;
  }
  .auth-splash .brand-mark {
    width: 38px;
    height: 38px;
    font-size: 14px;
  }
</style>
