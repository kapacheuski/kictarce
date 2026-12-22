<script lang="ts">
  import { onMount, type Snippet } from 'svelte';
  import type { FootprintPreview, FootprintPad, SymbolPin, SymbolPreview } from '../lib/libraryTypes';
  import { paletteFor, type ResolvedTheme } from '../lib/theme';
  import { parseKicadText } from '../lib/kicadText';
  import { pinTextLayout, svgBaseline, svgRotate, svgTextAnchor } from '../lib/pinText';

  let {
    kind,
    symbol = null,
    footprint = null,
    resolvedTheme,
    header,
    hint = true,
  }: {
    kind: 'symbol' | 'footprint';
    symbol?: SymbolPreview | null;
    footprint?: FootprintPreview | null;
    resolvedTheme: ResolvedTheme;
    /** Replaces the item name at the left of the toolbar (window header). */
    header?: Snippet;
    hint?: boolean;
  } = $props();

  interface Box {
    x: number;
    y: number;
    w: number;
    h: number;
  }

  const pal = $derived(paletteFor(resolvedTheme));

  let svgEl: SVGSVGElement | undefined = $state();
  let base = $state<Box>({ x: -10, y: -10, w: 20, h: 20 });
  let view = $state<Box>({ x: -10, y: -10, w: 20, h: 20 });
  let dragging = $state(false);
  let dragLast = { x: 0, y: 0 };

  const itemKey = $derived.by(() => {
    if (kind === 'symbol') return symbol ? `s:${symbol.library}:${symbol.name}` : '';
    return footprint ? `f:${footprint.library}:${footprint.name}` : '';
  });

  $effect(() => {
    const key = itemKey;
    if (!key) return;
    const ext = kind === 'symbol' ? symbol?.extent : footprint?.extent;
    if (!ext) return;
    const b = { x: ext.x, y: ext.y, w: Math.max(ext.w, 0.001), h: Math.max(ext.h, 0.001) };
    base = b;
    view = { ...b };
  });

  const zoomPct = $derived(Math.max(1, Math.round((base.w / Math.max(view.w, 1e-9)) * 100)));

  function fit() {
    view = { ...base };
  }

  onMount(() => {
    const onFit = () => fit();
    window.addEventListener('lib-fit', onFit);
    return () => window.removeEventListener('lib-fit', onFit);
  });

  function zoomBy(factor: number, cx?: number, cy?: number) {
    const minW = base.w / 120;
    const maxW = base.w * 60;
    const nextW = Math.min(maxW, Math.max(minW, view.w * factor));
    const actual = nextW / view.w;
    if (Math.abs(actual - 1) < 1e-9) return;
    const px = cx ?? view.x + view.w / 2;
    const py = cy ?? view.y + view.h / 2;
    view = {
      x: px - (px - view.x) * actual,
      y: py - (py - view.y) * actual,
      w: nextW,
      h: view.h * actual,
    };
  }

  function toUser(clientX: number, clientY: number): { x: number; y: number } {
    if (!svgEl) return { x: view.x + view.w / 2, y: view.y + view.h / 2 };
    const rect = svgEl.getBoundingClientRect();
    const scale = Math.min(rect.width / view.w, rect.height / view.h) || 1;
    const offX = (rect.width - view.w * scale) / 2;
    const offY = (rect.height - view.h * scale) / 2;
    return {
      x: view.x + (clientX - rect.left - offX) / scale,
      y: view.y + (clientY - rect.top - offY) / scale,
    };
  }

  function onWheel(e: WheelEvent) {
    e.preventDefault();
    const p = toUser(e.clientX, e.clientY);
    // Scale by the scroll amount so trackpad pinch (ctrl+wheel, small deltas)
    // zooms smoothly while a mouse wheel notch still gives ~12%.
    const unit = e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? 800 : 1;
    const delta = Math.max(-100, Math.min(100, e.deltaY * unit));
    zoomBy(Math.exp(delta * (e.ctrlKey ? 0.01 : 0.0012)), p.x, p.y);
  }

  /** Active pointers (mouse or fingers) in client coordinates. */
  const pointers = new Map<number, { x: number; y: number }>();
  let pinchLast: { dist: number; mid: { x: number; y: number } } | null = null;

  function pinchState(): { dist: number; mid: { x: number; y: number } } | null {
    if (pointers.size < 2) return null;
    const [a, b] = [...pointers.values()];
    return {
      dist: Math.hypot(a.x - b.x, a.y - b.y),
      mid: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 },
    };
  }

  function screenScale(): number {
    if (!svgEl) return 1;
    const rect = svgEl.getBoundingClientRect();
    return Math.min(rect.width / view.w, rect.height / view.h) || 1;
  }

  function onPointerDown(e: PointerEvent) {
    if ((e.pointerType === 'mouse' && e.button !== 0) || !svgEl) return;
    e.preventDefault();
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    try {
      svgEl.setPointerCapture(e.pointerId);
    } catch {}
    if (pointers.size >= 2) {
      pinchLast = pinchState();
    } else {
      dragLast = { x: e.clientX, y: e.clientY };
    }
    dragging = true;
  }

  function onPointerMove(e: PointerEvent) {
    if (!pointers.has(e.pointerId) || !svgEl) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.size >= 2) {
      const next = pinchState();
      if (!next || !pinchLast) {
        pinchLast = next;
        return;
      }
      // Zoom about the previous midpoint, then pan by how far the midpoint moved.
      if (next.dist > 4 && pinchLast.dist > 4) {
        const anchor = toUser(pinchLast.mid.x, pinchLast.mid.y);
        zoomBy(pinchLast.dist / next.dist, anchor.x, anchor.y);
      }
      const scale = screenScale();
      const dx = (next.mid.x - pinchLast.mid.x) / scale;
      const dy = (next.mid.y - pinchLast.mid.y) / scale;
      view = { ...view, x: view.x - dx, y: view.y - dy };
      pinchLast = next;
      return;
    }
    const scale = screenScale();
    const dx = (e.clientX - dragLast.x) / scale;
    const dy = (e.clientY - dragLast.y) / scale;
    dragLast = { x: e.clientX, y: e.clientY };
    view = { ...view, x: view.x - dx, y: view.y - dy };
  }

  function onPointerUp(e: PointerEvent) {
    pointers.delete(e.pointerId);
    try {
      svgEl?.releasePointerCapture(e.pointerId);
    } catch {}
    if (pointers.size >= 2) {
      pinchLast = pinchState();
    } else if (pointers.size === 1) {
      // Lifting one finger of a pinch: continue as a pan from the remaining one
      // without a jump.
      pinchLast = null;
      const [rest] = [...pointers.values()];
      dragLast = { ...rest };
    } else {
      pinchLast = null;
      dragging = false;
    }
  }

  onMount(() => {
    // iOS Safari still fires its own page-zoom gesture despite touch-action.
    const stop = (e: Event) => {
      if (svgEl && e.target instanceof Node && svgEl.contains(e.target)) e.preventDefault();
    };
    document.addEventListener('gesturestart', stop);
    document.addEventListener('gesturechange', stop);
    return () => {
      document.removeEventListener('gesturestart', stop);
      document.removeEventListener('gesturechange', stop);
    };
  });

  function anchorH(justify: string): string {
    const j = (justify || '').toLowerCase();
    if (/\bleft\b/.test(j)) return 'start';
    if (/\bright\b/.test(j)) return 'end';
    return 'middle';
  }

  function anchorV(justify: string): string {
    const j = (justify || '').toLowerCase();
    if (/\btop\b/.test(j)) return 'hanging';
    if (/\bbottom\b/.test(j)) return 'alphabetic';
    return 'middle';
  }

  function fieldColor(name: string): string {
    if (name === 'Reference') return pal.ref;
    if (name === 'Value') return pal.value;
    return pal.symbolField;
  }

  const PIN_NAME_SIZE = 1.0;
  const PIN_NUMBER_SIZE = 0.9;

  function pinLabel(pin: SymbolPin) {
    return pinTextLayout(pin, symbol?.pinNameOffset);
  }

  const LAYER_COLORS: Record<string, string> = {
    'F.Cu': '#d24b4b',
    'B.Cu': '#4d7fc4',
    'In1.Cu': '#2fa4a4',
    'In2.Cu': '#3ba55d',
    'In3.Cu': '#c97a2b',
    'In4.Cu': '#9b6bd6',
    'F.SilkS': '#ececec',
    'B.SilkS': '#b8c0c8',
    'F.Mask': '#a66bc9',
    'B.Mask': '#6f8fb5',
    'F.Paste': '#a8a8a8',
    'B.Paste': '#8a8a8a',
    'F.Fab': '#c0ae86',
    'B.Fab': '#7f909f',
    'F.CrtYd': '#d4b46a',
    'B.CrtYd': '#8f8668',
    'Edge.Cuts': '#f1df5d',
    Margin: '#c66b9f',
  };

  function layerColor(layer: string): string {
    return LAYER_COLORS[layer] || '#9e9e9e';
  }

  function layerOpacity(layer: string): number {
    if (layer.endsWith('.Fab')) return 0.6;
    if (layer.endsWith('.CrtYd')) return 0.55;
    if (layer.endsWith('.Mask')) return 0.4;
    if (layer.endsWith('.Paste')) return 0.45;
    return 1;
  }

  function padRadius(pad: FootprintPad): number {
    if (pad.shape === 'oval' || pad.shape === 'circle') return Math.min(pad.w, pad.h) / 2;
    if (pad.shape === 'roundrect') return Math.min(pad.w, pad.h) * (pad.roundrectRatio || 0.25);
    return 0;
  }

  function padColor(pad: FootprintPad): string {
    if (pad.layers.includes('F.Cu')) return layerColor('F.Cu');
    if (pad.layers.includes('B.Cu')) return layerColor('B.Cu');
    if (pad.layers.some((l) => l.endsWith('.Cu'))) return '#c97a2b';
    return layerColor('F.Cu');
  }

  function padNumberSize(pad: FootprintPad): number {
    if (!pad.number || pad.w <= 0 || pad.h <= 0) return 0;
    const byHeight = pad.h * 0.62;
    const byWidth = (pad.w * 0.82) / Math.max(1, pad.number.length * 0.62);
    return Math.min(byHeight, byWidth);
  }
</script>

{#snippet kicadSvgText(raw: string)}
  {#each parseKicadText(raw) as seg, idx (idx)}
    <tspan text-decoration={seg.overbar ? 'overline' : undefined}>{seg.text}</tspan>
  {/each}
{/snippet}

<div class="lib-preview-shell">
  <div class="lib-preview-toolbar">
    {#if header}
      {@render header()}
    {:else}
      <span class="lib-preview-name">{kind === 'symbol' ? symbol?.name || '' : footprint?.name || ''}</span>
      <span class="lib-preview-spacer"></span>
    {/if}
    <button class="lib-tool-btn" onclick={() => zoomBy(1.25)} title="Zoom out">−</button>
    <span class="lib-zoom-readout">{zoomPct}%</span>
    <button class="lib-tool-btn" onclick={() => zoomBy(1 / 1.25)} title="Zoom in">+</button>
    <button class="lib-tool-btn wide" onclick={fit} title="Fit to view">Fit</button>
  </div>
  <div class="lib-preview-canvas">
    {#if kind === 'symbol' && symbol}
      <svg
        bind:this={svgEl}
        class="lib-svg"
        class:grabbing={dragging}
        viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
        preserveAspectRatio="xMidYMid meet"
        onwheel={onWheel}
        onpointerdown={onPointerDown}
        onpointermove={onPointerMove}
        onpointerup={onPointerUp}
        onpointercancel={onPointerUp}
        ondblclick={fit}
        role="img"
        aria-label={`Symbol preview: ${symbol.name}`}
      >
        <rect x={view.x} y={view.y} width={view.w} height={view.h} fill={pal.canvasBg} />
        {#each symbol.shapes as sh}
          {#if sh.type === 'polyline' && sh.points?.length}
            <polyline
              points={sh.points.map((p) => `${p[0]},${p[1]}`).join(' ')}
              fill={sh.fill === 'background' ? pal.symbolFill : sh.fill === 'outline' ? pal.symbol : 'none'}
              fill-opacity={sh.fill === 'outline' ? 0.22 : 1}
              stroke={pal.symbol}
              stroke-width={Math.max(0.17, sh.width || 0.18)}
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          {:else if sh.type === 'circle' && sh.x != null && sh.y != null}
            <circle
              cx={sh.x}
              cy={sh.y}
              r={sh.radius || 0.1}
              fill={sh.fill && sh.fill !== 'none' ? pal.symbolFill : 'none'}
              stroke={pal.symbol}
              stroke-width={Math.max(0.15, sh.width || 0.16)}
            />
          {:else if sh.type === 'text' && sh.text && sh.x != null && sh.y != null}
            <text
              x={sh.x}
              y={sh.y}
              fill={pal.symbolField}
              font-family="DejaVu Sans Mono, monospace"
              font-size={sh.fontSize || 1.27}
              text-anchor={anchorH(sh.justify || '')}
              dominant-baseline={anchorV(sh.justify || '')}
              transform={`rotate(${-(sh.angle || 0)} ${sh.x} ${sh.y})`}
            >{@render kicadSvgText(sh.text)}</text>
          {/if}
        {/each}

        {#each symbol.fields as field}
          {#if !field.hidden && !['Footprint', 'Datasheet', 'Description'].includes(field.name)}
            <text
              x={field.x}
              y={field.y}
              fill={fieldColor(field.name)}
              font-family="DejaVu Sans Mono, monospace"
              font-size={field.fontSize || 1.27}
              font-weight={field.name === 'Reference' ? '600' : '400'}
              text-anchor={anchorH(field.justify || '')}
              dominant-baseline={anchorV(field.justify || '')}
              transform={`rotate(${-field.angle} ${field.x} ${field.y})`}
            >{@render kicadSvgText(field.value)}</text>
          {/if}
        {/each}

        {#each symbol.pins as pin}
          {#if !pin.hidden}
            {@const label = pinLabel(pin)}
            <line
              x1={pin.x}
              y1={pin.y}
              x2={pin.ex}
              y2={pin.ey}
              stroke={pal.pin}
              stroke-width="0.16"
              stroke-linecap="round"
            />
            <circle cx={pin.x} cy={pin.y} r="0.16" fill={pal.pin} fill-opacity="0.8" />
            {#if pin.showName && pin.name && pin.name !== '~'}
              <text
                x={label.name.x}
                y={label.name.y}
                fill={pal.pinText}
                font-family="DejaVu Sans Mono, monospace"
                font-size={PIN_NAME_SIZE}
                text-anchor={svgTextAnchor(label.name.ax)}
                dominant-baseline={svgBaseline(label.name.ay)}
                transform={svgRotate(label.name)}
              >{@render kicadSvgText(pin.name)}</text>
            {/if}
            {#if pin.showNumber && pin.number}
              <text
                x={label.number.x}
                y={label.number.y}
                fill={pal.pinText}
                font-family="DejaVu Sans Mono, monospace"
                font-size={PIN_NUMBER_SIZE}
                text-anchor={svgTextAnchor(label.number.ax)}
                dominant-baseline={svgBaseline(label.number.ay)}
                transform={svgRotate(label.number)}
              >{@render kicadSvgText(pin.number)}</text>
            {/if}
          {/if}
        {/each}
      </svg>
    {:else if kind === 'footprint' && footprint}
      <svg
        bind:this={svgEl}
        class="lib-svg"
        class:grabbing={dragging}
        viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
        preserveAspectRatio="xMidYMid meet"
        onwheel={onWheel}
        onpointerdown={onPointerDown}
        onpointermove={onPointerMove}
        onpointerup={onPointerUp}
        onpointercancel={onPointerUp}
        ondblclick={fit}
        role="img"
        aria-label={`Footprint preview: ${footprint.name}`}
      >
        <rect x={view.x} y={view.y} width={view.w} height={view.h} fill={pal.canvasBg} />
        <line x1={view.x} y1="0" x2={view.x + view.w} y2="0" stroke={pal.paperBorder} stroke-width="0.05" stroke-dasharray="0.5 0.5" opacity="0.35" />
        <line x1="0" y1={view.y} x2="0" y2={view.y + view.h} stroke={pal.paperBorder} stroke-width="0.05" stroke-dasharray="0.5 0.5" opacity="0.35" />

        {#each footprint.graphics as graphic}
          <polyline
            points={graphic.points.map((p) => `${p[0]},${p[1]}`).join(' ')}
            fill={graphic.fill ? layerColor(graphic.layer) : 'none'}
            fill-opacity={graphic.fill ? 0.25 * layerOpacity(graphic.layer) : 0}
            stroke={layerColor(graphic.layer)}
            stroke-opacity={layerOpacity(graphic.layer)}
            stroke-width={Math.max(0.06, graphic.width || 0.12)}
            stroke-linecap="round"
            stroke-linejoin="round"
            stroke-dasharray={(graphic.strokeType || '').includes('dash')
              ? `${Math.max(0.2, graphic.width * 4)} ${Math.max(0.15, graphic.width * 2)}`
              : undefined}
          />
        {/each}

        {#each footprint.pads as pad}
          {@const color = padColor(pad)}
          {@const radius = padRadius(pad)}
          <rect
            x={pad.x - pad.w / 2}
            y={pad.y - pad.h / 2}
            width={pad.w}
            height={pad.h}
            rx={radius}
            ry={radius}
            fill={color}
            stroke={pal.canvasBg}
            stroke-width="0.04"
            transform={`rotate(${-pad.angle} ${pad.x} ${pad.y})`}
          />
          {#if pad.drill}
            {#if pad.drill.oval}
              <rect
                x={pad.x - pad.drill.w / 2}
                y={pad.y - pad.drill.h / 2}
                width={pad.drill.w}
                height={pad.drill.h}
                rx={Math.min(pad.drill.w, pad.drill.h) / 2}
                ry={Math.min(pad.drill.w, pad.drill.h) / 2}
                fill={pal.canvasBg}
                transform={`rotate(${-pad.angle} ${pad.x} ${pad.y})`}
              />
            {:else}
              <circle
                cx={pad.x}
                cy={pad.y}
                r={Math.max(0.03, Math.min(pad.drill.w, pad.drill.h) / 2)}
                fill={pal.canvasBg}
              />
            {/if}
          {/if}
          {#if padNumberSize(pad) > 0.12}
            <text
              x={pad.x}
              y={pad.y}
              fill="#ffffff"
              fill-opacity="0.88"
              font-family="DejaVu Sans Mono, monospace"
              font-size={padNumberSize(pad) * 0.72}
              font-weight="600"
              text-anchor="middle"
              dominant-baseline="middle"
              transform={`rotate(${-pad.angle} ${pad.x} ${pad.y})`}
            >{pad.number}</text>
          {/if}
        {/each}

        {#each footprint.texts as text}
          {#if !text.hidden && text.text}
            <text
              x={text.x}
              y={text.y}
              fill={layerColor(text.layer)}
              fill-opacity={layerOpacity(text.layer)}
              font-family="DejaVu Sans, sans-serif"
              font-size={text.fontSize || 0.8}
              text-anchor={anchorH(text.justify || '')}
              dominant-baseline={anchorV(text.justify || '')}
              transform={`rotate(${-text.angle} ${text.x} ${text.y})`}
            >{@render kicadSvgText(text.text)}</text>
          {/if}
        {/each}
      </svg>
    {:else}
      <div class="lib-preview-empty">No preview loaded</div>
    {/if}

    {#if hint}<div class="lib-preview-hint">Wheel to zoom · drag to pan · double-click to fit</div>{/if}
  </div>
</div>

<style>
  .lib-preview-shell {
    height: 100%;
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .lib-preview-toolbar {
    display: flex;
    align-items: center;
    gap: 4px;
    min-height: 32px;
    padding: 3px 6px 3px 8px;
    min-width: 0;
    border-bottom: 1px solid var(--border);
    background: var(--panel-2);
    flex: 0 0 auto;
  }
  .lib-preview-name {
    font-family: var(--mono);
    font-size: 11.5px;
    font-weight: 600;
    color: var(--text);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .lib-preview-spacer {
    flex: 1 1 auto;
  }
  .lib-tool-btn {
    height: 22px;
    min-width: 22px;
    flex: 0 0 auto;
    padding: 0 5px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: var(--panel);
    color: var(--text-dim);
    font-size: 12px;
    font-weight: 600;
    line-height: 1;
  }
  .lib-tool-btn:hover {
    color: var(--text);
    border-color: var(--border-strong);
    background: var(--panel-3);
  }
  .lib-tool-btn.wide {
    font-size: 10.5px;
    padding: 0 8px;
  }
  .lib-zoom-readout {
    flex: 0 0 auto;
    min-width: 36px;
    text-align: center;
    font-family: var(--mono);
    font-size: 10px;
    color: var(--text-muted);
  }
  .lib-preview-canvas {
    position: relative;
    flex: 1 1 auto;
    min-height: 0;
    background: var(--bg);
    overflow: hidden;
  }
  .lib-svg {
    width: 100%;
    height: 100%;
    display: block;
    cursor: grab;
    touch-action: none;
    user-select: none;
  }
  .lib-svg.grabbing {
    cursor: grabbing;
  }
  .lib-preview-hint {
    position: absolute;
    right: 10px;
    bottom: 8px;
    font-size: 9.5px;
    color: var(--text-muted);
    background: color-mix(in srgb, var(--panel) 82%, transparent);
    border: 1px solid var(--border);
    border-radius: 5px;
    padding: 2px 6px;
    pointer-events: none;
  }
  .lib-preview-empty {
    height: 100%;
    display: grid;
    place-items: center;
    color: var(--text-muted);
    font-size: 12px;
  }
</style>
