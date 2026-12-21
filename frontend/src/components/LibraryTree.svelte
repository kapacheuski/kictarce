<script lang="ts" module>
  export interface TreeNode {
    /** Unique within the tree (paths are encoded in the key). */
    key: string;
    label: string;
    /** Secondary text (dimmed) shown after the label. */
    meta?: string;
    count?: number | string;
    title?: string;
    icon?: string;
    /** Static children. */
    children?: TreeNode[];
    /** Children are fetched with `loadChildren` when first expanded. */
    lazy?: boolean;
    /** Selectable nodes call `onSelect`; others only toggle. */
    selectable?: boolean;
    data?: unknown;
  }

  export interface TreeReveal {
    /** Keys from the root to the node to show (ancestors get expanded). */
    path: string[];
    seq: number;
  }
</script>

<script lang="ts">
  import { tick, untrack } from 'svelte';
  import Icon from './Icon.svelte';

  let {
    roots,
    loadChildren,
    onSelect,
    selectedKey = '',
    selectedItemKey = '',
    filter = '',
    storageKey,
    resetToken = '',
    reveal = null,
    defaultExpanded = [],
    emptyText = 'Nothing to show',
  }: {
    roots: TreeNode[];
    loadChildren: (node: TreeNode) => Promise<TreeNode[]>;
    onSelect: (node: TreeNode) => void;
    selectedKey?: string;
    selectedItemKey?: string;
    filter?: string;
    storageKey: string;
    resetToken?: string;
    reveal?: TreeReveal | null;
    defaultExpanded?: string[];
    emptyText?: string;
  } = $props();

  const ROW_H = 24;
  const OVERSCAN = 12;

  interface Row {
    node: TreeNode;
    depth: number;
    expanded: boolean;
    expandable: boolean;
    parent: string | null;
  }

  let expanded = $state<Set<string>>(new Set());
  let loaded = $state<Record<string, TreeNode[]>>({});
  let loading = $state<Set<string>>(new Set());
  let failed = $state<Record<string, string>>({});
  let focusKey = $state('');
  let scrollTop = $state(0);
  let viewHeight = $state(400);
  let scroller: HTMLDivElement | undefined = $state();
  let loadedStorageKey = '';

  // Restore expansion state per storage key (mode / scope).
  $effect(() => {
    const key = storageKey;
    const defaults = defaultExpanded;
    untrack(() => {
      if (key === loadedStorageKey) return;
      loadedStorageKey = key;
      let next = new Set<string>(defaults);
      try {
        const raw = localStorage.getItem(key);
        if (raw) {
          const parsed = JSON.parse(raw);
          if (Array.isArray(parsed)) next = new Set(parsed.filter((v): v is string => typeof v === 'string'));
        }
      } catch {}
      expanded = next;
    });
  });

  // Lazy children belong to one scope/mode: drop them when that changes.
  $effect(() => {
    void resetToken;
    untrack(() => {
      loaded = {};
      failed = {};
      loading = new Set();
    });
  });

  function persist(next: Set<string>) {
    expanded = next;
    try {
      // Cap what is stored so the key stays small.
      localStorage.setItem(storageKey, JSON.stringify([...next].slice(-400)));
    } catch {}
  }

  function childrenOf(node: TreeNode): TreeNode[] | undefined {
    return node.children ?? loaded[node.key];
  }

  function isExpandable(node: TreeNode): boolean {
    return !!node.lazy || !!node.children?.length;
  }

  async function ensureLoaded(node: TreeNode) {
    if (!node.lazy || loaded[node.key] || loading.has(node.key)) return;
    loading = new Set([...loading, node.key]);
    try {
      const kids = await loadChildren(node);
      loaded = { ...loaded, [node.key]: kids };
      const { [node.key]: _drop, ...rest } = failed;
      failed = rest;
    } catch (err) {
      failed = { ...failed, [node.key]: (err as Error).message };
    } finally {
      const next = new Set(loading);
      next.delete(node.key);
      loading = next;
    }
  }

  function setExpanded(node: TreeNode, open: boolean) {
    if (!isExpandable(node)) return;
    const next = new Set(expanded);
    if (open) {
      next.add(node.key);
      void ensureLoaded(node);
    } else next.delete(node.key);
    persist(next);
  }

  // Expanded lazy nodes restored from storage load their children.
  $effect(() => {
    const exp = expanded;
    const all = roots;
    untrack(() => {
      const walk = (nodes: TreeNode[]) => {
        for (const n of nodes) {
          if (!exp.has(n.key)) continue;
          if (n.lazy) void ensureLoaded(n);
          const kids = childrenOf(n);
          if (kids) walk(kids);
        }
      };
      walk(all);
    });
  });

  const query = $derived(filter.trim().toLowerCase());

  const rows = $derived.by<Row[]>(() => {
    const out: Row[] = [];
    const q = query;
    const exp = expanded;
    // Returns the rows of a subtree, or null when nothing in it matches.
    // `inherited`: an ancestor matched the filter, so show everything below
    // it (respecting expansion). Otherwise nodes whose (loaded) descendants
    // match are auto-expanded and show only the matching descendants.
    const visit = (node: TreeNode, depth: number, parent: string | null, inherited: boolean): Row[] | null => {
      const expandable = isExpandable(node);
      const open = exp.has(node.key);
      const kids = childrenOf(node);
      const unfiltered = (): Row[] => {
        const here: Row[] = [{ node, depth, expanded: open, expandable, parent }];
        if (open && kids) for (const k of kids) here.push(...(visit(k, depth + 1, node.key, true) ?? []));
        return here;
      };
      if (!q || inherited) return unfiltered();
      const childRows: Row[] = [];
      if (kids) {
        for (const k of kids) {
          const r = visit(k, depth + 1, node.key, false);
          if (r) childRows.push(...r);
        }
      }
      if (childRows.length) return [{ node, depth, expanded: true, expandable, parent }, ...childRows];
      return node.label.toLowerCase().includes(q) ? unfiltered() : null;
    };
    for (const r of roots) out.push(...(visit(r, 0, null, false) ?? []));
    return out;
  });

  const indexOf = $derived.by(() => {
    const m = new Map<string, number>();
    rows.forEach((r, i) => m.set(r.node.key, i));
    return m;
  });

  const first = $derived(Math.max(0, Math.floor(scrollTop / ROW_H) - OVERSCAN));
  const last = $derived(Math.min(rows.length, Math.ceil((scrollTop + viewHeight) / ROW_H) + OVERSCAN));
  const visible = $derived(rows.slice(first, last));

  function scrollToKey(key: string) {
    const idx = indexOf.get(key);
    if (idx == null || !scroller) return;
    const top = idx * ROW_H;
    if (top < scroller.scrollTop) scroller.scrollTop = top;
    else if (top + ROW_H > scroller.scrollTop + scroller.clientHeight)
      scroller.scrollTop = top + ROW_H - scroller.clientHeight + ROW_H * 2;
  }

  // Reveal on request (navigation from search, checks, URL…): expand the
  // ancestors, load lazy ones, then scroll the target into view.
  $effect(() => {
    const r = reveal;
    if (!r) return;
    untrack(() => void doReveal(r.path));
  });

  async function doReveal(path: string[]) {
    if (!path.length) return;
    const next = new Set(expanded);
    let level: TreeNode[] | undefined = roots;
    for (const key of path.slice(0, -1)) {
      const node: TreeNode | undefined = level?.find((n) => n.key === key);
      if (!node) break;
      next.add(key);
      if (node.lazy) await ensureLoaded(node);
      level = childrenOf(node);
    }
    persist(next);
    const target = path[path.length - 1];
    focusKey = target;
    await tick();
    scrollToKey(target);
  }

  // Keep the selected library row visible when the selection changes.
  $effect(() => {
    const key = selectedItemKey && indexOf.has(selectedItemKey) ? selectedItemKey : selectedKey;
    if (!key) return;
    untrack(() => {
      if (!focusKey || !indexOf.has(focusKey)) focusKey = key;
      void tick().then(() => scrollToKey(key));
    });
  });

  function activate(row: Row) {
    focusKey = row.node.key;
    if (row.node.selectable) onSelect(row.node);
    else setExpanded(row.node, !row.expanded);
  }

  function onKeydown(e: KeyboardEvent) {
    if (!rows.length) return;
    let idx = indexOf.get(focusKey) ?? indexOf.get(selectedItemKey) ?? indexOf.get(selectedKey) ?? -1;
    const row = idx >= 0 ? rows[idx] : null;
    const move = (to: number) => {
      const clamped = Math.max(0, Math.min(rows.length - 1, to));
      focusKey = rows[clamped].node.key;
      scrollToKey(focusKey);
    };
    switch (e.key) {
      case 'ArrowDown':
        move(idx + 1);
        break;
      case 'ArrowUp':
        move(idx < 0 ? 0 : idx - 1);
        break;
      case 'PageDown':
        move(idx + Math.max(1, Math.floor(viewHeight / ROW_H) - 1));
        break;
      case 'PageUp':
        move(idx - Math.max(1, Math.floor(viewHeight / ROW_H) - 1));
        break;
      case 'Home':
        move(0);
        break;
      case 'End':
        move(rows.length - 1);
        break;
      case 'ArrowRight':
        if (!row) return move(0);
        if (row.expandable && !row.expanded) setExpanded(row.node, true);
        else if (row.expanded && idx + 1 < rows.length && rows[idx + 1].parent === row.node.key) move(idx + 1);
        break;
      case 'ArrowLeft':
        if (!row) return;
        if (row.expandable && row.expanded && !query) setExpanded(row.node, false);
        else if (row.parent) move(indexOf.get(row.parent) ?? idx);
        break;
      case 'Enter':
      case ' ':
        if (row) activate(row);
        break;
      default:
        return;
    }
    e.preventDefault();
  }

  function onScroll() {
    if (scroller) scrollTop = scroller.scrollTop;
  }

  $effect(() => {
    if (!scroller) return;
    const ro = new ResizeObserver(() => {
      if (scroller) viewHeight = scroller.clientHeight;
    });
    ro.observe(scroller);
    viewHeight = scroller.clientHeight;
    return () => ro.disconnect();
  });
</script>

<div
  class="tree"
  bind:this={scroller}
  onscroll={onScroll}
  onkeydown={onKeydown}
  tabindex="0"
  role="tree"
  aria-label="Libraries"
  aria-activedescendant={focusKey ? `tree-${focusKey}` : undefined}
>
  {#if !rows.length}
    <div class="tree-empty">{emptyText}</div>
  {/if}
  <div class="tree-space" style:height={`${rows.length * ROW_H}px`}>
    {#each visible as row, i (row.node.key)}
      {@const isSel = row.node.key === selectedKey || row.node.key === selectedItemKey}
      <div
        id={`tree-${row.node.key}`}
        class="tree-row"
        class:selected={isSel}
        class:focused={row.node.key === focusKey}
        class:group={!row.node.selectable}
        style:top={`${(first + i) * ROW_H}px`}
        style:padding-left={`${4 + row.depth * 13}px`}
        role="treeitem"
        aria-selected={isSel}
        aria-expanded={row.expandable ? row.expanded : undefined}
        aria-level={row.depth + 1}
        tabindex="-1"
        title={row.node.title || row.node.label}
        onclick={() => activate(row)}
        onkeydown={() => {}}
      >
        <button
          class="tree-twisty"
          class:open={row.expanded}
          class:hidden={!row.expandable}
          tabindex="-1"
          aria-label={row.expanded ? 'Collapse' : 'Expand'}
          onclick={(e) => {
            e.stopPropagation();
            focusKey = row.node.key;
            setExpanded(row.node, !row.expanded);
          }}
        >
          {#if loading.has(row.node.key)}<span class="tree-spin"></span>{:else}<Icon name="chevron" size={11} />{/if}
        </button>
        {#if row.node.icon}<span class="tree-icon"><Icon name={row.node.icon} size={11} /></span>{/if}
        <span class="tree-label">{row.node.label}</span>
        {#if row.node.meta}<span class="tree-meta">{row.node.meta}</span>{/if}
        {#if failed[row.node.key]}<span class="tree-error" title={failed[row.node.key]}>!</span>{/if}
        {#if row.node.count != null}<span class="tree-count">{row.node.count}</span>{/if}
      </div>
    {/each}
  </div>
</div>

<style>
  .tree {
    position: relative;
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    overflow-x: hidden;
    outline: none;
    padding-bottom: 8px;
  }
  .tree:focus-visible {
    box-shadow: inset 0 0 0 1px var(--accent-border);
    border-radius: 6px;
  }
  .tree-space {
    position: relative;
  }
  .tree-row {
    position: absolute;
    left: 0;
    right: 0;
    height: 24px;
    display: flex;
    align-items: center;
    gap: 4px;
    padding-right: 5px;
    border-radius: 5px;
    border: 1px solid transparent;
    color: var(--text-dim);
    cursor: pointer;
    font-size: 11px;
    white-space: nowrap;
  }
  .tree-row:hover {
    background: var(--hover);
    color: var(--text);
  }
  .tree-row.group {
    font-weight: 700;
    color: var(--text-muted);
    font-size: 10px;
    letter-spacing: 0.02em;
  }
  .tree-row.selected {
    background: var(--accent-soft);
    border-color: var(--accent-border);
    color: var(--text);
  }
  .tree-row.focused:not(.selected) {
    border-color: var(--border-strong, var(--border));
  }
  .tree-twisty {
    flex: 0 0 14px;
    width: 14px;
    height: 14px;
    display: grid;
    place-items: center;
    color: var(--text-muted);
    padding: 0;
    transition: transform 0.12s ease;
  }
  .tree-twisty.open {
    transform: rotate(90deg);
  }
  .tree-twisty.hidden {
    visibility: hidden;
  }
  .tree-icon {
    display: grid;
    place-items: center;
    color: var(--text-muted);
    flex: 0 0 auto;
  }
  .tree-label {
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
    flex: 0 1 auto;
  }
  .tree-meta {
    font-size: 9px;
    color: var(--text-muted);
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
    flex: 1 1 auto;
  }
  .tree-count {
    margin-left: auto;
    flex: 0 0 auto;
    font-family: var(--mono);
    font-size: 9px;
    font-weight: 500;
    color: var(--text-muted);
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 99px;
    padding: 0 4px;
  }
  .tree-error {
    color: var(--red);
    font-weight: 800;
  }
  .tree-empty {
    padding: 18px 8px;
    text-align: center;
    color: var(--text-muted);
    font-size: 10.5px;
  }
  .tree-spin {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    border: 1.5px solid var(--border);
    border-top-color: var(--accent);
    animation: tree-spin 0.8s linear infinite;
    display: inline-block;
  }
  @keyframes tree-spin {
    to {
      transform: rotate(360deg);
    }
  }
</style>
