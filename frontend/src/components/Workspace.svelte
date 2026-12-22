<script lang="ts">
  import { app } from '../lib/state.svelte';
  import CanvasPane from './CanvasPane.svelte';
  import Board3DView from './Board3DView.svelte';

  let workspaceEl: HTMLDivElement | undefined = $state();
  let secondaryEl: HTMLDivElement | undefined = $state();
  let dragging = $state<'' | 'main' | 'secondary'>('');

  const split = $derived(app.viewMode === 'split');
  const showSch = $derived(app.isPaneVisible('schematic'));
  const showPcb = $derived(app.isPaneVisible('pcb'));
  const show3d = $derived(app.isPaneVisible('3d'));
  /** Main split: schematic | (PCB and/or 3D). */
  const mainSplit = $derived(split && showSch && (showPcb || show3d));
  /** PCB and 3D share the secondary area. */
  const innerSplit = $derived(split && showPcb && show3d);
  // With a schematic beside them PCB and 3D stack across the main direction
  // (1 + 2); on their own they split along it like a normal two-pane split.
  const innerAlongX = $derived(showSch ? app.splitOrientation === 'horizontal' : app.splitOrientation === 'vertical');

  // The 3D view is mounted on first use and then kept (hidden) like the panes.
  let board3dMounted = $state(false);
  $effect(() => {
    if (show3d) board3dMounted = true;
  });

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
      const alongX = which === 'main' ? app.splitOrientation === 'vertical' : innerAlongX;
      const ratio = alongX ? (ev.clientX - rect.left) / rect.width : (ev.clientY - rect.top) / rect.height;
      if (which === 'main') app.divider = Math.max(0.22, Math.min(0.78, ratio));
      else app.divider3d = Math.max(0.15, Math.min(0.85, ratio));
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
</script>

<div
  class="workspace"
  class:split-vertical={app.splitOrientation === 'vertical'}
  class:split-horizontal={app.splitOrientation === 'horizontal'}
  bind:this={workspaceEl}
>
  <!--
    All panes stay mounted and are hidden with CSS when not shown, so
    switching view mode never tears down / recreates WebGL contexts and the
    built scenes survive the switch.
  -->
  <div
    class="pane-wrap"
    class:single={!mainSplit}
    class:left={mainSplit}
    class:top={mainSplit}
    class:pane-hidden={!showSch}
    class:active-pane={app.activePane === 'schematic'}
    style={mainSplit ? `flex: 0 0 calc(${app.divider * 100}% - 4px)` : ''}
  >
    <CanvasPane kind="schematic" />
  </div>
  {#if mainSplit}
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
    class:pane-hidden={!showPcb && !show3d}
    class:split-vertical={innerAlongX}
    class:split-horizontal={!innerAlongX}
    style:flex-direction={innerAlongX ? 'row' : 'column'}
    bind:this={secondaryEl}
  >
    <div
      class="pane-wrap"
      class:left={innerSplit && innerAlongX}
      class:top={innerSplit && !innerAlongX}
      class:pane-fill={!innerSplit}
      class:pane-hidden={!showPcb}
      class:active-pane={app.activePane === 'pcb'}
      style={innerSplit ? `flex: 0 0 calc(${app.divider3d * 100}% - 4px)` : ''}
    >
      <CanvasPane kind="pcb" />
    </div>
    {#if innerSplit}
      <div
        class="split-divider"
        class:dragging={dragging === 'secondary'}
        role="separator"
        aria-orientation={innerAlongX ? 'vertical' : 'horizontal'}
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
