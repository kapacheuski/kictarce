import type { SchematicAppearance, SchematicScene, SchematicSymbol, SymbolField } from './types';

export interface SchematicFieldInfo {
  name: string;
  count: number;
  visibleCount: number;
  hiddenCount: number;
}

/** True for real components (not power symbols/flags, whose references start with '#'). */
export function isComponentSymbol(
  sym: Pick<SchematicSymbol, 'ref'> & Partial<Pick<SchematicSymbol, 'power' | 'powerFlag' | 'isPowerFlag'>>,
): boolean {
  if (sym.power || sym.powerFlag || sym.isPowerFlag) return false;
  return !(sym.ref || '').trim().startsWith('#');
}

/**
 * Resolve field visibility:
 * - explicit false: always hidden
 * - explicit true: always shown (including KiCad-hidden properties)
 * - absent: follow KiCad's hidden flag
 */
export function isSchematicFieldVisible(
  field: Pick<SymbolField, 'name' | 'hidden'>,
  appearance?: SchematicAppearance | null,
): boolean {
  if (!field.name) return false;
  const explicit = appearance?.fieldVisibility?.[field.name];
  if (explicit === false) return false;
  if (field.hidden) return explicit === true;
  return true;
}

export function collectSchematicFields(scene: SchematicScene | null | undefined): SchematicFieldInfo[] {
  const map = new Map<string, SchematicFieldInfo>();
  for (const sym of scene?.symbols ?? []) {
    for (const field of sym.fields) {
      if (!field.name || !field.value) continue;
      // References belong on real components only; never count/show #PWR/#FLG refs.
      if (field.name === 'Reference' && !isComponentSymbol(sym)) continue;
      let info = map.get(field.name);
      if (!info) {
        info = { name: field.name, count: 0, visibleCount: 0, hiddenCount: 0 };
        map.set(field.name, info);
      }
      info.count++;
      if (field.hidden) info.hiddenCount++;
      else info.visibleCount++;
    }
  }
  const rank = (name: string): [number, string] => {
    if (name === 'Reference') return [0, name];
    if (name === 'Value') return [1, name];
    return [2, name];
  };
  return [...map.values()].sort((a, b) => {
    const [ra, na] = rank(a.name);
    const [rb, nb] = rank(b.name);
    return ra - rb || na.localeCompare(nb, undefined, { numeric: true });
  });
}
