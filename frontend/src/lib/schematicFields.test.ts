import { describe, expect, it } from 'vitest';
import { collectSchematicFields, isSchematicFieldVisible } from './schematicFields';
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
      ],
    } as unknown as SchematicScene;

    const fields = collectSchematicFields(scene);
    expect(fields.map((f) => f.name)).toEqual([
      'Reference',
      'Value',
      'Manufacturer',
      'MPN',
    ]);
    const value = fields.find((f) => f.name === 'Value');
    expect(value).toMatchObject({ count: 2, visibleCount: 2, hiddenCount: 0 });
    const mpn = fields.find((f) => f.name === 'MPN');
    expect(mpn).toMatchObject({ count: 1, visibleCount: 0, hiddenCount: 1 });
  });
});
