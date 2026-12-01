// Satellite heat detections (NASA FIRMS via /api/ops/hotspots): clusters, known-fire test, words for the card.
// Pure functions only; covered by tests/frontend/opsWeather.check.ts.

export interface Detection {
  lat: number; lon: number; acq_utc: string; acq_pacific?: string; satellite: string; instrument: string;
  frp: number | null; confidence: string | number; daynight: string; age_h: number;
}
export interface HeatCluster {
  id: number; lon: number; lat: number; count: number; maxFrp: number; latestAge: number; latestPacific?: string;
  dets: Detection[]; known: boolean; fireName?: string;
}

// FRP (fire radiative power, MW) in words; ember scale from dim red to white-hot.
export const FRP_BANDS = [
  { max: 5, word: 'low', range: 'under 5 MW', rgb: [190, 40, 20] as const },
  { max: 20, word: 'moderate', range: '5 to 20 MW', rgb: [245, 110, 20] as const },
  { max: 100, word: 'high', range: '20 to 100 MW', rgb: [253, 200, 60] as const },
  { max: Infinity, word: 'very high', range: '100 MW and up', rgb: [255, 248, 230] as const },
];
export const frpBand = (frp: number | null | undefined) => FRP_BANDS.find((b) => (frp ?? 0) < b.max)!;
// Older passes fade: 0-6 h full, 6-12 h, 12-24 h, then older.
export const AGE_STEPS = [
  { max: 6, label: 'under 6 h ago', alpha: 1 },
  { max: 12, label: '6 to 12 h ago', alpha: 0.65 },
  { max: 24, label: '12 to 24 h ago', alpha: 0.4 },
  { max: Infinity, label: 'over 24 h ago', alpha: 0.25 },
];
export const ageAlpha = (h: number) => AGE_STEPS.find((s) => h < s.max)!.alpha;
// Ground pixel edge (m): VIIRS I-band ~375 m, MODIS ~1 km.
export const footprintM = (d: Detection) => (d.instrument === 'MODIS' ? 1000 : 375);

const SAT: Record<string, string> = { N: 'Suomi NPP', N20: 'NOAA-20', N21: 'NOAA-21', T: 'Terra', A: 'Aqua' };
const satName = (d: Detection) => `${d.instrument} on ${SAT[d.satellite] ?? d.satellite}`;

const R = 6371.0088, rad = Math.PI / 180;
export function km(lat1: number, lon1: number, lat2: number, lon2: number) {
  const s = Math.sin(((lat2 - lat1) * rad) / 2) ** 2 + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(((lon2 - lon1) * rad) / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(s));
}

// Single-linkage clusters: detections within `linkKm` of each other join (grid hash + union-find).
export function clusterDetections(dets: Detection[], linkKm = 2): Omit<HeatCluster, 'known' | 'fireName'>[] {
  const parent = dets.map((_, i) => i);
  const find = (i: number): number => (parent[i] === i ? i : (parent[i] = find(parent[i])));
  const cell = linkKm / 111; // degrees of latitude per link distance
  const grid = new Map<string, number[]>();
  dets.forEach((d, i) => {
    const gx = Math.floor(d.lon / cell), gy = Math.floor(d.lat / cell);
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++)
      for (const j of grid.get(`${gx + dx},${gy + dy}`) ?? []) if (km(d.lat, d.lon, dets[j].lat, dets[j].lon) <= linkKm) parent[find(i)] = find(j);
    const k = `${gx},${gy}`;
    grid.set(k, [...(grid.get(k) ?? []), i]);
  });
  const groups = new Map<number, Detection[]>();
  dets.forEach((d, i) => groups.set(find(i), [...(groups.get(find(i)) ?? []), d]));
  return [...groups.values()].map((g, id) => {
    const latest = g.reduce((a, b) => (b.age_h < a.age_h ? b : a));
    return {
      id, count: g.length, dets: g, lon: g.reduce((a, d) => a + d.lon, 0) / g.length, lat: g.reduce((a, d) => a + d.lat, 0) / g.length,
      maxFrp: Math.max(...g.map((d) => d.frp ?? 0)), latestAge: latest.age_h, latestPacific: latest.acq_pacific,
    };
  });
}

// Distance (km) from a point to the nearest edge segment of a ring (local equirectangular; fine at fire scale).
function edgeDistKm(lon: number, lat: number, ring: number[][]): number {
  const kx = 111.32 * Math.cos(lat * rad), ky = 110.57;
  let best = Infinity;
  for (let i = 1; i < ring.length; i++) {
    const ax = (ring[i - 1][0] - lon) * kx, ay = (ring[i - 1][1] - lat) * ky, bx = (ring[i][0] - lon) * kx, by = (ring[i][1] - lat) * ky;
    const dx = bx - ax, dy = by - ay, len = dx * dx + dy * dy;
    const u = len ? Math.min(1, Math.max(0, -(ax * dx + ay * dy) / len)) : 0;
    best = Math.min(best, Math.hypot(ax + u * dx, ay + u * dy));
  }
  return best;
}

// Known fire: a detection inside an active NIFC perimeter or within `edgeKm` of its edge (perimeters lag growth).
export function knownFire(lon: number, lat: number, perimeters: any, edgeKm = 1): string | null {
  for (const ft of perimeters?.features ?? []) {
    const g = ft.geometry;
    const polys: number[][][][] = g?.type === 'Polygon' ? [g.coordinates] : g?.type === 'MultiPolygon' ? g.coordinates : [];
    const name = ft.properties?.poly_IncidentName || ft.properties?.attr_IncidentName || 'an active fire';
    for (const poly of polys) {
      let x0 = 180, x1 = -180, y0 = 90, y1 = -90;
      for (const [x, y] of poly[0] ?? []) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
      const pad = edgeKm / 100;
      if (lon < x0 - pad || lon > x1 + pad || lat < y0 - pad || lat > y1 + pad) continue;
      let hit = false;
      for (const r of poly) for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
        const [xi, yi] = r[i], [xj, yj] = r[j];
        if ((yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) hit = !hit;
      }
      if (hit || edgeDistKm(lon, lat, poly[0] ?? []) <= edgeKm) return name;
    }
  }
  return null;
}

export function classify(dets: Detection[], perimeters: any): HeatCluster[] {
  return clusterDetections(dets).map((c) => {
    const name = c.dets.map((d) => knownFire(d.lon, d.lat, perimeters)).find(Boolean) ?? null;
    return { ...c, known: !!name, fireName: name ?? undefined };
  }).sort((a, b) => Number(a.known) - Number(b.known) || a.latestAge - b.latestAge);
}

const ago = (h: number) => (h < 1 ? 'under an hour ago' : `${Math.round(h)} h ago`);
const hhmm = (d: Detection) => d.acq_pacific?.slice(11, 16) ?? new Date(d.acq_utc).toLocaleTimeString('en-US', { timeZone: 'America/Los_Angeles', hour: '2-digit', minute: '2-digit', hour12: false });

// Plain-words card text for one cluster (its newest detection leads).
export function describe(c: HeatCluster, tz = 'PST') {
  const d = c.dets.reduce((a, b) => (b.age_h < a.age_h ? b : a));
  const band = frpBand(c.maxFrp);
  const where = c.known ? `Inside a known fire (${c.fireName}).` : 'Outside any known fire: possible new start.';
  const lead = c.count > 1
    ? `Satellites saw unusual heat here ${c.count} times; the latest at ${hhmm(d)} ${tz} (${ago(d.age_h)}, ${d.daynight === 'D' ? 'day' : 'night'} pass, ${satName(d)}).`
    : `Satellite saw unusual heat here at ${hhmm(d)} ${tz} (${ago(d.age_h)}, ${d.daynight === 'D' ? 'day' : 'night'} pass, ${satName(d)}).`;
  return {
    title: c.known ? `Heat at ${c.fireName}` : 'New heat spot outside known fires',
    text: `${lead} Intensity ${(c.maxFrp ?? 0).toFixed(1)} MW: ${band.word}. Confidence: ${typeof d.confidence === 'number' ? `${d.confidence}%` : d.confidence}. ${where} Not confirmed as a fire: industrial heat, flares and hot surfaces can also trigger it.`,
    rows: [
      ['Detections', String(c.count)], ['Strongest', `${(c.maxFrp ?? 0).toFixed(1)} MW (${band.word})`], ['Latest pass', `${hhmm(d)} ${tz}, ${ago(d.age_h)}`],
      ['Sensor', satName(d)], ['Footprint', `about ${footprintM(d) === 1000 ? '1 km' : '375 m'} square per detection`],
    ] as [string, string][],
  };
}
