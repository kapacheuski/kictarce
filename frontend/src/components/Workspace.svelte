<script lang="ts">
  import { app } from '../lib/state.svelte';
  import CanvasPane from './CanvasPane.svelte';

  let workspaceEl: HTMLDivElement | undefined = $state();
  let dragging = $state(false);

  function startDrag(e: PointerEvent) {
    e.preventDefault();
    dragging = true;
    const target = e.currentTarget as HTMLElement;
    try {
      target.setPointerCapture(e.pointerId);
    } catch {}
    const onMove = (ev: PointerEvent) => {
      if (!workspaceEl) return;
      const rect = workspaceEl.getBoundingClientRect();
      let ratio: number;
      if (app.splitOrientation === 'vertical') {
        ratio = (ev.clientX - rect.left) / rect.width;
      } else {
        ratio = (ev.clientY - rect.top) / rect.height;
      }
      app.divider = Math.max(0.22, Math.min(0.78, ratio));
    };
    const onUp = (ev: PointerEvent) => {
      dragging = false;
      try {
        target.releasePointerCapture(ev.pointerId);
      } catch {}
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  }

  function resetDivider() {
    app.divider = 0.5;
  }
</script>

<div
  class="workspace"
  class:split-vertical={app.viewMode === 'split' && app.splitOrientation === 'vertical'}
  class:split-horizontal={app.viewMode === 'split' && app.splitOrientation === 'horizontal'}
  bind:this={workspaceEl}
>
  {#if app.viewMode === 'schematic'}
    <div class="pane-wrap single" class:active-pane={app.activePane === 'schematic'}>
      <CanvasPane kind="schematic" />
    </div>
  {:else if app.viewMode === 'pcb'}
    <div class="pane-wrap single" class:active-pane={app.activePane === 'pcb'}>
      <CanvasPane kind="pcb" />
    </div>
  {:else}
    <div
      class="pane-wrap left top"
      class:active-pane={app.activePane === 'schematic'}
      style={app.splitOrientation === 'vertical'
        ? `flex: 0 0 calc(${app.divider * 100}% - 4px)`
        : `flex: 0 0 calc(${app.divider * 100}% - 4px)`}
    >
      <CanvasPane kind="schematic" />
    </div>
    <div
      class="split-divider"
      class:dragging
      role="separator"
      aria-orientation={app.splitOrientation === 'vertical' ? 'vertical' : 'horizontal'}
      aria-label="Resize panes"
      ondblclick={resetDivider}
      onpointerdown={startDrag}
    >
      <span class="grip"></span>
    </div>
    <div class="pane-wrap right bottom pane-fill" class:active-pane={app.activePane === 'pcb'}>
      <CanvasPane kind="pcb" />
    </div>
  {/if}
</div>
