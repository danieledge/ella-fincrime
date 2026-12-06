import { formatValue, toNumber } from '../format';
import type { Row, StatTilesSpec } from '../types';

export interface ShapedTile {
  label: string;
  display: string;
  missing: boolean;
  compare?: { label: string; display: string; direction: 'up' | 'down' | 'flat'; text: string };
}

/** One figure per tile, taken from the first row of the tile's handle. Comparisons are spelled out in words. */
export function shapeStatTiles(spec: StatTilesSpec, rowsByHandle: Record<string, Row[] | undefined>): ShapedTile[] {
  return spec.body.tiles.map((t) => {
    const raw = rowsByHandle[t.handle]?.[0]?.[t.field];
    const n = toNumber(raw);
    const missing = raw === undefined || raw === null || raw === '';
    const display = missing ? 'not available' : formatValue(t.format, raw);
    const tile: ShapedTile = { label: t.label, display, missing };
    if (t.compareTo && n !== null) {
      const cmpRaw = rowsByHandle[t.compareTo.handle]?.[0]?.[t.compareTo.field];
      const c = toNumber(cmpRaw);
      if (c !== null) {
        const label = t.compareTo.label ?? 'before';
        const diff = n - c;
        const direction = diff > 0 ? 'up' : diff < 0 ? 'down' : 'flat';
        let text: string;
        if (direction === 'flat') text = `unchanged against ${label}`;
        else if (t.format === 'percent') {
          text = `${direction === 'up' ? 'up' : 'down'} ${Math.abs(diff * 100).toFixed(0)} points against ${label}`;
        } else if (c !== 0) {
          text = `${direction === 'up' ? 'up' : 'down'} ${Math.abs((diff / c) * 100).toFixed(0)}% against ${label}`;
        } else {
          text = `${direction === 'up' ? 'up' : 'down'} from zero against ${label}`;
        }
        tile.compare = { label, display: formatValue(t.format, cmpRaw), direction, text };
      }
    }
    return tile;
  });
}
