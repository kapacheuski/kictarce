<script lang="ts">
  import { onMount } from 'svelte';
  import { app } from '../lib/state.svelte';
  import { fetchImportInfo, importGitProject, uploadProjectZip } from '../lib/api';
  import type { ImportInfo } from '../lib/types';
  import Icon from './Icon.svelte';

  let tab = $state<'git' | 'upload'>('git');
  let url = $state('');
  let branch = $state('');
  let folder = $state('');
  let file = $state<File | null>(null);
  let fileInput: HTMLInputElement | undefined = $state();
  let dragging = $state(false);
  let info = $state<ImportInfo | null>(null);
  let busy = $state(false);
  let error = $state('');

  onMount(() => {
    void fetchImportInfo()
      .then((res) => {
        info = res;
        if (!res.gitAvailable && tab === 'git') tab = 'upload';
      })
      .catch(() => {});
  });

  const maxUploadMb = $derived(info ? Math.floor(info.maxUploadBytes / (1024 * 1024)) : 512);

  function close() {
    if (busy) return;
    app.closeImportDialog();
  }

  function chooseFile(e: Event) {
    const input = e.currentTarget as HTMLInputElement;
    const selected = input.files?.[0] || null;
    if (selected) {
      file = selected;
      error = '';
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    dragging = false;
    const dropped = e.dataTransfer?.files?.[0];
    if (dropped) {
      file = dropped;
      error = '';
    }
  }

  async function afterImport(result: { folder: string; projects: string[] }) {
    await app.refreshProjects();
    app.closeImportDialog();
    const first = result.projects[0];
    app.showToast(`Added ${first || result.folder}`, 'info');
    if (first) await app.openProject(first);
  }

  async function submitGit(e: Event) {
    e.preventDefault();
    if (busy) return;
    if (!url.trim()) {
      error = 'Enter a Git repository URL.';
      return;
    }
    busy = true;
    error = '';
    try {
      const result = await importGitProject({
        url: url.trim(),
        branch: branch.trim() || undefined,
        folder: folder.trim() || undefined,
      });
      await afterImport(result);
    } catch (err) {
      error = (err as Error).message;
    } finally {
      busy = false;
    }
  }

  async function submitUpload(e: Event) {
    e.preventDefault();
    if (busy) return;
    if (!file) {
      error = 'Choose a ZIP archive containing a KiCad project.';
      return;
    }
    if (info && file.size > info.maxUploadBytes) {
      error = `File is larger than the ${maxUploadMb} MB upload limit.`;
      return;
    }
    busy = true;
    error = '';
    try {
      const result = await uploadProjectZip(file, folder.trim() || undefined);
      await afterImport(result);
    } catch (err) {
      error = (err as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<div
  class="modal-backdrop import-backdrop"
  role="presentation"
  onclick={(e) => {
    if (e.target === e.currentTarget) close();
  }}
>
  <div class="import-card" role="dialog" aria-modal="true" aria-label="Add project">
    <header class="import-header">
      <div class="import-heading">
        <span class="import-heading-icon"><Icon name="plus" size={17} /></span>
        <div>
          <h2>Add project</h2>
          <p>Load a KiCad project later from a Git repository or a ZIP archive into the internal folder.</p>
        </div>
      </div>
      <button class="icon-btn" onclick={close} disabled={busy} title="Close" aria-label="Close">
        <Icon name="close" size={15} />
      </button>
    </header>

    <div class="import-tabs">
      <button class:active={tab === 'git'} onclick={() => { tab = 'git'; error = ''; }} disabled={busy}>
        <Icon name="download" size={13} /> Git repository
      </button>
      <button class:active={tab === 'upload'} onclick={() => { tab = 'upload'; error = ''; }} disabled={busy}>
        <Icon name="upload" size={13} /> Upload ZIP
      </button>
    </div>

    {#if tab === 'git'}
      <form class="import-form" onsubmit={submitGit}>
        <label for="import-git-url">Repository URL</label>
        <input
          id="import-git-url"
          type="text"
          bind:value={url}
          placeholder="https://github.com/user/my-kicad-project.git"
          disabled={busy}
          autocomplete="off"
        />
        <div class="import-row">
          <div>
            <label for="import-git-branch">Branch <span>optional</span></label>
            <input
              id="import-git-branch"
              type="text"
              bind:value={branch}
              placeholder="main"
              disabled={busy}
              autocomplete="off"
            />
          </div>
          <div>
            <label for="import-git-folder">Folder name <span>optional</span></label>
            <input
              id="import-git-folder"
              type="text"
              bind:value={folder}
              placeholder="derived from repository"
              disabled={busy}
              autocomplete="off"
            />
          </div>
        </div>
        {#if info?.gitAvailable === false}
          <p class="import-warn"><Icon name="warning" size={13} /> git is not installed on this server.</p>
        {/if}
        <p class="import-hint">
          Clones with depth 1 into the internal projects folder. The repository must contain a
          <code>.kicad_pro</code> or <code>.kicad_sch</code> file. GitHub repositories are tracked
          for automatic updates after import; connect a token in <strong>GitHub</strong> settings for
          private repositories or faster polling.
        </p>
        {#if info?.githubConfigured === false}
          <p class="import-warn">
            <Icon name="info" size={13} /> No GitHub token configured — public repositories work, private
            repositories need a token or GitHub App.
          </p>
        {/if}
        <footer class="import-actions">
          <button type="button" class="mini-btn" onclick={close} disabled={busy}>Cancel</button>
          <button type="submit" class="mini-btn active import-submit" disabled={busy || info?.gitAvailable === false}>
            {#if busy}<span class="spinner small"></span> Cloning…{:else}<Icon name="download" size={12} /> Clone project{/if}
          </button>
        </footer>
      </form>
    {:else}
      <form class="import-form" onsubmit={submitUpload}>
        <label for="import-zip-file">Project ZIP archive</label>
        <div
          class="import-dropzone"
          class:dragging
          role="button"
          tabindex="0"
          onclick={() => fileInput?.click()}
          onkeydown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') {
              e.preventDefault();
              fileInput?.click();
            }
          }}
          ondragover={(e) => {
            e.preventDefault();
            dragging = true;
          }}
          ondragleave={() => (dragging = false)}
          ondrop={onDrop}
        >
          <Icon name="upload" size={20} />
          {#if file}
            <strong>{file.name}</strong>
            <span>{(file.size / (1024 * 1024)).toFixed(2)} MB · click or drop to change</span>
          {:else}
            <strong>Drop a ZIP archive here</strong>
            <span>or click to choose a file (max {maxUploadMb} MB)</span>
          {/if}
          <input
            bind:this={fileInput}
            type="file"
            accept=".zip,application/zip"
            onchange={chooseFile}
            disabled={busy}
            hidden
          />
        </div>
        <label for="import-zip-folder">Folder name <span>optional</span></label>
        <input
          id="import-zip-folder"
          type="text"
          bind:value={folder}
          placeholder="derived from archive name"
          disabled={busy}
          autocomplete="off"
        />
        <p class="import-hint">
          Extract the archive into the internal projects folder. Archives with a single top-level
          folder are imported using that folder name.
        </p>
        <footer class="import-actions">
          <button type="button" class="mini-btn" onclick={close} disabled={busy}>Cancel</button>
          <button type="submit" class="mini-btn active import-submit" disabled={busy || !file}>
            {#if busy}<span class="spinner small"></span> Uploading…{:else}<Icon name="upload" size={12} /> Upload project{/if}
          </button>
        </footer>
      </form>
    {/if}

    {#if error}
      <div class="import-error"><Icon name="warning" size={13} /><span>{error}</span></div>
    {/if}

    {#if info?.internalDir}
      <div class="import-target" title={info.internalDir}>
        <Icon name="folder" size={12} />
        <span>Internal projects folder: <code>{info.internalDir}</code></span>
      </div>
    {/if}
  </div>
</div>

<style>
  .import-backdrop {
    padding-top: 10vh;
    z-index: 90;
  }
  .import-card {
    width: min(620px, calc(100vw - 24px));
    background: var(--panel);
    border: 1px solid var(--border-strong);
    border-radius: 14px;
    box-shadow: 0 24px 70px rgba(0, 0, 0, 0.5);
    overflow: hidden;
    animation: palette-in 140ms ease;
  }
  .import-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 12px 15px;
    border-bottom: 1px solid var(--border);
  }
  .import-heading {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  .import-heading-icon {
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
  .import-heading h2 {
    margin: 0;
    font-size: 14px;
    font-weight: 700;
  }
  .import-heading p {
    margin: 2px 0 0;
    font-size: 11px;
    color: var(--text-muted);
  }
  .import-tabs {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 2px;
    padding: 6px 12px 0;
    background: var(--panel-2);
    border-bottom: 1px solid var(--border);
  }
  .import-tabs button {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    height: 31px;
    border-radius: 7px 7px 0 0;
    color: var(--text-muted);
    font-size: 11px;
    font-weight: 600;
  }
  .import-tabs button:hover {
    color: var(--text);
  }
  .import-tabs button.active {
    color: var(--accent-strong);
    background: var(--panel);
    box-shadow: inset 0 0 0 1px var(--border);
  }
  .import-form {
    padding: 13px 15px 0;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .import-form label {
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--text-muted);
  }
  .import-form label span {
    font-weight: 500;
    letter-spacing: 0;
    text-transform: none;
    opacity: 0.75;
  }
  .import-form input[type='text'] {
    width: 100%;
    height: 31px;
    font-family: var(--mono);
    font-size: 11px;
  }
  .import-row {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 9px;
    margin-top: 3px;
  }
  .import-row > div {
    display: flex;
    flex-direction: column;
    gap: 5px;
  }
  .import-hint {
    margin: 3px 0 0;
    font-size: 10px;
    color: var(--text-muted);
    line-height: 1.4;
  }
  .import-hint code {
    font-family: var(--mono);
    font-size: 9.5px;
    color: var(--text-dim);
  }
  .import-warn {
    display: flex;
    align-items: center;
    gap: 5px;
    margin: 4px 0 0;
    font-size: 10.5px;
    color: var(--amber);
  }
  .import-dropzone {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 5px;
    min-height: 120px;
    padding: 14px;
    border-radius: 9px;
    border: 1px dashed var(--border-strong);
    background: var(--panel-2);
    color: var(--text-muted);
    cursor: pointer;
    text-align: center;
    transition: border-color 120ms ease, background 120ms ease;
  }
  .import-dropzone:hover,
  .import-dropzone.dragging {
    border-color: var(--accent-border);
    background: var(--accent-soft);
    color: var(--text-dim);
  }
  .import-dropzone strong {
    font-family: var(--mono);
    font-size: 11px;
    font-weight: 600;
    color: var(--text);
    overflow-wrap: anywhere;
  }
  .import-dropzone span {
    font-size: 10px;
    color: var(--text-muted);
  }
  .import-actions {
    display: flex;
    justify-content: flex-end;
    gap: 7px;
    padding: 11px 0 12px;
    margin-top: 4px;
    border-top: 1px solid var(--border);
  }
  .import-submit {
    height: 26px;
    padding: 0 10px;
  }
  .import-error {
    display: flex;
    align-items: flex-start;
    gap: 6px;
    margin: 0 15px 2px;
    padding: 7px 9px;
    border-radius: 7px;
    border: 1px solid rgba(255, 107, 116, 0.35);
    background: rgba(255, 107, 116, 0.09);
    color: var(--red);
    font-size: 10.5px;
    line-height: 1.35;
  }
  .import-target {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 7px 15px;
    border-top: 1px solid var(--border);
    background: var(--panel-2);
    color: var(--text-muted);
    font-size: 10px;
    overflow: hidden;
  }
  .import-target span {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .import-target code {
    font-family: var(--mono);
    font-size: 9.5px;
    color: var(--text-dim);
  }
  .spinner.small {
    width: 10px;
    height: 10px;
    border-width: 1.5px;
  }
  @media (max-width: 560px) {
    .import-row {
      grid-template-columns: 1fr;
    }
  }
</style>
