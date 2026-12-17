<script lang="ts">
  import { onMount } from 'svelte';
  import { app } from '../lib/state.svelte';
  import { importGitProject } from '../lib/api';
  import {
    clearGitHubApp,
    clearGitHubToken,
    fetchAvailableGitHubRepos,
    fetchGitHubStatus,
    setGitHubApp,
    setGitHubRepoAutoSync,
    setGitHubToken,
    syncAllGitHub,
    syncGitHubRepo,
    testGitHubConnection,
  } from '../lib/githubApi';
  import type {
    GitHubAvailableRepo,
    GitHubRepo,
    GitHubStatus,
    GitHubTestResult,
  } from '../lib/types';
  import Icon from './Icon.svelte';

  let status = $state<GitHubStatus | null>(null);
  let loading = $state(true);
  let error = $state('');
  let notice = $state('');
  let tokenInput = $state('');
  let tokenBusy = $state(false);
  let appIdInput = $state('');
  let appInstallInput = $state('');
  let keyFile = $state<File | null>(null);
  let keyInput: HTMLInputElement | undefined = $state();
  let appBusy = $state(false);
  let appFormInitialized = false;
  let testBusy = $state(false);
  let testResult = $state<GitHubTestResult | null>(null);
  let syncingAll = $state(false);
  let syncingFolder = $state<string | null>(null);
  let autoBusyFolder = $state<string | null>(null);
  let available = $state<GitHubAvailableRepo[]>([]);
  let availableLoading = $state(false);
  let availableLoaded = $state(false);
  let availableError = $state('');
  let availableFilter = $state('');
  let addBusyName = $state<string | null>(null);

  const filteredAvailable = $derived.by(() => {
    const q = availableFilter.trim().toLowerCase();
    if (!q) return available;
    return available.filter((r) =>
      `${r.fullName} ${r.defaultBranch || ''} ${r.private ? 'private' : 'public'}`.toLowerCase().includes(q),
    );
  });

  async function load(silent = false) {
    if (!silent) loading = true;
    try {
      status = await fetchGitHubStatus();
      if (!appFormInitialized && status) {
        appIdInput = status.auth.appId || '';
        appInstallInput = status.auth.appInstallationId || '';
        appFormInitialized = true;
      }
      if (!silent) error = '';
    } catch (err) {
      if (!silent) error = (err as Error).message;
    } finally {
      loading = false;
    }
  }

  onMount(() => {
    void (async () => {
      await load();
      if (status?.auth.configured) await loadAvailable();
    })();
    const timer = window.setInterval(() => void load(true), 15000);
    return () => window.clearInterval(timer);
  });

  async function loadAvailable() {
    if (availableLoading) return;
    availableLoading = true;
    availableError = '';
    try {
      available = await fetchAvailableGitHubRepos();
      availableLoaded = true;
    } catch (err) {
      availableError = (err as Error).message;
    } finally {
      availableLoading = false;
    }
  }

  async function addRepository(repo: GitHubAvailableRepo) {
    if (addBusyName) return;
    addBusyName = repo.fullName;
    error = '';
    notice = '';
    try {
      const result = await importGitProject({
        url: repo.cloneUrl,
        branch: repo.defaultBranch || undefined,
        folder: repo.name,
      });
      await app.refreshProjects();
      notice = `Added ${repo.fullName}${result.projects.length ? ` (${result.projects.join(', ')})` : ''}.`;
      app.showToast(`GitHub project added: ${repo.fullName}`, 'info');
      await load(true);
      await loadAvailable();
    } catch (err) {
      error = (err as Error).message;
    } finally {
      addBusyName = null;
    }
  }

  function close() {
    app.closeGithubDialog();
  }

  function modeLabel(mode: string): string {
    if (mode === 'app') return 'GitHub App';
    if (mode === 'stored_token') return 'Personal token';
    if (mode === 'env_token') return 'Environment token';
    return 'Not connected';
  }

  function shortCommit(commit: string | null | undefined): string {
    return commit ? commit.slice(0, 8) : '—';
  }

  function formatTime(value: string | null | undefined): string {
    if (!value) return 'never';
    const d = new Date(value);
    if (Number.isNaN(d.getTime())) return value;
    return d.toLocaleString();
  }

  function statusTone(repo: GitHubRepo): 'ok' | 'warn' | 'error' | 'idle' {
    if (repo.lastError) return 'error';
    if (!repo.autoSync) return 'idle';
    if (repo.lastChecked) return 'ok';
    return 'warn';
  }

  function onKeyFileChange(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    const selected = input.files?.[0] || null;
    keyFile = selected;
    if (selected) {
      error = '';
      notice = '';
    }
  }

  async function saveApp(e: Event) {
    e.preventDefault();
    if (appBusy) return;
    const appId = appIdInput.trim();
    if (!/^\d{1,20}$/.test(appId)) {
      error = 'Enter the numeric GitHub App ID from the app General page.';
      return;
    }
    const installId = appInstallInput.trim();
    if (installId && !/^\d{1,20}$/.test(installId)) {
      error = 'Installation ID must be numeric, or leave it blank to auto-detect.';
      return;
    }
    if (!keyFile && !status?.auth.storedAppConfigured) {
      error = 'Choose the GitHub App private key .pem file.';
      return;
    }
    appBusy = true;
    error = '';
    notice = '';
    testResult = null;
    try {
      let pem = '';
      if (keyFile) {
        if (keyFile.size > 32768) {
          throw new Error('Private key file is too large (expected a small .pem file).');
        }
        pem = await keyFile.text();
      }
      status = await setGitHubApp(appId, installId, pem || undefined);
      keyFile = null;
      if (keyInput) keyInput.value = '';
      appIdInput = status.auth.appId || appId;
      appInstallInput = status.auth.appInstallationId || '';
      notice = 'GitHub App credentials saved securely in /data/github-app.pem (mode 0600).';
      availableLoaded = false;
      await testConnection();
    } catch (err) {
      error = (err as Error).message;
    } finally {
      appBusy = false;
    }
  }

  async function removeApp() {
    if (appBusy) return;
    if (!window.confirm('Remove the stored GitHub App ID and private key from the server?')) return;
    appBusy = true;
    error = '';
    notice = '';
    testResult = null;
    try {
      status = await clearGitHubApp();
      appIdInput = status.auth.appId || '';
      appInstallInput = status.auth.appInstallationId || '';
      keyFile = null;
      if (keyInput) keyInput.value = '';
      available = [];
      availableLoaded = false;
      availableError = '';
      notice = 'Stored GitHub App credentials removed.';
    } catch (err) {
      error = (err as Error).message;
    } finally {
      appBusy = false;
    }
  }

  async function saveToken(e: Event) {
    e.preventDefault();
    if (tokenBusy) return;
    const value = tokenInput.trim();
    if (!value) {
      error = 'Paste a GitHub personal access token first.';
      return;
    }
    tokenBusy = true;
    error = '';
    notice = '';
    testResult = null;
    try {
      status = await setGitHubToken(value);
      tokenInput = '';
      availableLoaded = false;
      notice = 'GitHub token saved. Use "Test connection" to verify it.';
    } catch (err) {
      error = (err as Error).message;
    } finally {
      tokenBusy = false;
    }
  }

  async function removeToken() {
    if (tokenBusy) return;
    tokenBusy = true;
    error = '';
    notice = '';
    testResult = null;
    try {
      status = await clearGitHubToken();
      available = [];
      availableLoaded = false;
      availableError = '';
      notice = 'Stored GitHub token removed.';
    } catch (err) {
      error = (err as Error).message;
    } finally {
      tokenBusy = false;
    }
  }

  async function testConnection() {
    if (testBusy) return;
    testBusy = true;
    error = '';
    testResult = null;
    try {
      testResult = await testGitHubConnection();
    } catch (err) {
      error = (err as Error).message;
    } finally {
      testBusy = false;
    }
  }

  async function refreshAfterAction() {
    await load(true);
  }

  async function syncAll() {
    if (syncingAll) return;
    syncingAll = true;
    error = '';
    notice = '';
    try {
      const res = await syncAllGitHub();
      if (res.status) status = res.status;
      else await refreshAfterAction();
      const updated = (res.results ?? []).filter((r) => r.changed).length;
      const failed = (res.results ?? []).filter((r) => !r.ok).length;
      if (failed) {
        notice = `Sync finished: ${updated} updated, ${failed} failed.`;
      } else {
        notice = updated ? `Sync finished: ${updated} repositor${updated === 1 ? 'y' : 'ies'} updated.` : 'All repositories are up to date.';
      }
    } catch (err) {
      error = (err as Error).message;
    } finally {
      syncingAll = false;
    }
  }

  async function syncRepo(repo: GitHubRepo) {
    if (syncingFolder) return;
    syncingFolder = repo.folder;
    error = '';
    notice = '';
    try {
      const res = await syncGitHubRepo(repo.folder);
      if (res.status) status = res.status;
      else await refreshAfterAction();
      if (!res.ok) {
        error = res.error || `Sync failed for ${repo.folder}`;
      } else if (res.changed) {
        notice = `Updated ${repo.folder} to ${shortCommit(res.commit)}.`;
        app.showToast(`GitHub update pulled: ${repo.folder}`, 'info');
      } else {
        notice = `${repo.folder} is already up to date (${shortCommit(res.commit)}).`;
      }
    } catch (err) {
      error = (err as Error).message;
    } finally {
      syncingFolder = null;
    }
  }

  async function toggleAuto(repo: GitHubRepo, checked: boolean) {
    if (autoBusyFolder) return;
    autoBusyFolder = repo.folder;
    error = '';
    notice = '';
    try {
      status = await setGitHubRepoAutoSync(repo.folder, checked);
    } catch (err) {
      error = (err as Error).message;
    } finally {
      autoBusyFolder = null;
    }
  }
</script>

<div
  class="modal-backdrop gh-backdrop"
  role="presentation"
  onclick={(e) => {
    if (e.target === e.currentTarget) close();
  }}
>
  <div class="gh-card" role="dialog" aria-modal="true" aria-label="GitHub sync">
    <header class="gh-head">
      <div class="gh-heading">
        <span class="gh-heading-icon"><Icon name="github" size={18} /></span>
        <div>
          <h2>GitHub sync</h2>
          <p>Pull pushed schematic and PCB changes from GitHub into the viewer automatically.</p>
        </div>
      </div>
      <button class="icon-btn" onclick={close} title="Close" aria-label="Close">
        <Icon name="close" size={15} />
      </button>
    </header>

    <div class="gh-body">
      {#if loading && !status}
        <div class="gh-empty"><span class="spinner small"></span> Loading GitHub settings…</div>
      {:else}
        <section class="gh-section">
          <div class="gh-section-head">
            <div>
              <h3>Connection</h3>
              <p>
                Use a GitHub App (set on the server) or a personal access token. A read-only token with
                <code>Contents: Read</code> is enough for private repositories.
              </p>
            </div>
            <span class="gh-mode-badge" class:on={status?.auth.configured}>
              {modeLabel(status?.auth.mode ?? 'none')}
            </span>
          </div>

          {#if status?.auth.partialAppConfig && status.auth.configHint}
            <div class="gh-callout error">
              <Icon name="warning" size={13} />
              <div>
                <strong>GitHub App configuration is incomplete</strong>
                <span>{status.auth.configHint}</span>
              </div>
            </div>
          {/if}

          {#if status?.auth.appConfigured}
            <div class="gh-callout ok">
              <Icon name="check" size={13} />
              <div>
                <strong>GitHub App configured</strong>
                <span>
                  {#if status.auth.appInstallationId}
                    Installation ID: <code>{status.auth.appInstallationId}</code>
                  {:else}
                    Installation resolved automatically from the app.
                  {/if}
                  {#if status.auth.appKeySource === 'stored'}
                    Private key stored securely in <code>/data/github-app.pem</code> (mode 0600).
                  {:else}
                    Private key loaded from server environment.
                  {/if}
                  Installation tokens refresh automatically.
                </span>
              </div>
            </div>
            {#if status.auth.lastAppError}
              <div class="gh-callout error">
                <Icon name="warning" size={13} />
                <div>
                  <strong>GitHub App token error</strong>
                  <span>{status.auth.lastAppError}</span>
                </div>
              </div>
            {/if}
          {:else if status?.auth.envTokenConfigured}
            <div class="gh-callout ok">
              <Icon name="check" size={13} />
              <div>
                <strong>Environment token configured</strong>
                <span><code>KICTARCE_GITHUB_TOKEN</code> / <code>GITHUB_TOKEN</code> is used automatically.</span>
              </div>
            </div>
          {:else if !status?.auth.appConfigured && !status?.auth.hasStoredToken && !status?.auth.envTokenConfigured && !status?.auth.partialAppConfig}
            <div class="gh-callout info">
              <Icon name="info" size={13} />
              <div>
                <strong>No GitHub connection configured</strong>
                <span>
                  Add a personal access token below, or set <code>KICTARCE_GITHUB_APP_ID</code> and
                  <code>KICTARCE_GITHUB_APP_PRIVATE_KEY</code> (or <code>_PATH</code>) in Dokploy and redeploy.
                </span>
              </div>
            </div>
          {/if}

          <form class="gh-app-form" onsubmit={saveApp}>
            <div class="gh-subhead">
              <span>GitHub App credentials</span>
              <span class="gh-subhead-hint">
                {#if status?.auth.appKeySource === 'stored'}
                  Stored on server — upload a new .pem only to replace it
                {:else}
                  Recommended for private repositories; stored with 0600 permissions
                {/if}
              </span>
            </div>
            <div class="gh-app-row">
              <div class="gh-field">
                <label for="gh-app-id">App ID</label>
                <input
                  id="gh-app-id"
                  type="text"
                  inputmode="numeric"
                  bind:value={appIdInput}
                  placeholder="123456"
                  autocomplete="off"
                  disabled={appBusy}
                />
              </div>
              <div class="gh-field">
                <label for="gh-app-install">Installation ID <span>optional</span></label>
                <input
                  id="gh-app-install"
                  type="text"
                  inputmode="numeric"
                  bind:value={appInstallInput}
                  placeholder="auto-detect"
                  autocomplete="off"
                  disabled={appBusy}
                />
              </div>
              <div class="gh-field gh-key-field">
                <label for="gh-app-key">Private key (.pem)</label>
                <div class="gh-key-picker">
                  <input
                    bind:this={keyInput}
                    id="gh-app-key"
                    type="file"
                    accept=".pem,.key,application/x-pem-file,text/plain"
                    onchange={onKeyFileChange}
                    disabled={appBusy}
                    hidden
                  />
                  <button
                    type="button"
                    class="mini-btn gh-key-btn"
                    onclick={() => keyInput?.click()}
                    disabled={appBusy}
                  >
                    <Icon name="upload" size={12} />
                    {keyFile ? 'Change .pem' : status?.auth.appKeySource === 'stored' ? 'Replace .pem' : 'Choose .pem'}
                  </button>
                  <span class="gh-key-name" title={keyFile?.name || ''}>
                    {keyFile ? keyFile.name : status?.auth.appKeySource === 'stored' ? 'stored' : 'no file selected'}
                  </span>
                </div>
              </div>
              <div class="gh-app-actions">
                <button type="submit" class="mini-btn active" disabled={appBusy}>
                  {#if appBusy}<span class="spinner small"></span> Saving…{:else}<Icon name="shield" size={12} /> Save App{/if}
                </button>
                {#if status?.auth.storedAppConfigured}
                  <button type="button" class="mini-btn danger" onclick={removeApp} disabled={appBusy}>
                    Remove stored
                  </button>
                {/if}
              </div>
            </div>
          </form>

          <div class="gh-or"><span>or personal access token</span></div>

          <div class="gh-conn-row">
            <form class="gh-token-form" onsubmit={saveToken}>
              <label for="gh-token">
                {status?.auth.hasStoredToken ? 'Replace stored personal access token' : 'Personal access token'}
              </label>
              <div class="gh-token-input">
                <input
                  id="gh-token"
                  type="password"
                  bind:value={tokenInput}
                  placeholder={status?.auth.hasStoredToken ? 'Token stored — paste a new token to replace' : 'github_pat_… or ghp_…'}
                  autocomplete="off"
                  spellcheck="false"
                  disabled={tokenBusy}
                />
                <button type="submit" class="mini-btn active" disabled={tokenBusy || !tokenInput.trim()}>
                  {#if tokenBusy}<span class="spinner small"></span> Saving…{:else}<Icon name="check" size={12} /> Save{/if}
                </button>
                {#if status?.auth.hasStoredToken}
                  <button type="button" class="mini-btn danger" onclick={removeToken} disabled={tokenBusy}>
                    Remove
                  </button>
                {/if}
              </div>
              <p class="gh-hint">
                Stored server-side in <code>/data/sync.db</code>. Leave empty to use public repositories only.
              </p>
            </form>
            <div class="gh-test-col">
              <button class="mini-btn" onclick={testConnection} disabled={testBusy}>
                {#if testBusy}<span class="spinner small"></span> Testing…{:else}<Icon name="sync" size={12} /> Test connection{/if}
              </button>
              {#if testResult}
                <div class="gh-test-result" class:ok={testResult.ok} class:error={!testResult.ok}>
                  <Icon name={testResult.ok ? 'check' : 'warning'} size={12} />
                  <span>{testResult.message}</span>
                </div>
              {/if}
            </div>
          </div>

          <div class="gh-poll-note">
            <Icon name="refresh" size={12} />
            {#if status && status.pollInterval > 0}
              Checking tracked repositories every {status.pollInterval}s. Changes are pulled automatically and the open
              viewer refreshes via live events.
            {:else}
              Automatic polling is disabled (<code>KICTARCE_GITHUB_POLL_INTERVAL=0</code>). Use “Sync now”.
            {/if}
          </div>
        </section>

        <section class="gh-section">
          <div class="gh-section-head">
            <div>
              <h3>Tracked repositories</h3>
              <p>Repositories imported from Git are tracked automatically. Click Sync now to pull immediately.</p>
            </div>
            <div class="gh-section-actions">
              <button class="mini-btn" onclick={() => void load()} disabled={loading}>
                <Icon name="refresh" size={12} /> Refresh
              </button>
              <button
                class="mini-btn active"
                onclick={() => void syncAll()}
                disabled={syncingAll || !status?.repos.length}
              >
                {#if syncingAll}<span class="spinner small"></span> Syncing…{:else}<Icon name="sync" size={12} /> Sync all{/if}
              </button>
            </div>
          </div>

          {#if !status?.repos.length}
            <div class="gh-empty repos">
              <Icon name="github" size={18} />
              <strong>No tracked repositories yet</strong>
              <span>Use <b>Add project</b> → <b>Git repository</b> and paste a GitHub URL.</span>
            </div>
          {:else}
            <div class="gh-repo-list">
              {#each status.repos as repo (repo.folder)}
                <div class="gh-repo">
                  <div class="gh-repo-main">
                    <span class="gh-repo-dot {statusTone(repo)}"></span>
                    <div class="gh-repo-info">
                      <div class="gh-repo-title">
                        <strong>{repo.folder}</strong>
                        <span class="gh-chip"><Icon name="github" size={10} /> {repo.isGitHub ? 'GitHub' : 'Git'}</span>
                        {#if repo.branch}<span class="gh-chip mono">{repo.branch}</span>{/if}
                        {#if !repo.exists}<span class="gh-chip error">folder missing</span>{/if}
                      </div>
                      <div class="gh-repo-url" title={repo.url}>{repo.url}</div>
                      <div class="gh-repo-meta">
                        <span>commit <code>{shortCommit(repo.lastCommit)}</code></span>
                        <span>checked {formatTime(repo.lastChecked)}</span>
                        {#if repo.lastSynced}<span>updated {formatTime(repo.lastSynced)}</span>{/if}
                        {#if repo.projects.length}
                          <span>{repo.projects.length} project{repo.projects.length === 1 ? '' : 's'}</span>
                        {/if}
                      </div>
                      {#if repo.lastError}
                        <div class="gh-repo-error"><Icon name="warning" size={12} /> {repo.lastError}</div>
                      {/if}
                    </div>
                    <div class="gh-repo-actions">
                      <label class="gh-auto" title="Check and pull updates automatically">
                        <input
                          type="checkbox"
                          checked={repo.autoSync}
                          disabled={autoBusyFolder === repo.folder}
                          onchange={(e) => void toggleAuto(repo, (e.currentTarget as HTMLInputElement).checked)}
                        />
                        Auto
                      </label>
                      <button
                        class="mini-btn"
                        onclick={() => void syncRepo(repo)}
                        disabled={syncingFolder !== null || !repo.exists}
                      >
                        {#if syncingFolder === repo.folder}
                          <span class="spinner small"></span> Syncing…
                        {:else}
                          <Icon name="sync" size={12} /> Sync now
                        {/if}
                      </button>
                    </div>
                  </div>
                </div>
              {/each}
            </div>
          {/if}
        </section>

        {#if status?.auth.configured}
          <section class="gh-section">
            <div class="gh-section-head">
              <div>
                <h3>Available repositories</h3>
                <p>
                  Repositories accessible to your GitHub App / token. Add one to clone it into the internal folder and
                  enable auto-sync.
                </p>
              </div>
              <div class="gh-section-actions">
                <button class="mini-btn" onclick={() => void loadAvailable()} disabled={availableLoading}>
                  {#if availableLoading}
                    <span class="spinner small"></span> Loading…
                  {:else}
                    <Icon name="refresh" size={12} /> Refresh
                  {/if}
                </button>
              </div>
            </div>

            {#if availableLoaded && available.length}
              <div class="gh-avail-toolbar">
                <div class="gh-avail-search">
                  <Icon name="search" size={12} />
                  <input
                    bind:value={availableFilter}
                    placeholder="Filter repositories by name or branch…"
                    aria-label="Filter available repositories"
                  />
                </div>
                <span class="gh-avail-count">
                  {filteredAvailable.length} / {available.length}
                </span>
              </div>
            {/if}

            {#if availableLoading && !availableLoaded}
              <div class="gh-empty"><span class="spinner small"></span> Loading repositories from GitHub…</div>
            {:else if availableError}
              <div class="gh-callout error">
                <Icon name="warning" size={13} />
                <div>
                  <strong>Could not load repositories</strong>
                  <span>{availableError}</span>
                </div>
              </div>
            {:else if availableLoaded && !available.length}
              <div class="gh-empty repos">
                <Icon name="github" size={18} />
                <strong>No accessible repositories</strong>
                <span>
                  Make sure the GitHub App is installed on the repository or the token can access it.
                </span>
              </div>
            {:else if availableLoaded && !filteredAvailable.length}
              <div class="gh-empty">No repositories match your filter.</div>
            {:else if availableLoaded}
              <div class="gh-repo-list">
                {#each filteredAvailable as repo (repo.fullName)}
                  <div class="gh-repo">
                    <div class="gh-repo-main">
                      <span class="gh-avail-icon"><Icon name={repo.private ? 'lock' : 'github'} size={14} /></span>
                      <div class="gh-repo-info">
                        <div class="gh-repo-title">
                          <strong>{repo.fullName}</strong>
                          <span class="gh-chip">{repo.private ? 'private' : 'public'}</span>
                          {#if repo.archived}<span class="gh-chip error">archived</span>{/if}
                          {#if repo.defaultBranch}<span class="gh-chip mono">{repo.defaultBranch}</span>{/if}
                          {#if repo.tracked}<span class="gh-chip ok">tracked: {repo.trackedFolder}</span>{/if}
                        </div>
                        <div class="gh-repo-url" title={repo.cloneUrl}>{repo.cloneUrl}</div>
                        <div class="gh-repo-meta">
                          {#if repo.updatedAt}<span>updated {formatTime(repo.updatedAt)}</span>{/if}
                          {#if repo.tracked && repo.trackedFolder}<span>internal folder {repo.trackedFolder}</span>{/if}
                        </div>
                      </div>
                      <div class="gh-repo-actions">
                        {#if repo.tracked}
                          <button class="mini-btn" disabled><Icon name="check" size={12} /> Added</button>
                        {:else}
                          <button
                            class="mini-btn active"
                            onclick={() => void addRepository(repo)}
                            disabled={addBusyName !== null}
                          >
                            {#if addBusyName === repo.fullName}
                              <span class="spinner small"></span> Adding…
                            {:else}
                              <Icon name="plus" size={12} /> Add
                            {/if}
                          </button>
                        {/if}
                      </div>
                    </div>
                  </div>
                {/each}
              </div>
            {:else}
              <div class="gh-empty">Click Refresh to load repositories from GitHub.</div>
            {/if}
          </section>
        {/if}
      {/if}

      {#if error}
        <div class="gh-msg error" role="alert"><Icon name="warning" size={13} /><span>{error}</span></div>
      {:else if notice}
        <div class="gh-msg ok"><Icon name="check" size={13} /><span>{notice}</span></div>
      {/if}
    </div>

    <footer class="gh-foot">
      <span><Icon name="info" size={12} /> Pushed commits are fetched with depth 1 and hard-reset to the configured branch.</span>
      <button class="mini-btn" onclick={close}>Close</button>
    </footer>
  </div>
</div>

<style>
  .gh-backdrop {
    padding-top: 6vh;
    z-index: 88;
  }
  .gh-card {
    width: min(800px, calc(100vw - 24px));
    max-height: 86vh;
    display: flex;
    flex-direction: column;
    background: var(--panel);
    border: 1px solid var(--border-strong);
    border-radius: 14px;
    box-shadow: 0 24px 70px rgba(0, 0, 0, 0.5);
    overflow: hidden;
  }
  .gh-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 12px 15px;
    border-bottom: 1px solid var(--border);
  }
  .gh-heading {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  .gh-heading-icon {
    width: 34px;
    height: 34px;
    border-radius: 9px;
    display: grid;
    place-items: center;
    background: var(--accent-soft);
    color: var(--accent-strong);
    border: 1px solid var(--accent-border);
    flex: 0 0 auto;
  }
  .gh-heading h2 {
    margin: 0;
    font-size: 14px;
    font-weight: 700;
  }
  .gh-heading p {
    margin: 2px 0 0;
    font-size: 10.5px;
    color: var(--text-muted);
  }
  .gh-body {
    flex: 1 1 auto;
    overflow-y: auto;
    padding: 13px 15px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  .gh-section {
    display: flex;
    flex-direction: column;
    gap: 9px;
    padding: 11px 12px;
    border: 1px solid var(--border);
    border-radius: 10px;
    background: var(--panel-2);
  }
  .gh-section-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
  }
  .gh-section-head h3 {
    margin: 0;
    font-size: 12px;
    font-weight: 700;
  }
  .gh-section-head p {
    margin: 3px 0 0;
    font-size: 10.5px;
    line-height: 1.4;
    color: var(--text-muted);
  }
  .gh-section-head code,
  .gh-hint code,
  .gh-poll-note code,
  .gh-repo-meta code {
    font-family: var(--mono);
    font-size: 9.5px;
    color: var(--text-dim);
  }
  .gh-section-actions {
    display: flex;
    align-items: center;
    gap: 6px;
    flex: 0 0 auto;
  }
  .gh-mode-badge {
    flex: 0 0 auto;
    padding: 3px 8px;
    border-radius: 99px;
    border: 1px solid var(--border);
    background: var(--panel);
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--text-muted);
  }
  .gh-mode-badge.on {
    color: var(--green);
    border-color: rgba(69, 212, 131, 0.35);
    background: rgba(69, 212, 131, 0.08);
  }
  .gh-callout {
    display: flex;
    align-items: flex-start;
    gap: 8px;
    padding: 8px 10px;
    border-radius: 8px;
    font-size: 10.5px;
    line-height: 1.4;
  }
  .gh-callout.ok {
    border: 1px solid rgba(69, 212, 131, 0.3);
    background: rgba(69, 212, 131, 0.07);
    color: var(--text-dim);
  }
  .gh-callout.ok > :global(svg) {
    color: var(--green);
    flex: 0 0 auto;
    margin-top: 1px;
  }
  .gh-callout.error {
    border: 1px solid rgba(255, 107, 116, 0.35);
    background: rgba(255, 107, 116, 0.08);
    color: var(--red);
  }
  .gh-callout.error > :global(svg) {
    flex: 0 0 auto;
    margin-top: 1px;
  }
  .gh-callout.info {
    border: 1px solid var(--border);
    background: var(--panel);
    color: var(--text-muted);
  }
  .gh-callout.info > :global(svg) {
    color: var(--accent);
    flex: 0 0 auto;
    margin-top: 1px;
  }
  .gh-callout strong {
    display: block;
    color: var(--text);
    font-size: 11px;
    margin-bottom: 1px;
  }
  .gh-callout span {
    display: block;
  }
  .gh-app-form {
    display: flex;
    flex-direction: column;
    gap: 7px;
    padding: 9px 10px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--panel);
  }
  .gh-subhead {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 8px;
    flex-wrap: wrap;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--text-muted);
  }
  .gh-subhead-hint {
    font-size: 9.5px;
    font-weight: 500;
    letter-spacing: 0;
    text-transform: none;
    color: var(--text-muted);
  }
  .gh-app-row {
    display: grid;
    grid-template-columns: 0.75fr 0.85fr 1.25fr auto;
    gap: 8px;
    align-items: end;
  }
  .gh-field {
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }
  .gh-field label {
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--text-muted);
  }
  .gh-field label span {
    font-weight: 500;
    letter-spacing: 0;
    text-transform: none;
    opacity: 0.75;
  }
  .gh-field input {
    height: 28px;
    min-width: 0;
    font-size: 11px;
    font-family: var(--mono);
  }
  .gh-key-picker {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .gh-key-btn {
    height: 28px;
    padding: 0 8px;
    flex: 0 0 auto;
    font-size: 10px;
  }
  .gh-key-name {
    font-family: var(--mono);
    font-size: 9.5px;
    color: var(--text-muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .gh-app-actions {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .gh-app-actions .mini-btn {
    height: 28px;
    padding: 0 8px;
    font-size: 10px;
    white-space: nowrap;
  }
  .gh-or {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 9.5px;
    color: var(--text-muted);
  }
  .gh-or::before,
  .gh-or::after {
    content: '';
    flex: 1 1 auto;
    height: 1px;
    background: var(--border);
  }
  .gh-conn-row {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 12px;
    align-items: start;
  }
  .gh-token-form {
    display: flex;
    flex-direction: column;
    gap: 5px;
    min-width: 0;
  }
  .gh-token-form label {
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--text-muted);
  }
  .gh-token-input {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .gh-token-input input {
    flex: 1 1 auto;
    min-width: 0;
    height: 29px;
    font-family: var(--mono);
    font-size: 10.5px;
  }
  .gh-token-input .mini-btn {
    height: 29px;
    padding: 0 9px;
    flex: 0 0 auto;
  }
  .gh-hint {
    margin: 1px 0 0;
    font-size: 9.5px;
    color: var(--text-muted);
    line-height: 1.4;
  }
  .gh-test-col {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 5px;
    padding-top: 16px;
    max-width: 250px;
  }
  .gh-test-col .mini-btn {
    height: 29px;
    padding: 0 9px;
    flex: 0 0 auto;
  }
  .gh-test-result {
    display: flex;
    align-items: flex-start;
    gap: 5px;
    font-size: 10px;
    line-height: 1.35;
    text-align: right;
  }
  .gh-test-result.ok {
    color: var(--green);
  }
  .gh-test-result.error {
    color: var(--red);
  }
  .gh-poll-note {
    display: flex;
    align-items: center;
    gap: 6px;
    padding-top: 8px;
    border-top: 1px solid var(--border);
    font-size: 10px;
    color: var(--text-muted);
  }
  .gh-empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 5px;
    padding: 24px 12px;
    color: var(--text-muted);
    font-size: 11px;
    text-align: center;
  }
  .gh-empty.repos strong {
    color: var(--text-dim);
    font-size: 11.5px;
  }
  .gh-empty.repos span {
    font-size: 10.5px;
  }
  .gh-repo-list {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .gh-avail-toolbar {
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .gh-avail-search {
    flex: 1 1 auto;
    display: flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 8px;
    background: var(--input-bg);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text-muted);
  }
  .gh-avail-search:focus-within {
    border-color: var(--accent-border);
    box-shadow: 0 0 0 2px var(--accent-soft);
  }
  .gh-avail-search input {
    flex: 1 1 auto;
    min-width: 0;
    height: 100%;
    padding: 0;
    border: none;
    background: transparent;
    box-shadow: none;
    font-size: 11px;
  }
  .gh-avail-search input:focus {
    box-shadow: none;
  }
  .gh-avail-count {
    flex: 0 0 auto;
    font-size: 9.5px;
    color: var(--text-muted);
    font-family: var(--mono);
  }
  .gh-avail-icon {
    width: 26px;
    height: 26px;
    border-radius: 7px;
    display: grid;
    place-items: center;
    flex: 0 0 auto;
    background: var(--panel-2);
    border: 1px solid var(--border);
    color: var(--text-muted);
  }
  .gh-chip.ok {
    color: var(--green);
    border-color: rgba(69, 212, 131, 0.35);
    background: rgba(69, 212, 131, 0.08);
  }
  .gh-repo {
    border: 1px solid var(--border);
    border-radius: 9px;
    background: var(--panel);
    padding: 9px 10px;
  }
  .gh-repo-main {
    display: flex;
    align-items: flex-start;
    gap: 9px;
  }
  .gh-repo-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    margin-top: 5px;
    flex: 0 0 auto;
    background: var(--text-muted);
    box-shadow: 0 0 0 3px rgba(125, 145, 170, 0.12);
  }
  .gh-repo-dot.ok {
    background: var(--green);
    box-shadow: 0 0 0 3px rgba(69, 212, 131, 0.12);
  }
  .gh-repo-dot.warn {
    background: var(--amber);
    box-shadow: 0 0 0 3px rgba(241, 184, 91, 0.12);
  }
  .gh-repo-dot.error {
    background: var(--red);
    box-shadow: 0 0 0 3px rgba(255, 107, 116, 0.12);
  }
  .gh-repo-info {
    flex: 1 1 auto;
    min-width: 0;
  }
  .gh-repo-title {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
    font-size: 11.5px;
  }
  .gh-chip {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    padding: 1px 5px;
    border-radius: 4px;
    border: 1px solid var(--border);
    color: var(--text-muted);
    font-size: 9px;
    font-weight: 600;
  }
  .gh-chip.mono {
    font-family: var(--mono);
  }
  .gh-chip.error {
    color: var(--red);
    border-color: rgba(255, 107, 116, 0.35);
  }
  .gh-repo-url {
    margin-top: 2px;
    font-family: var(--mono);
    font-size: 9.5px;
    color: var(--text-muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .gh-repo-meta {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 10px;
    margin-top: 5px;
    font-size: 9.5px;
    color: var(--text-muted);
  }
  .gh-repo-error {
    display: flex;
    align-items: flex-start;
    gap: 5px;
    margin-top: 6px;
    padding: 5px 7px;
    border-radius: 6px;
    border: 1px solid rgba(255, 107, 116, 0.3);
    background: rgba(255, 107, 116, 0.07);
    color: var(--red);
    font-size: 10px;
    line-height: 1.35;
    overflow-wrap: anywhere;
  }
  .gh-repo-actions {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 5px;
    flex: 0 0 auto;
  }
  .gh-repo-actions .mini-btn {
    height: 25px;
    padding: 0 8px;
    font-size: 10px;
  }
  .gh-auto {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-size: 10px;
    color: var(--text-muted);
    cursor: pointer;
  }
  .gh-auto input {
    width: auto;
    height: auto;
    margin: 0;
  }
  .gh-msg {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    padding: 8px 10px;
    border-radius: 8px;
    font-size: 10.5px;
    line-height: 1.4;
  }
  .gh-msg.error {
    border: 1px solid rgba(255, 107, 116, 0.35);
    background: rgba(255, 107, 116, 0.09);
    color: var(--red);
  }
  .gh-msg.ok {
    border: 1px solid rgba(69, 212, 131, 0.3);
    background: rgba(69, 212, 131, 0.08);
    color: var(--green);
  }
  .gh-foot {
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
  .gh-foot span {
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .gh-foot .mini-btn {
    height: 25px;
    padding: 0 10px;
  }
  .spinner.small {
    width: 10px;
    height: 10px;
    border-width: 1.5px;
  }
  @media (max-width: 700px) {
    .gh-app-row {
      grid-template-columns: 1fr 1fr;
    }
    .gh-key-field,
    .gh-app-actions {
      grid-column: 1 / -1;
    }
    .gh-app-actions {
      flex-direction: row;
    }
    .gh-conn-row {
      grid-template-columns: 1fr;
    }
    .gh-test-col {
      align-items: flex-start;
      max-width: none;
      padding-top: 0;
    }
    .gh-test-result {
      text-align: left;
    }
    .gh-section-head {
      flex-direction: column;
    }
    .gh-repo-main {
      flex-wrap: wrap;
    }
    .gh-repo-actions {
      flex-direction: row;
      width: 100%;
      justify-content: space-between;
    }
  }
</style>
