<script lang="ts">
  import type { PdfTheme } from '../lib/pdfExport';
  import Icon from './Icon.svelte';

  let {
    kind,
    initialTheme,
    busy,
    sheetCount = 0,
    onExport,
    onClose,
  }: {
    kind: 'schematic' | 'pcb';
    initialTheme: PdfTheme;
    busy: boolean;
    sheetCount?: number;
    onExport: (theme: PdfTheme, allSheets: boolean) => void;
    onClose: () => void;
  } = $props();

  let theme = $state<PdfTheme>('dark');
  let allSheets = $state(false);
  const canExportAllSheets = $derived(kind === 'schematic' && sheetCount > 1);
  $effect(() => {
    theme = initialTheme;
  });

  function handleKeydown(e: KeyboardEvent) {
    if (busy) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      onClose();
    } else if (e.key === 'Enter') {
      e.preventDefault();
      onExport(theme, canExportAllSheets && allSheets);
    }
  }
</script>

<svelte:window onkeydown={handleKeydown} />

<div
  class="modal-backdrop pdf-backdrop"
  role="presentation"
  onclick={(e) => {
    if (e.target === e.currentTarget && !busy) onClose();
  }}
>
  <div class="pdf-dialog" role="dialog" aria-modal="true" aria-label="Export PDF">
    <header class="pdf-head">
      <div class="pdf-heading">
        <span class="pdf-heading-icon"><Icon name="download" size={17} /></span>
        <div>
          <h2>
            Export {kind === 'schematic' ? (allSheets ? 'all schematic sheets' : 'schematic sheet') : 'PCB board'} as PDF
          </h2>
          <p>
            {#if kind === 'schematic' && allSheets}
              Vector PDF · one page per schematic sheet ({sheetCount} pages).
            {:else}
              Vector PDF · page size matches the displayed sheet.
            {/if}
          </p>
        </div>
      </div>
      <button class="icon-btn" onclick={onClose} disabled={busy} title="Close" aria-label="Close">
        <Icon name="close" size={15} />
      </button>
    </header>

    {#if canExportAllSheets}
      <div class="pdf-scope" role="radiogroup" aria-label="Sheets to export">
        <button
          type="button"
          class="pdf-scope-option"
          class:active={!allSheets}
          role="radio"
          aria-checked={!allSheets}
          onclick={() => (allSheets = false)}
        >
          <strong>Current sheet</strong>
          <span>Only the sheet displayed in the viewport</span>
        </button>
        <button
          type="button"
          class="pdf-scope-option"
          class:active={allSheets}
          role="radio"
          aria-checked={allSheets}
          onclick={() => (allSheets = true)}
        >
          <strong>All sheets ({sheetCount})</strong>
          <span>Every schematic sheet in one multi-page PDF</span>
        </button>
      </div>
    {/if}

    <div class="pdf-theme-grid" role="radiogroup" aria-label="PDF theme">
      <button
        type="button"
        class="pdf-theme-option"
        class:active={theme === 'light'}
        role="radio"
        aria-checked={theme === 'light'}
        onclick={() => (theme = 'light')}
      >
        <span class="pdf-swatch light">
          <span class="pdf-swatch-paper"><span class="pdf-swatch-wire"></span><span class="pdf-swatch-chip"></span></span>
        </span>
        <span class="pdf-theme-label">
          <strong>Light</strong>
          <span>White paper, dark lines — best for printing</span>
        </span>
      </button>
      <button
        type="button"
        class="pdf-theme-option"
        class:active={theme === 'dark'}
        role="radio"
        aria-checked={theme === 'dark'}
        onclick={() => (theme = 'dark')}
      >
        <span class="pdf-swatch dark">
          <span class="pdf-swatch-paper"><span class="pdf-swatch-wire"></span><span class="pdf-swatch-chip"></span></span>
        </span>
        <span class="pdf-theme-label">
          <strong>Dark</strong>
          <span>Dark paper and bright lines — matches dark mode</span>
        </span>
      </button>
    </div>

    <footer class="pdf-actions">
      <span class="pdf-note">
        {theme === 'light' ? 'Light theme' : 'Dark theme'} · all geometry and text are vector
      </span>
      <div class="pdf-action-buttons">
        <button type="button" class="pdf-btn" onclick={onClose} disabled={busy}>Cancel</button>
        <button
          type="button"
          class="pdf-btn primary"
          onclick={() => onExport(theme, canExportAllSheets && allSheets)}
          disabled={busy}
        >
          {#if busy}
            <span class="spinner small"></span> Exporting…
          {:else}
            <Icon name="download" size={13} /> Export PDF
          {/if}
        </button>
      </div>
    </footer>
  </div>
</div>

<style>
  .pdf-backdrop {
    z-index: 90;
    padding-top: 14vh;
  }
  .pdf-dialog {
    width: min(560px, calc(100vw - 28px));
    background: var(--panel);
    border: 1px solid var(--border-strong);
    border-radius: 14px;
    box-shadow: 0 24px 70px rgba(0, 0, 0, 0.5);
    padding: 18px;
    display: flex;
    flex-direction: column;
    gap: 16px;
    animation: palette-in 140ms ease;
  }
  .pdf-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
  }
  .pdf-heading {
    display: flex;
    gap: 11px;
    align-items: flex-start;
  }
  .pdf-heading-icon {
    width: 34px;
    height: 34px;
    border-radius: 9px;
    display: grid;
    place-items: center;
    background: var(--accent-soft);
    color: var(--accent-strong);
    flex: 0 0 auto;
  }
  .pdf-heading h2 {
    margin: 0;
    font-size: 15px;
    font-weight: 650;
  }
  .pdf-heading p {
    margin: 4px 0 0;
    font-size: 11.5px;
    color: var(--text-muted);
  }
  .pdf-scope {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px;
  }
  .pdf-scope-option {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 9px 11px;
    border-radius: 9px;
    border: 1px solid var(--border);
    background: var(--panel-2);
    color: var(--text);
    font: inherit;
    text-align: left;
    cursor: pointer;
  }
  .pdf-scope-option span {
    font-size: 10.5px;
    color: var(--text-muted);
  }
  .pdf-scope-option strong {
    font-size: 12px;
  }
  .pdf-scope-option:hover {
    border-color: var(--border-strong);
  }
  .pdf-scope-option.active {
    border-color: var(--accent);
    box-shadow: 0 0 0 2px var(--accent-soft);
  }
  .pdf-theme-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px;
  }
  .pdf-theme-option {
    display: flex;
    flex-direction: column;
    align-items: stretch;
    gap: 9px;
    padding: 10px;
    border-radius: 10px;
    border: 1px solid var(--border);
    background: var(--panel-2);
    color: var(--text);
    cursor: pointer;
    text-align: left;
    font: inherit;
  }
  .pdf-theme-option:hover {
    border-color: var(--border-strong);
  }
  .pdf-theme-option.active {
    border-color: var(--accent);
    box-shadow: 0 0 0 2px var(--accent-soft);
  }
  .pdf-swatch {
    height: 76px;
    border-radius: 7px;
    padding: 10px;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .pdf-swatch.light {
    background: #f3f5f8;
  }
  .pdf-swatch.dark {
    background: #0b1119;
  }
  .pdf-swatch-paper {
    width: 100%;
    height: 100%;
    border-radius: 3px;
    position: relative;
    border: 1px solid rgba(120, 135, 150, 0.45);
  }
  .pdf-swatch.light .pdf-swatch-paper {
    background: #ffffff;
  }
  .pdf-swatch.dark .pdf-swatch-paper {
    background: #0e1620;
  }
  .pdf-swatch-wire {
    position: absolute;
    left: 12px;
    top: 27px;
    width: 54px;
    height: 3px;
    border-radius: 2px;
    transform: rotate(-18deg);
  }
  .pdf-swatch.light .pdf-swatch-wire {
    background: #0a8f3c;
  }
  .pdf-swatch.dark .pdf-swatch-wire {
    background: #3ecf6e;
  }
  .pdf-swatch-chip {
    position: absolute;
    right: 28px;
    top: 16px;
    width: 42px;
    height: 34px;
    border-radius: 3px;
  }
  .pdf-swatch.light .pdf-swatch-chip {
    background: #162638;
    box-shadow: 0 0 0 2px #cbd7e4;
  }
  .pdf-swatch.dark .pdf-swatch-chip {
    background: #cbd7e4;
    box-shadow: 0 0 0 2px #162638;
  }
  .pdf-theme-label {
    display: flex;
    flex-direction: column;
    gap: 2px;
    font-size: 11px;
    color: var(--text-muted);
  }
  .pdf-theme-label strong {
    font-size: 12px;
    color: var(--text);
  }
  .pdf-actions {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }
  .pdf-note {
    font-size: 10.5px;
    color: var(--text-muted);
  }
  .pdf-action-buttons {
    display: flex;
    gap: 8px;
  }
  .pdf-btn {
    height: 30px;
    padding: 0 12px;
    border-radius: 7px;
    border: 1px solid var(--border);
    background: var(--panel-2);
    color: var(--text);
    font: inherit;
    font-size: 12px;
    font-weight: 600;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    cursor: pointer;
  }
  .pdf-btn:hover:not(:disabled) {
    border-color: var(--border-strong);
  }
  .pdf-btn.primary {
    background: var(--accent);
    border-color: var(--accent);
    color: #fff;
  }
  .pdf-btn:disabled {
    opacity: 0.6;
    cursor: default;
  }
</style>
