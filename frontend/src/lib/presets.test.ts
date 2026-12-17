import { describe, expect, it } from 'vitest';
import { applyBuiltinPreset, makeDefaultLayerStates } from './presets';
import type { PcbAppearance, PcbLayer } from './types';

const layers: PcbLayer[] = [
  { id: 0, technicalName: 'F.Cu', name: 'Top', type: 'signal', group: 'copper', layerType: 'copper', color: '#d24b4b', order: 60, visible: true, opacity: 1 },
  { id: 2, technicalName: 'B.Cu', name: 'Bottom', type: 'signal', group: 'copper', layerType: 'copper', color: '#4d7fc4', order: 10, visible: true, opacity: 1 },
  { id: 4, technicalName: 'In1.Cu', name: 'In1.Cu', type: 'signal', group: 'copper', layerType: 'copper', color: '#2fa4a4', order: 42, visible: true, opacity: 1 },
  { id: 5, technicalName: 'F.SilkS', name: 'Top Silkscreen', type: 'user', group: 'silkscreen', layerType: 'silkscreen', color: '#ececec', order: 68, visible: true, opacity: 1 },
  { id: 25, technicalName: 'Edge.Cuts', name: 'Board Outline', type: 'user', group: 'mechanical', layerType: 'outline', color: '#f1df5d', order: 100, visible: true, opacity: 1 },
  { id: 1, technicalName: 'F.Mask', name: 'Top Solder Mask', type: 'user', group: 'mask', layerType: 'mask', color: '#a66bc9', order: 70, visible: false, opacity: 1 },
];

function baseAppearance(): PcbAppearance {
  return {
    layerStates: makeDefaultLayerStates(layers),
    collapsedGroups: {},
    objectOpacity: { tracks: 1, vias: 1, pads: 1, zones: 0.35 },
    filters: { references: true, values: false, footprintText: false, hiddenText: false, padNumbers: false, trackNetNames: true },
    presetName: 'usual',
    zoneMode: 'filled',
    showRatsnest: true,
    activeSide: 'top',
    activeLayer: null,
    mirror: false,
    highContrast: false,
  };
}

describe('PCB layer presets', () => {
  it('applies All copper and preserves user colors', () => {
    const app = baseAppearance();
    app.layerStates['F.Cu'].color = '#00ff00';
    const next = applyBuiltinPreset('all-copper', layers, app);
    expect(next.layerStates['F.Cu'].visible).toBe(true);
    expect(next.layerStates['B.Cu'].visible).toBe(true);
    expect(next.layerStates['In1.Cu'].visible).toBe(true);
    expect(next.layerStates['F.SilkS'].visible).toBe(false);
    expect(next.layerStates['Edge.Cuts'].visible).toBe(true);
    expect(next.layerStates['F.Cu'].color).toBe('#00ff00');
    expect(next.presetName).toBe('all-copper');
  });

  it('applies Bottom preset with mirrored side', () => {
    const next = applyBuiltinPreset('bottom', layers, baseAppearance());
    expect(next.activeSide).toBe('bottom');
    expect(next.mirror).toBe(true);
    expect(next.layerStates['B.Cu'].visible).toBe(true);
    expect(next.layerStates['F.Cu'].visible).toBe(false);
    expect(next.layerStates['Edge.Cuts'].visible).toBe(true);
  });

  it('applies Inner copper preset', () => {
    const next = applyBuiltinPreset('inner-copper', layers, baseAppearance());
    expect(next.layerStates['In1.Cu'].visible).toBe(true);
    expect(next.layerStates['F.Cu'].visible).toBe(false);
    expect(next.layerStates['B.Cu'].visible).toBe(false);
  });
});
