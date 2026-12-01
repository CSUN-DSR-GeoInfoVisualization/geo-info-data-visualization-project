// Firefighter operations weather for the Risk Map: a 12-hour hourly forecast on a California
// land grid. First from our server's shared copy (/api/ops/forecast: one Open-Meteo fetch per hour
// for every visitor); if that fails, the browser calls Open-Meteo directly. Pure helpers are
// exported for the self-check in tests/frontend/opsWeather.check.ts.
import caOutline from '../Data/california-outline.json';
import { getApiBaseUrl } from '../config/apiBase';

// shortcut: 0.25 deg is 664 land cells, which Open-Meteo bills as 664 calls and its free tier
// allows 600 per minute (measured 2026-12-01: batches 3-4 returned 429). 0.5 deg is 172 cells
// in one ~200 KB request. Upgrade to 0.25 deg only with a paid Open-Meteo key.
export const GRID_STEP = 0.5;
export const HOURS = 13; // now + 12
export const MODEL = 'gfs_hrrr';
export const SOURCE_LINE = 'Forecast: NOAA HRRR (blended with GFS) via Open-Meteo, updated hourly';
const TTL_MS = 30 * 60 * 1000;
const STALE_MAX_MS = 6 * 60 * 60 * 1000; // on an Open-Meteo error/429, keep showing a forecast up to 6 h old
const LS_KEY = 'firescope.opsWeather.v1';

export interface Cell { lat: number; lon: number }
export interface OpsForecast {
  cells: Cell[];
  times: string[];     // local ISO hours, America/Los_Angeles
  temp: number[][];    // [cell][hour] deg F
  rh: number[][];      // %
  vpd: number[][];     // kPa (as Open-Meteo returns it)
  wind: number[][];    // mph, sustained 10 m
  dir: number[][];     // deg, direction the wind blows FROM
  gust: number[][];    // mph
  fetchedAt: number;   // epoch ms
  stale?: string;      // set when Open-Meteo failed and an older cached forecast is shown (the reason)
}

const RINGS = (caOutline as any).features[0].geometry.coordinates as number[][][];

// Even-odd test over every ring of the outline (bays and islands are their own rings).
export function inCalifornia(lon: number, lat: number): boolean {
  let inside = false;
  for (const r of RINGS) {
    for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
      const [xi, yi] = r[i], [xj, yj] = r[j];
      if ((yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
    }
  }
  return inside;
}

export function caGrid(step = GRID_STEP): Cell[] {
  const cells: Cell[] = [];
  for (let lat = 32.5 + step / 2; lat < 42; lat += step)
    for (let lon = -124.5 + step / 2; lon < -114; lon += step)
      if (inCalifornia(lon, lat)) cells.push({ lat: +lat.toFixed(3), lon: +lon.toFixed(3) });
  return cells;
}

export function forecastUrl(cells: Cell[]): string {
  const p = new URLSearchParams({
    latitude: cells.map((c) => c.lat).join(','),
    longitude: cells.map((c) => c.lon).join(','),
    hourly: 'temperature_2m,relative_humidity_2m,vapour_pressure_deficit,wind_speed_10m,wind_direction_10m,wind_gusts_10m',
    forecast_hours: String(HOURS),
    timezone: 'America/Los_Angeles',
    wind_speed_unit: 'mph',
    temperature_unit: 'fahrenheit',
    models: MODEL,
  });
  return `https://api.open-meteo.com/v1/forecast?${p}`;
}

let memo: OpsForecast | null = null;
let inflight: Promise<OpsForecast> | null = null;

export function loadOpsForecast(): Promise<OpsForecast> {
  const now = Date.now();
  if (memo && now - memo.fetchedAt < TTL_MS) return Promise.resolve(memo);
  let saved: OpsForecast | null = null;
  try {
    saved = JSON.parse(localStorage.getItem(LS_KEY) || 'null') as OpsForecast | null;
    if (saved && now - saved.fetchedAt < TTL_MS && saved.cells?.length) return Promise.resolve((memo = saved));
  } catch { /* storage blocked or corrupt: fetch fresh */ }
  const fallback = [memo, saved].find((x) => x && x.cells?.length && now - x.fetchedAt < STALE_MAX_MS) ?? null;
  if (inflight) return inflight;
  const cells = caGrid();
  inflight = fetchShared()
    .catch(() => fetchDirect(cells)) // server down, 503 (its Open-Meteo budget refused) or no API base: call Open-Meteo ourselves
    .then((f) => {
      memo = f;
      try { localStorage.setItem(LS_KEY, JSON.stringify(f)); } catch { /* quota or private mode */ }
      return f;
    })
    .catch((e) => {
      // shortcut: per-IP free tier (10,000 calls/day, 172 per load); a shared office IP can run out. Keep the last
      // forecast, clearly dated, instead of a blank layer.
      if (fallback) return { ...fallback, stale: String(e?.message || e) };
      throw e;
    })
    .finally(() => { inflight = null; });
  return inflight;
}

// The server's shared copy (GET /api/ops/forecast, docs/ops-layers.md): the same grid and variables,
// fetched once per hour for everyone, already in the OpsForecast shape.
export async function fetchShared(base = getApiBaseUrl()): Promise<OpsForecast> {
  if (!base) throw new Error('no API base');
  const r = await fetch(`${base}/ops/forecast`);
  if (!r.ok) throw new Error(`server forecast ${r.status}`);
  const d = await r.json();
  if (!Array.isArray(d?.cells) || !d.cells.length || !Array.isArray(d.temp) || d.temp.length !== d.cells.length)
    throw new Error('server forecast malformed');
  const { cells, times, temp, rh, vpd, wind, dir, gust, fetchedAt } = d;
  return { cells, times, temp, rh, vpd, wind, dir, gust, fetchedAt };
}

function fetchDirect(cells: Cell[]): Promise<OpsForecast> {
  return fetch(forecastUrl(cells))
    .then(async (r) => {
      if (r.status === 429) {
        // Open-Meteo says which limit: per minute (shared briefly) or per day (per network address)
        const reason = String((await r.json().catch(() => null))?.reason ?? '');
        throw new Error(/daily/i.test(reason) ? 'Open-Meteo daily limit reached for this network; it resets tomorrow' : 'Open-Meteo rate limit reached; try again in a minute');
      }
      if (!r.ok) throw new Error(`Open-Meteo ${r.status}`);
      return r.json();
    })
    .then((rows: any[]) => {
      const list = Array.isArray(rows) ? rows : [rows];
      const pick = (k: string) => list.map((d) => (d.hourly?.[k] ?? []).map((v: number | null) => v ?? 0));
      const f: OpsForecast = {
        cells, times: list[0]?.hourly?.time ?? [],
        temp: pick('temperature_2m'), rh: pick('relative_humidity_2m'), vpd: pick('vapour_pressure_deficit'),
        wind: pick('wind_speed_10m'), dir: pick('wind_direction_10m'), gust: pick('wind_gusts_10m'),
        fetchedAt: Date.now(),
      };
      return f;
    });
}

// Hot-Dry-Windy Index (Srock et al. 2018, Atmosphere 9(7):279): VPD in hPa x wind in m/s.
// The paper takes the max over the lowest 500 m; we only have 2 m VPD and 10 m wind, so this
// surface value reads lower than the published index.
export const hdw = (vpdKpa: number, windMph: number) => vpdKpa * 10 * windMph * 0.44704;

// FireScope display bands: the paper defines no official HDW thresholds.
export const HDW_CLASSES = [
  { min: 0, label: 'Low', range: 'under 50', rgb: [254, 240, 138] as const },
  { min: 50, label: 'Elevated', range: '50 to 150', rgb: [251, 146, 60] as const },
  { min: 150, label: 'Critical', range: '150 to 300', rgb: [220, 38, 38] as const }, // not 'High': that word is the model's tier
  { min: 300, label: 'Extreme', range: '300 and up', rgb: [127, 29, 29] as const },
];
export const hdwClass = (v: number) => [...HDW_CLASSES].reverse().find((c) => v >= c.min)!;

export const GUST_CLASSES = [
  { min: 0, label: 'Under 20 mph', rgb: [255, 255, 255] as const },
  { min: 20, label: '20 to 35 mph', rgb: [250, 204, 21] as const },
  { min: 35, label: '35 to 50 mph', rgb: [249, 115, 22] as const },
  { min: 50, label: '50 mph and up', rgb: [217, 70, 239] as const },
];
export const gustClass = (mph: number) => [...GUST_CLASSES].reverse().find((c) => mph >= c.min)!;

const COMPASS = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'];
export const compass = (deg: number) => COMPASS[Math.round((((deg % 360) + 360) % 360) / 22.5) % 16];
// Meteorological direction is where wind comes FROM; arrows and spread point where it goes TO.
export const downwind = (fromDeg: number) => (fromDeg + 180) % 360;

// "Now" or "+3 h · 14:00"; times are Pacific local from the API, so PST in winter and PDT in summer.
export function hourLabel(times: string[], h: number): string {
  if (h === 0) return 'Now';
  const t = times[h]?.slice(11, 16) ?? '';
  return `+${h} h${t ? ` · ${t}` : ''}`;
}

export function nearestCell(cells: Cell[], lon: number, lat: number, maxDeg = GRID_STEP * 1.5): number {
  let best = -1, bestD = maxDeg * maxDeg;
  cells.forEach((c, i) => {
    const d = (c.lon - lon) ** 2 + (c.lat - lat) ** 2;
    if (d <= bestD) { bestD = d; best = i; }
  });
  return best;
}

// Point at distance km along a compass bearing (equirectangular; fine at these scales).
export function offset(lon: number, lat: number, bearingDeg: number, km: number): [number, number] {
  const b = (bearingDeg * Math.PI) / 180;
  return [lon + (km * Math.sin(b)) / (111.32 * Math.cos((lat * Math.PI) / 180)), lat + (km * Math.cos(b)) / 110.57];
}

// Wedge from the fire's edge toward the downwind bearing. Length grows with HDW, capped at 30 km.
// It is a direction cue only: no rate of spread, no acreage.
export function spreadCone(lon: number, lat: number, radiusKm: number, bearing: number, hdwVal: number): [number, number][] {
  const len = Math.min(5 + hdwVal / 15, 30);
  const far = radiusKm + len;
  const pts: [number, number][] = [offset(lon, lat, bearing - 90, radiusKm * 0.6)];
  for (let a = -25; a <= 25; a += 5) pts.push(offset(lon, lat, bearing + a, far));
  pts.push(offset(lon, lat, bearing + 90, radiusKm * 0.6));
  return pts;
}
