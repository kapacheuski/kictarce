import { describe, expect, it } from 'vitest';
import { collectSchematicFields, isComponentSymbol, isSchematicFieldVisible } from './schematicFields';
import type { SchematicScene } from './types';

describe('schematic field visibility', () => {
  it('follows KiCad visibility by default and respects explicit overrides', () => {
    const visible = { name: 'Value', hidden: false };
    const hidden = { name: 'MPN', hidden: true };

    expect(isSchematicFieldVisible(visible)).toBe(true);
    expect(isSchematicFieldVisible(hidden)).toBe(false);

    expect(isSchematicFieldVisible(visible, { fieldVisibility: { Value: false } })).toBe(false);
    expect(isSchematicFieldVisible(hidden, { fieldVisibility: { MPN: true } })).toBe(true);
    expect(isSchematicFieldVisible(visible, { fieldVisibility: { Value: true } })).toBe(true);
    // Unrelated overrides don't affect a field.
    expect(isSchematicFieldVisible(hidden, { fieldVisibility: { Rev: true } })).toBe(false);
  });

  it('identifies real component symbols vs power symbols/flags', () => {
    expect(isComponentSymbol({ ref: 'R1' })).toBe(true);
    expect(isComponentSymbol({ ref: '#PWR01', power: true })).toBe(false);
    expect(isComponentSymbol({ ref: '#FLG01', powerFlag: true })).toBe(false);
    expect(isComponentSymbol({ ref: '#SYM1' })).toBe(false);
  });

  it('collects all component fields sorted with Reference and Value first', () => {
    const scene = {
      symbols: [
        {
          fields: [
            { name: 'Manufacturer', value: 'Acme', hidden: true },
            { name: 'Value', value: '10k', hidden: false },
            { name: 'Reference', value: 'R1', hidden: false },
            { name: 'Empty', value: '', hidden: false },
          ],
        },
        {
          fields: [
            { name: 'Value', value: '4k7', hidden: false },
            { name: 'MPN', value: 'RC0603', hidden: true },
          ],
        },
        {
          ref: '#PWR01',
          power: true,
          fields: [
            { name: 'Reference', value: '#PWR01', hidden: false },
            { name: 'Value', value: 'GND', hidden: false },
          ],
        },
      ],
    } as unknown as SchematicScene;

    const fields = collectSchematicFields(scene);
    expect(fields.map((f) => f.name)).toEqual([
      'Reference',
      'Value',
      'Manufacturer',
      'MPN',
    ]);
    const reference = fields.find((f) => f.name === 'Reference');
    expect(reference).toMatchObject({ count: 1, visibleCount: 1, hiddenCount: 0 });
    const value = fields.find((f) => f.name === 'Value');
    // R, C plus the power symbol's Value (net name); power reference is excluded.
    expect(value).toMatchObject({ count: 3, visibleCount: 3, hiddenCount: 0 });
    const mpn = fields.find((f) => f.name === 'MPN');
    expect(mpn).toMatchObject({ count: 1, visibleCount: 0, hiddenCount: 1 });
  });
});
