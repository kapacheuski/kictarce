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

  const split = $derived(app.viewMode !== 'schematic' && app.viewMode !== 'pcb');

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
  <!--
    Both panes stay mounted and are hidden with CSS when not shown, so
    switching view mode never tears down / recreates WebGL contexts and the
    built scenes survive the switch.
  -->
  <div
    class="pane-wrap"
    class:single={app.viewMode === 'schematic'}
    class:left={split}
    class:top={split}
    class:pane-hidden={app.viewMode === 'pcb'}
    class:active-pane={app.activePane === 'schematic'}
    style={split ? `flex: 0 0 calc(${app.divider * 100}% - 4px)` : ''}
  >
    <CanvasPane kind="schematic" />
  </div>
  {#if split}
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
  {/if}
  <div
    class="pane-wrap"
    class:single={app.viewMode === 'pcb'}
    class:right={split}
    class:bottom={split}
    class:pane-fill={split}
    class:pane-hidden={app.viewMode === 'schematic'}
    class:active-pane={app.activePane === 'pcb'}
  >
    <CanvasPane kind="pcb" />
  </div>
</div>

<style>
  .pane-hidden {
    display: none;
  }
</style>
