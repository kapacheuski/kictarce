<script lang="ts">
  import { app } from '../lib/state.svelte';
  import CanvasPane from './CanvasPane.svelte';
  import Board3DView from './Board3DView.svelte';

  let workspaceEl: HTMLDivElement | undefined = $state();
  let secondaryEl: HTMLDivElement | undefined = $state();
  let dragging = $state<'' | 'main' | 'secondary'>('');

  function startDrag(e: PointerEvent, which: 'main' | 'secondary') {
    e.preventDefault();
    dragging = which;
    const target = e.currentTarget as HTMLElement;
    try {
      target.setPointerCapture(e.pointerId);
    } catch {}
    const onMove = (ev: PointerEvent) => {
      const el = which === 'main' ? workspaceEl : secondaryEl;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      // The secondary column splits across the main split direction.
      const alongX = (app.splitOrientation === 'vertical') === (which === 'main');
      const ratio = alongX ? (ev.clientX - rect.left) / rect.width : (ev.clientY - rect.top) / rect.height;
      const clamped = Math.max(0.15, Math.min(0.85, ratio));
      if (which === 'main') app.divider = Math.max(0.22, Math.min(0.78, ratio));
      else app.divider3d = clamped;
    };
    const onUp = (ev: PointerEvent) => {
      dragging = '';
      try {
        target.releasePointerCapture(ev.pointerId);
      } catch {}
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  }

  const split = $derived(app.viewMode === 'split');
  /** 1 + 2 layout: schematic | (PCB over 3D). */
  const split3d = $derived(split && app.split3d);
  const show3d = $derived(app.viewMode === '3d' || split3d);
  const showPcb = $derived(app.viewMode === 'pcb' || split);
  // The 3D view is mounted on first use and then kept (hidden) like the panes.
  let board3dMounted = $state(false);
  $effect(() => {
    if (show3d) board3dMounted = true;
  });
  const secondaryDir = $derived(app.splitOrientation === 'vertical' ? 'column' : 'row');
</script>

<div
  class="workspace"
  class:split-vertical={split && app.splitOrientation === 'vertical'}
  class:split-horizontal={split && app.splitOrientation === 'horizontal'}
  bind:this={workspaceEl}
>
  <!--
    All panes stay mounted and are hidden with CSS when not shown, so
    switching view mode never tears down / recreates WebGL contexts and the
    built scenes survive the switch.
  -->
  <div
    class="pane-wrap"
    class:single={app.viewMode === 'schematic'}
    class:left={split}
    class:top={split}
    class:pane-hidden={app.viewMode === 'pcb' || app.viewMode === '3d'}
    class:active-pane={app.activePane === 'schematic'}
    style={split ? `flex: 0 0 calc(${app.divider * 100}% - 4px)` : ''}
  >
    <CanvasPane kind="schematic" />
  </div>
  {#if split}
    <div
      class="split-divider"
      class:dragging={dragging === 'main'}
      role="separator"
      aria-orientation={app.splitOrientation === 'vertical' ? 'vertical' : 'horizontal'}
      aria-label="Resize panes"
      ondblclick={() => (app.divider = 0.5)}
      onpointerdown={(e) => startDrag(e, 'main')}
    >
      <span class="grip"></span>
    </div>
  {/if}
  <div
    class="secondary"
    class:pane-hidden={app.viewMode === 'schematic'}
    class:split-vertical={secondaryDir === 'row'}
    class:split-horizontal={secondaryDir === 'column'}
    style:flex-direction={secondaryDir}
    bind:this={secondaryEl}
  >
    <div
      class="pane-wrap"
      class:right={split && !split3d}
      class:bottom={split && !split3d}
      class:top={split3d && secondaryDir === 'column'}
      class:left={split3d && secondaryDir === 'row'}
      class:pane-fill={!split3d}
      class:pane-hidden={!showPcb}
      class:active-pane={app.activePane === 'pcb'}
      style={split3d ? `flex: 0 0 calc(${app.divider3d * 100}% - 4px)` : ''}
    >
      <CanvasPane kind="pcb" />
    </div>
    {#if split3d}
      <div
        class="split-divider"
        class:dragging={dragging === 'secondary'}
        role="separator"
        aria-orientation={secondaryDir === 'row' ? 'vertical' : 'horizontal'}
        aria-label="Resize PCB and 3D panes"
        ondblclick={() => (app.divider3d = 0.5)}
        onpointerdown={(e) => startDrag(e, 'secondary')}
      >
        <span class="grip"></span>
      </div>
    {/if}
    {#if board3dMounted}
      <div class="pane-wrap pane-fill" class:pane-hidden={!show3d}>
        <Board3DView />
      </div>
    {/if}
  </div>
</div>

<style>
  .pane-hidden {
    display: none !important;
  }
  .secondary {
    flex: 1 1 0;
    min-width: 0;
    min-height: 0;
    display: flex;
    position: relative;
  }
</style>
