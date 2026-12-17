import type { LayerState, PcbAppearance, PcbLayer } from './types';

export interface BuiltinPreset {
  id: string;
  label: string;
  description: string;
  activeSide?: 'top' | 'bottom';
  mirror?: boolean;
  layerVisible: (layer: PcbLayer) => boolean;
}

export const BUILTIN_PRESETS: BuiltinPreset[] = [
  {
    id: 'usual',
    label: 'Usual',
    description: 'All copper, silkscreen and board outline',
    activeSide: 'top',
    mirror: false,
    layerVisible: (l) =>
      l.group === 'copper' || l.technicalName === 'F.SilkS' || l.technicalName === 'B.SilkS' || l.technicalName === 'Edge.Cuts',
  },
  {
    id: 'top',
    label: 'Top',
    description: 'Top side only',
    activeSide: 'top',
    mirror: false,
    layerVisible: (l) => ['F.Cu', 'F.SilkS', 'Edge.Cuts'].includes(l.technicalName),
  },
  {
    id: 'bottom',
    label: 'Bottom (Flip)',
    description: 'Flipped bottom side (mirrored view)',
    activeSide: 'bottom',
    mirror: true,
    layerVisible: (l) => ['B.Cu', 'B.SilkS', 'Edge.Cuts'].includes(l.technicalName),
  },
  {
    id: 'all-copper',
    label: 'All copper',
    description: 'Every copper layer and the outline',
    layerVisible: (l) => l.group === 'copper' || l.technicalName === 'Edge.Cuts',
  },
  {
    id: 'outer-copper',
    label: 'Outer copper',
    description: 'Top and bottom copper with silkscreen',
    activeSide: 'top',
    mirror: false,
    layerVisible: (l) =>
      ['F.Cu', 'B.Cu', 'F.SilkS', 'B.SilkS', 'Edge.Cuts'].includes(l.technicalName) ||
      (l.technicalName.startsWith('In') && l.technicalName.endsWith('.Cu') ? false : false),
  },
  {
    id: 'inner-copper',
    label: 'Inner copper',
    description: 'Inner copper layers and outline',
    layerVisible: (l) =>
      (l.technicalName.startsWith('In') && l.technicalName.endsWith('.Cu')) || l.technicalName === 'Edge.Cuts',
  },
  {
    id: 'front-assembly',
    label: 'Front assembly',
    description: 'Top assembly: copper, mask, paste, silk, fab, courtyard',
    activeSide: 'top',
    mirror: false,
    layerVisible: (l) =>
      ['F.Cu', 'F.Mask', 'F.Paste', 'F.SilkS', 'F.Fab', 'F.CrtYd', 'Edge.Cuts'].includes(l.technicalName),
  },
  {
    id: 'drawings',
    label: 'Drawings',
    description: 'Fabrication, courtyard and user drawings',
    layerVisible: (l) =>
      ['F.CrtYd', 'B.CrtYd', 'F.Fab', 'B.Fab', 'Dwgs.User', 'Cmts.User', 'Eco1.User', 'Eco2.User', 'Edge.Cuts'].includes(
        l.technicalName,
      ),
  },
  {
    id: 'show-all',
    label: 'Show all',
    description: 'Show every layer',
    layerVisible: () => true,
  },
  {
    id: 'hide-all',
    label: 'Hide all',
    description: 'Hide everything except the board outline',
    layerVisible: (l) => l.technicalName === 'Edge.Cuts',
  },
];

export function makeDefaultLayerStates(layers: PcbLayer[]): Record<string, LayerState> {
  const out: Record<string, LayerState> = {};
  for (const l of layers) {
    out[l.technicalName] = { visible: l.visible, color: l.color, opacity: l.opacity };
  }
  return out;
}

export function applyBuiltinPreset(
  presetId: string,
  layers: PcbLayer[],
  current: PcbAppearance,
): PcbAppearance {
  const preset = BUILTIN_PRESETS.find((p) => p.id === presetId);
  if (!preset) return current;
  const layerStates: Record<string, LayerState> = {};
  for (const l of layers) {
    const prev = current.layerStates[l.technicalName] ?? { visible: l.visible, color: l.color, opacity: l.opacity };
    layerStates[l.technicalName] = { ...prev, visible: preset.layerVisible(l) };
  }
  return {
    ...current,
    layerStates,
    presetName: preset.id,
    activeSide: preset.activeSide ?? current.activeSide,
    activeLayer: null,
    mirror: preset.mirror ?? current.mirror,
  };
}
