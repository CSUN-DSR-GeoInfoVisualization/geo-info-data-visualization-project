// "Fire danger heat map (based off our model)": the FireScope model's daily 0.1-degree tiles from
// GET /api/research/risk-tiles, colored with the SAME five NFDRS tier colors as the risk zones.
// Pure functions only; covered by tests/frontend/opsWeather.check.ts.
import { RISK_TIERS_ASC } from './riskTiers';
import { MASK, landMask } from './opsField';

export interface RiskTiles {
  status: string; date: string; built_at?: string; model: string; step: number;
  tiers: string[]; fields: string[]; tiles: [number, number, number, number][]; // lat (lower-left), lon (lower-left), percentile, tier_index
}

// Percentile breakpoints of the model's tiers (vs ordinary days in the same region): Low < 60, Moderate 60-80,
// High 80-90, Very High 90-97, Extreme >= 97.
export const PCT_BREAKS = [0, 60, 80, 90, 97, 100];
export const TIER_NAMES = ['Low', 'Moderate', 'High', 'Very High', 'Extreme'];
export function tierForPct(p: number) {
  for (let i = 4; i >= 0; i--) if (p >= PCT_BREAKS[i]) return i;
  return 0;
}

const hexRgb = (h: string): [number, number, number] => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)];
export const TIER_RGB: [number, number, number][] = TIER_NAMES.map((n) => hexRgb(RISK_TIERS_ASC.find((t) => t.label === n)!.hex));

// Within a tier the shade deepens with percentile: from the tier color lightened 30% toward white at the band's
// start to the full tier color at its end, so every tile reads its own tier's hue (map, popups and zones agree).
// Translucent; quieter where risk is low.
export function modelRgba(pct: number): [number, number, number, number] {
  const p = Math.min(Math.max(pct, 0), 100), i = tierForPct(p);
  const lo = PCT_BREAKS[i], hi = PCT_BREAKS[i + 1], k = Math.min(1, (p - lo) / Math.max(1, hi - lo));
  const c = TIER_RGB[i], mix = 0.3 * (1 - k);
  const a = [70, 120, 140, 160, 180][i];
  return [Math.round(c[0] + (255 - c[0]) * mix), Math.round(c[1] + (255 - c[1]) * mix), Math.round(c[2] + (255 - c[2]) * mix), a];
}

const key = (lat: number, lon: number) => `${Math.round(lat * 10)},${Math.round(lon * 10)}`;
export function indexTiles(rt: RiskTiles) {
  const m = new Map<string, [number, number, number, number]>();
  for (const t of rt.tiles) m.set(key(t[0], t[1]), t);
  return m;
}
// Tile containing a point (tiles are addressed by their lower-left corner).
export function tileAt(idx: Map<string, [number, number, number, number]>, lon: number, lat: number, step = 0.1) {
  return idx.get(key(Math.floor(lat / step + 1e-9) * step, Math.floor(lon / step + 1e-9) * step)) ?? null;
}

// RGBA pixels on the 0.05-degree land mask (south row first), percentile interpolated between the four nearest
// tile centers that exist; off California land stays clear (no rectangle, no backdrop).
export function modelPixels(rt: RiskTiles): Uint8ClampedArray {
  const idx = indexTiles(rt), mask = landMask(), step = rt.step || 0.1;
  const out = new Uint8ClampedArray(MASK.nx * MASK.ny * 4);
  for (let j = 0; j < MASK.ny; j++) for (let i = 0; i < MASK.nx; i++) {
    if (!mask[j * MASK.nx + i]) continue;
    const lon = MASK.lon0 + i * MASK.step, lat = MASK.lat0 + j * MASK.step;
    const x = (lon - step / 2) / step, y = (lat - step / 2) / step, x0 = Math.floor(x), y0 = Math.floor(y), fx = x - x0, fy = y - y0;
    let w = 0, v = 0;
    for (const [dx, dy, wt] of [[0, 0, (1 - fx) * (1 - fy)], [1, 0, fx * (1 - fy)], [0, 1, (1 - fx) * fy], [1, 1, fx * fy]] as const) {
      const t = idx.get(key((y0 + dy) * step, (x0 + dx) * step));
      if (t && wt > 0) { v += t[2] * wt; w += wt; }
    }
    if (w < 1e-6) continue; // no tile near this pixel
    const [r, g, b, a] = modelRgba(v / w), o = ((MASK.ny - 1 - j) * MASK.nx + i) * 4;
    out[o] = r; out[o + 1] = g; out[o + 2] = b; out[o + 3] = a;
  }
  return out;
}

export const describeTile = (t: [number, number, number, number], rt: RiskTiles) => ({
  tier: rt.tiers?.[t[3]] ?? TIER_NAMES[t[3]] ?? TIER_NAMES[tierForPct(t[2])],
  text: `Riskier than ${Math.round(t[2])}% of ordinary days in this region.`,
  model: rt.model, date: rt.date,
});
