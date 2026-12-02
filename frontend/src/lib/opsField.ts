// Continuous fields, danger zones and the watch-list ranking built on the 0.5 deg forecast in opsWeather.
// Pure functions only; covered by tests/frontend/opsWeather.check.ts.
import { contours } from 'd3-contour';
import countyGeo from '../Data/california-counties.json';
import burnTiles from '../Data/burnable_tiles.json';
import { type OpsForecast, hdw, inCalifornia, compass, HOURS } from './opsWeather';

// Regular node grid over California's bbox; forecast cells are the land nodes of this grid.
export const GRID = { lon0: -124.25, lat0: 32.75, step: 0.5, nx: 21, ny: 19 };
const N = GRID.nx * GRID.ny;
const VARS = ['u', 'v', 'gust', 'hdw', 'temp', 'rh', 'vpd', 'wind'] as const;
type Var = (typeof VARS)[number];

export interface Field {
  f: OpsForecast;
  nodeCell: Int16Array;              // node -> nearest forecast cell (ocean / out-of-state nodes borrow a neighbour)
  data: Record<Var, Float32Array[]>; // [hour][node]; u/v in mph toward east/north (direction the wind blows TO)
  nodeCounty: string[];
}

export const MS_PER_MPH = 0.44704;

// --- counties -----------------------------------------------------------------------------------
const COUNTIES = (countyGeo as any).features.map((ft: any) => {
  const g = ft.geometry;
  const polys = g.type === 'MultiPolygon' ? g.coordinates : [g.coordinates];
  const rings: number[][][] = polys.flat();
  let x0 = 180, x1 = -180, y0 = 90, y1 = -90;
  for (const r of rings) for (const [x, y] of r) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
  return { name: ft.properties.name as string, rings, box: [x0, y0, x1, y1] };
});
export const COUNTY_NAMES: string[] = COUNTIES.map((c: any) => c.name).sort();

export function countyAt(lon: number, lat: number): string {
  for (const c of COUNTIES) {
    if (lon < c.box[0] || lon > c.box[2] || lat < c.box[1] || lat > c.box[3]) continue;
    let hit = false;
    for (const r of c.rings) for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
      const [xi, yi] = r[i], [xj, yj] = r[j];
      if ((yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) hit = !hit;
    }
    if (hit) return c.name;
  }
  return '';
}

// --- field ----------------------------------------------------------------------------------------
export function buildField(f: OpsForecast): Field {
  const idx = new Map(f.cells.map((c, i) => [`${c.lon},${c.lat}`, i]));
  const nodeCell = new Int16Array(N);
  for (let j = 0; j < GRID.ny; j++) for (let i = 0; i < GRID.nx; i++) {
    const lon = +(GRID.lon0 + i * GRID.step).toFixed(3), lat = +(GRID.lat0 + j * GRID.step).toFixed(3);
    let k = idx.get(`${lon},${lat}`);
    if (k === undefined) {
      let best = Infinity;
      f.cells.forEach((c, ci) => { const d = (c.lon - lon) ** 2 + (c.lat - lat) ** 2; if (d < best) { best = d; k = ci; } });
    }
    nodeCell[j * GRID.nx + i] = k!;
  }
  const data = Object.fromEntries(VARS.map((v) => [v, [] as Float32Array[]])) as Record<Var, Float32Array[]>;
  for (let h = 0; h < HOURS; h++) {
    const a = Object.fromEntries(VARS.map((v) => [v, new Float32Array(N)])) as Record<Var, Float32Array>;
    for (let n = 0; n < N; n++) {
      const c = nodeCell[n];
      const s = f.wind[c][h], to = ((f.dir[c][h] + 180) * Math.PI) / 180;
      a.u[n] = s * Math.sin(to); a.v[n] = s * Math.cos(to);
      a.gust[n] = f.gust[c][h]; a.hdw[n] = hdw(f.vpd[c][h], s); a.temp[n] = f.temp[c][h];
      a.rh[n] = f.rh[c][h]; a.vpd[n] = f.vpd[c][h]; a.wind[n] = s;
    }
    for (const v of VARS) data[v].push(a[v]);
  }
  const nodeCounty = Array.from({ length: N }, (_, n) => countyAt(GRID.lon0 + (n % GRID.nx) * GRID.step, GRID.lat0 + Math.floor(n / GRID.nx) * GRID.step));
  return { f, nodeCell, data, nodeCounty };
}

// Bilinear in space, linear in time. Writes into out (reused by the particle loop: no allocation per call).
export function sampleInto(fd: Field, lon: number, lat: number, t: number, vars: readonly Var[], out: Record<string, number>) {
  const x = Math.min(Math.max((lon - GRID.lon0) / GRID.step, 0), GRID.nx - 1.0001);
  const y = Math.min(Math.max((lat - GRID.lat0) / GRID.step, 0), GRID.ny - 1.0001);
  const i = Math.floor(x), j = Math.floor(y), fx = x - i, fy = y - j;
  const n00 = j * GRID.nx + i, n10 = n00 + 1, n01 = n00 + GRID.nx, n11 = n01 + 1;
  const w00 = (1 - fx) * (1 - fy), w10 = fx * (1 - fy), w01 = (1 - fx) * fy, w11 = fx * fy;
  const tc = Math.min(Math.max(t, 0), HOURS - 1), h0 = Math.floor(tc), h1 = Math.min(h0 + 1, HOURS - 1), a = tc - h0;
  for (const v of vars) {
    const A = fd.data[v][h0], B = fd.data[v][h1];
    const p = A[n00] * w00 + A[n10] * w10 + A[n01] * w01 + A[n11] * w11;
    const q = B[n00] * w00 + B[n10] * w10 + B[n01] * w01 + B[n11] * w11;
    out[v] = p + (q - p) * a;
  }
  return out;
}

export const sampleAll = (fd: Field, lon: number, lat: number, t: number) => {
  const o = sampleInto(fd, lon, lat, t, VARS, {}) as Record<Var, number>;
  const speed = Math.hypot(o.u, o.v);
  return { ...o, speed, fromDeg: ((Math.atan2(-o.u, -o.v) * 180) / Math.PI + 360) % 360 };
};

// --- land mask (0.05 deg) -------------------------------------------------------------------------
export const MASK = { lon0: -124.5, lat0: 32.5, step: 0.05, nx: 211, ny: 191 };
// How much there is to burn (0-1) per 0.1-degree tile, from MODIS land cover (scripts/build_burnable_tiles.py):
// the weather-only heat map fades over desert, farmland and water (owner, 2026-12-01: Imperial lit up red).
const BURN = burnTiles as Record<string, number>;
const burnTile = (lon: number, lat: number): number | undefined => {
  const v = BURN[`${(Math.floor(lat * 10 + 1e-9) / 10).toFixed(1)},${(Math.floor(lon * 10 + 1e-9) / 10).toFixed(1)}`];
  return v === undefined ? undefined : v / 100;
};
export const burnAt = (lon: number, lat: number) => burnTile(lon, lat) ?? 1; // heat-map pixels are clipped to California already
let burnCache: Float32Array | null = null;
export function burnMask(): Float32Array {
  if (burnCache) return burnCache;
  const b = new Float32Array(MASK.nx * MASK.ny);
  for (let j = 0; j < MASK.ny; j++) for (let i = 0; i < MASK.nx; i++) b[j * MASK.nx + i] = burnAt(MASK.lon0 + i * MASK.step, MASK.lat0 + j * MASK.step);
  return (burnCache = b);
}
let maskCache: Uint8Array | null = null;
export function landMask(): Uint8Array {
  if (maskCache) return maskCache;
  const m = new Uint8Array(MASK.nx * MASK.ny);
  for (let j = 0; j < MASK.ny; j++) for (let i = 0; i < MASK.nx; i++)
    m[j * MASK.nx + i] = inCalifornia(MASK.lon0 + i * MASK.step, MASK.lat0 + j * MASK.step) ? 1 : 0;
  return (maskCache = m);
}
export function isLand(lon: number, lat: number): boolean {
  const i = Math.round((lon - MASK.lon0) / MASK.step), j = Math.round((lat - MASK.lat0) / MASK.step);
  return i >= 0 && j >= 0 && i < MASK.nx && j < MASK.ny && landMask()[j * MASK.nx + i] === 1;
}

// --- danger zones -----------------------------------------------------------------------------------
// Class = Hot-Dry-Windy band (Elevated >= 50, High >= 150, Extreme >= 300), raised one class where the
// FireScope risk tier of the county beneath is High or above and HDW is at least 25 (weather must take part).
export const DANGER = [
  { level: 1, label: 'Elevated', rule: 'HDW 50 to 150, or HDW 25+ on High-tier land', rgb: [245, 158, 11] as const },
  { level: 2, label: 'Critical', rule: 'HDW 150 to 300, or one class up on High-tier land', rgb: [234, 88, 12] as const },
  { level: 3, label: 'Extreme', rule: 'HDW 300 and up, or one class up on High-tier land', rgb: [185, 28, 28] as const },
];
export const HIGH_TIERS = new Set(['High', 'Very High', 'Extreme']);
const smooth = (a: number, b: number, x: number) => { const k = Math.min(Math.max((x - a) / (b - a), 0), 1); return k * k * (3 - 2 * k); };
export const hdwLevel = (h: number) => h < 50 ? h / 50 : h < 150 ? 1 + (h - 50) / 100 : h < 300 ? 2 + (h - 150) / 150 : Math.min(3.5, 3 + (h - 300) / 300);
export const dangerScore = (h: number, tier: string) => Math.min(3.5, hdwLevel(h) + (HIGH_TIERS.has(tier) ? smooth(15, 25, h) : 0));
export const dangerClass = (score: number) => [...DANGER].reverse().find((d) => score >= d.level) ?? null;

export interface DangerPoly { level: number; label: string; polygon: number[][][]; center: [number, number]; area: number }

// Danger score on the 0.05 deg land mask (bilinear from the 0.5 deg nodes); NaN off land. Feeds both the
// heat map and the contours, so they always agree.
export function dangerGrid(fd: Field, t: number, tierOf: (county: string) => string): Float64Array {
  const mask = landMask();
  const nodeScore = new Float32Array(N);
  const tmp: Record<string, number> = {};
  for (let n = 0; n < N; n++) {
    const lon = GRID.lon0 + (n % GRID.nx) * GRID.step, lat = GRID.lat0 + Math.floor(n / GRID.nx) * GRID.step;
    nodeScore[n] = dangerScore(sampleInto(fd, lon, lat, t, ['hdw'], tmp).hdw, tierOf(fd.nodeCounty[n] || countyAt(lon, lat)));
  }
  const vals = new Float64Array(MASK.nx * MASK.ny).fill(NaN);
  for (let j = 0; j < MASK.ny; j++) for (let i = 0; i < MASK.nx; i++) {
    const k = j * MASK.nx + i;
    if (!mask[k]) continue;
    const x = Math.min(Math.max((MASK.lon0 + i * MASK.step - GRID.lon0) / GRID.step, 0), GRID.nx - 1.0001);
    const y = Math.min(Math.max((MASK.lat0 + j * MASK.step - GRID.lat0) / GRID.step, 0), GRID.ny - 1.0001);
    const gi = Math.floor(x), gj = Math.floor(y), fx = x - gi, fy = y - gj, n0 = gj * GRID.nx + gi;
    vals[k] = nodeScore[n0] * (1 - fx) * (1 - fy) + nodeScore[n0 + 1] * fx * (1 - fy) + nodeScore[n0 + GRID.nx] * (1 - fx) * fy + nodeScore[n0 + GRID.nx + 1] * fx * fy;
  }
  return vals;
}

// Heat-map ramp over the danger score: green (0, risk eases) -> yellow (1, Elevated) -> orange (2, High) -> red (3+, Extreme).
export const HEAT_STOPS: [number, [number, number, number]][] = [[0, [34, 197, 94]], [1, [250, 204, 21]], [2, [249, 115, 22]], [3, [220, 38, 38]], [3.5, [153, 27, 27]]];
export function dangerRgb(score: number): [number, number, number] {
  const x = Math.min(Math.max(score, 0), 3.5);
  for (let i = 1; i < HEAT_STOPS.length; i++) {
    const [b, cb] = HEAT_STOPS[i];
    if (x <= b) {
      const [a, ca] = HEAT_STOPS[i - 1], k = (x - a) / (b - a);
      return [Math.round(ca[0] + (cb[0] - ca[0]) * k), Math.round(ca[1] + (cb[1] - ca[1]) * k), Math.round(ca[2] + (cb[2] - ca[2]) * k)];
    }
  }
  return HEAT_STOPS[HEAT_STOPS.length - 1][1];
}

// "Peak in the next 12 h": each pixel's highest danger score over the forecast window and the hour it peaks,
// so the map does not look calm in the evening just because HDW collapses after sunset.
export function dangerPeakGrid(fd: Field, tierOf: (county: string) => string): { grid: Float64Array; hour: Uint8Array } {
  const grid = new Float64Array(MASK.nx * MASK.ny).fill(NaN), hour = new Uint8Array(MASK.nx * MASK.ny);
  for (let h = 0; h < HOURS; h++) {
    const g = dangerGrid(fd, h, tierOf);
    for (let k = 0; k < g.length; k++) if (!Number.isNaN(g[k]) && (Number.isNaN(grid[k]) || g[k] > grid[k])) { grid[k] = g[k]; hour[k] = h; }
  }
  return { grid, hour };
}
export const maskIndex = (lon: number, lat: number) => {
  const i = Math.round((lon - MASK.lon0) / MASK.step), j = Math.round((lat - MASK.lat0) / MASK.step);
  return i >= 0 && j >= 0 && i < MASK.nx && j < MASK.ny ? j * MASK.nx + i : -1;
};

// Contour the danger score into smooth nested zone polygons (thin outlines + labels over the heat map).
export function dangerZones(fd: Field, t: number, tierOf: (county: string) => string, grid?: Float64Array): DangerPoly[] {
  const burn = burnMask(); // no outline or label where there is almost nothing to burn
  const vals = (grid ?? dangerGrid(fd, t, tierOf)).map((v, k) => (Number.isNaN(v) || burn[k] < 0.25 ? 0 : v));
  const out: DangerPoly[] = [];
  // d3-contour puts value k at grid point (i, j) = (k % nx, k / nx) + 0.5: undo the half-cell offset.
  const toLL = ([x, y]: number[]) => [MASK.lon0 + (x - 0.5) * MASK.step, MASK.lat0 + (y - 0.5) * MASK.step];
  for (const mp of contours().size([MASK.nx, MASK.ny]).smooth(true).thresholds(DANGER.map((d) => d.level))(Array.from(vals))) {
    const d = DANGER.find((x) => x.level === mp.value)!;
    for (const poly of mp.coordinates) {
      const rings = poly.map((r) => r.map(toLL));
      let a = 0, cx = 0, cy = 0;
      const r0 = rings[0];
      for (let i = 0, j = r0.length - 1; i < r0.length; j = i++) {
        const c = r0[j][0] * r0[i][1] - r0[i][0] * r0[j][1];
        a += c; cx += (r0[j][0] + r0[i][0]) * c; cy += (r0[j][1] + r0[i][1]) * c;
      }
      if (Math.abs(a) < 1e-9) continue;
      out.push({ level: d.level, label: d.label, polygon: rings, center: [cx / (3 * a), cy / (3 * a)], area: Math.abs(a / 2) });
    }
  }
  return out;
}

// Station fire-weather class from the latest observation; thresholds sit close to common California Red Flag
// criteria (humidity 15% or lower with gusts 25 mph or more). FireScope display classes, not an NWS product.
export const STATION_CLASSES = [
  { label: 'Critical', rule: 'humidity under 15% with gusts 25 mph or more', rgb: [220, 38, 38] as const },
  { label: 'Elevated', rule: 'humidity under 25%, or gusts 35 mph or more', rgb: [249, 115, 22] as const },
  { label: 'Watch', rule: 'humidity under 35%, or gusts 25 mph or more', rgb: [250, 204, 21] as const },
  { label: 'Low', rule: 'none of the above', rgb: [34, 197, 94] as const },
];
export function stationClass(rh: number | null | undefined, gust: number | null | undefined) {
  if (rh == null && gust == null) return null;
  const r = rh ?? 100, g = gust ?? 0;
  if (r < 15 && g >= 25) return STATION_CLASSES[0];
  if (r < 25 || g >= 35) return STATION_CLASSES[1];
  if (r < 35 || g >= 25) return STATION_CLASSES[2];
  return STATION_CLASSES[3];
}

// --- geo + units ------------------------------------------------------------------------------------
const R_KM = 6371.0088;
export function distBearing(lat1: number, lon1: number, lat2: number, lon2: number) {
  const r = Math.PI / 180, dLat = (lat2 - lat1) * r, dLon = (lon2 - lon1) * r;
  const s = Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.sin(dLon / 2) ** 2;
  const km = 2 * R_KM * Math.asin(Math.sqrt(s));
  const y = Math.sin(dLon) * Math.cos(lat2 * r), x = Math.cos(lat1 * r) * Math.sin(lat2 * r) - Math.sin(lat1 * r) * Math.cos(lat2 * r) * Math.cos(dLon);
  return { km, mi: km / 1.609344, bearing: ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360 };
}
export const fromStation = (lat1: number, lon1: number, lat2: number, lon2: number) => {
  const d = distBearing(lat1, lon1, lat2, lon2);
  return d.mi < 0.5 ? 'at the station' : `${Math.round(d.mi)} mi ${compass(d.bearing)}`;
};

export type SpeedUnit = 'mph' | 'kn';
export const speed = (mph: number, u: SpeedUnit) => `${Math.round(u === 'kn' ? mph * 0.868976 : mph)} ${u === 'kn' ? 'kn' : 'mph'}`;

// --- watch list -----------------------------------------------------------------------------------
export interface WatchRow {
  cell: number; lon: number; lat: number; county: string; tier: string; tierRank: number;
  peakHdw: number; peakHour: number; gust: number; gustFrom: number; fireKm: number; distMi?: number; bearing?: number;
  burn: number; // 0-1 mean fuel weight of the cell (MODIS land cover)
}
const TIER_RANK: Record<string, number> = { Low: 0, Moderate: 1, High: 2, 'Very High': 3, Extreme: 4 };

// PRIORITY: peak HDW over the next 12 h weighted by how much there is to burn in the cell (so desert and
// farmland don't top the list), then the FireScope tier beneath, then closeness to an active fire.
export function rankCells(f: OpsForecast, cellCounty: string[], tierOf: (c: string) => string, fires: { lon: number; lat: number }[],
  opt: { county?: string; station?: { lat: number; lon: number }; radiusMi?: number } = {}): WatchRow[] {
  const rows: WatchRow[] = [];
  f.cells.forEach((c, i) => {
    if (opt.county && cellCounty[i] !== opt.county) return;
    let distMi: number | undefined, bearing: number | undefined;
    if (opt.station) {
      const d = distBearing(opt.station.lat, opt.station.lon, c.lat, c.lon);
      if (d.mi > (opt.radiusMi ?? 30)) return;
      distMi = d.mi; bearing = d.bearing;
    }
    let peakHdw = -1, peakHour = 0, gust = -1, gustFrom = 0;
    for (let h = 0; h < f.times.length && h < HOURS; h++) {
      const v = hdw(f.vpd[i][h], f.wind[i][h]);
      if (v > peakHdw) { peakHdw = v; peakHour = h; }
      if (f.gust[i][h] > gust) { gust = f.gust[i][h]; gustFrom = f.dir[i][h]; }
    }
    const fireKm = fires.reduce((m, p) => Math.min(m, distBearing(c.lat, c.lon, p.lat, p.lon).km), Infinity);
    const tier = tierOf(cellCounty[i]);
    // mean fuel weight over the cell's California tiles only (out-of-state tiles are unknown, not "full fuel")
    let bs = 0, bn = 0;
    for (let a = -2; a <= 2; a++) for (let b = -2; b <= 2; b++) { const v = burnTile(c.lon + b * 0.1, c.lat + a * 0.1); if (v !== undefined) { bs += v; bn++; } }
    const burn = bn ? bs / bn : 1;
    rows.push({ cell: i, lon: c.lon, lat: c.lat, county: cellCounty[i], tier, tierRank: TIER_RANK[tier] ?? -1, peakHdw, peakHour, gust, gustFrom, fireKm, distMi, bearing, burn });
  });
  return rows.sort((a, b) => b.peakHdw * b.burn - a.peakHdw * a.burn || b.tierRank - a.tierRank || a.fireKm - b.fireKm);
}
