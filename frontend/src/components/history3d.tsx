// 3D view of a year's damaged buildings (History page). Lazy-loaded so MapLibre and
// deck.gl's MapLibre bridge only download when someone opens it.
// Two levels of detail: /api/history/footprints/year-points (every inspected building of the year as a point,
// ~0.1-0.2 MB) loads on open and on year switch; a fire's footprint polygons (/api/history/footprints) load
// only for the selected fire and for fires in view once zoomed in (Overture Maps footprints x CAL FIRE DINS).
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import { MapboxOverlay } from '@deck.gl/mapbox';
import { GeoJsonLayer, PolygonLayer, ScatterplotLayer } from '@deck.gl/layers';
import { SimpleMeshLayer } from '@deck.gl/mesh-layers';
import { ROOF_MESH, fitRoof, defaultHouse, buildingLook } from './building3d';
import { ArrowClockwise, ArrowCounterClockwise, Angle, ArrowsOut, MagnifyingGlassPlus, X } from '@phosphor-icons/react';
import { apiFetch } from '../services/api';
// California outline dissolved from the risk maps' county file (scripts/build_california_outline.py).
import caOutline from '../Data/california-outline.json';

type BBox = [number, number, number, number];
export type FootprintFire = { id: string; year: number; name: string };
// The fire the page has selected: its 3D-index id (null when CAL FIRE inspected no buildings) and perimeter bounds.
export type Focus3D = { key: string; name: string; fireId: string | null; bbox: BBox | null };
type Structure = { damage: string; address: string | null; type: string | null; category: string | null; lon: number; lat: number };
type YearFire = { id: string; name: string; started: number | null; counts: Record<string, number>; bbox: BBox | null; n: number };
// points: flat [lon, lat, damage (index into `damage`), fire (index into `fires`)] per building.
type YearPoints = { year: number; damage: string[]; fires: YearFire[]; counts: Record<string, number>; bbox: BBox | null; points: number[] };
type FireFile = {
  structures: Structure[];
  features: { geometry: { type: string; coordinates: any }; properties: { damage: string; height?: number; s: number } }[];
};

// Same colors as the History page's 2D damage dots (DINSDamageOverlay).
const DAMAGE: { key: string; label: string; rgb: [number, number, number] }[] = [
  { key: 'Destroyed', label: 'Destroyed (>50%)', rgb: [220, 38, 38] },
  { key: 'Major', label: 'Major (25–50%)', rgb: [249, 115, 22] },
  { key: 'Minor', label: 'Minor (10–25%)', rgb: [234, 179, 8] },
  { key: 'Affected', label: 'Affected (1–9%)', rgb: [34, 197, 94] },
  { key: 'No Damage', label: 'No damage', rgb: [59, 130, 246] },
];
const RGB = Object.fromEntries(DAMAGE.map((d) => [d.key, d.rgb])) as Record<string, [number, number, number]>;
const colorOf = (k: string): [number, number, number, number] => [...(RGB[k] || [156, 163, 175]), 235] as [number, number, number, number];

// Perimeter colors by fire size, as on the 2D History map (outline color = size).
const SIZES: { label: string; min: number; rgb: [number, number, number] }[] = [
  { label: '10k+ ac', min: 10000, rgb: [139, 0, 0] },
  { label: '1k–10k ac', min: 1000, rgb: [220, 38, 38] },
  { label: '100–1k ac', min: 100, rgb: [249, 115, 22] },
  { label: '<100 ac', min: 0, rgb: [234, 179, 8] },
];
const sizeRgb = (acres: number) => (SIZES.find((z) => acres >= z.min) || SIZES[3]).rgb;
const BORDER: [number, number, number] = [30, 41, 59]; // slate-800: reads on light basemap tiles
const CALIFORNIA: BBox = [-124.5, 32.5, -114.1, 42.0];
// Flat layers write no depth, so the extruded buildings drawn after them always sit on top.
const FLAT = { depthWriteEnabled: false, depthCompare: 'always' } as const;
const STYLE_URL = 'https://tiles.openfreemap.org/styles/liberty';
// The OpenFreeMap style supplies its own OpenFreeMap / OpenMapTiles / OpenStreetMap credit.
const ATTRIBUTION = 'Buildings: <a href="https://overturemaps.org" target="_blank" rel="noopener">Overture Maps</a> · Damage: CAL FIRE DINS';
const PITCH = 55;
const CLOSE_ZOOM = 16; // ~1 m per pixel in California: a house is 12+ px wide, big enough to tap.
const DETAIL_ZOOM = 12; // from here footprints load for the fires in view
const STATE_PITCH = 20; // the California view: a gentle tilt keeps the whole state readable
const mq = (q: string) => typeof window !== 'undefined' && !!window.matchMedia?.(q).matches;
const COARSE = mq('(pointer: coarse)');
const HOVER = mq('(hover: hover) and (pointer: fine)'); // hover previews only where hover exists
const REDUCED = mq('(prefers-reduced-motion: reduce)');
const ms = (n: number) => (REDUCED ? 0 : n);
const fmtDate = (t: number | null) => (t ? new Date(t).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' }) : null);
// MapLibre's zoom/compass buttons are 29 px; lift them to the 44 px touch-target minimum.
// Fire details sit beside the map on wide screens and under it on phones.
const MAP_CSS = `.history-3d .maplibregl-ctrl-group button { width: 44px; height: 44px; }
.history-3d-main { display: grid; gap: 12px; }
@media (min-width: 900px) { .history-3d-main.has-card { grid-template-columns: minmax(0, 1fr) 280px; } .history-3d-card { max-height: 24rem; overflow-y: auto; } }`;
const FOCUS = 'focus-visible:ring-[3px] focus-visible:ring-ring/50 outline-none';
const CTL = `inline-flex items-center justify-center gap-2 bg-white/95 border rounded-md shadow text-gray-800 text-sm font-medium hover:bg-gray-100 active:bg-gray-200 cursor-pointer ${FOCUS}`;

// Every visited year's points stay in memory (~1 MB parsed each); footprint files are kept for the last 24 fires.
const POINTS_CACHE = new Map<number, YearPoints>();
const POINTS_INFLIGHT = new Map<number, Promise<YearPoints>>();
/** The year's light points payload, cached; also used by the History page to prefetch on idle. */
export function loadYearPoints(year: number): Promise<YearPoints> {
  const hit = POINTS_CACHE.get(year);
  if (hit) return Promise.resolve(hit);
  let p = POINTS_INFLIGHT.get(year);
  if (!p) {
    p = apiFetch(`/history/footprints/year-points?year=${year}`)
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((d: YearPoints) => { POINTS_CACHE.set(year, d); return d; })
      .finally(() => POINTS_INFLIGHT.delete(year));
    POINTS_INFLIGHT.set(year, p);
  }
  return p;
}
const FIRE_CACHE = new Map<string, FireFile>();
function loadFireFile(year: number, id: string, signal: AbortSignal): Promise<FireFile> {
  const key = `${year}_${id}`;
  const hit = FIRE_CACHE.get(key);
  if (hit) return Promise.resolve(hit);
  // Plain fetch (not apiFetch): apiFetch shares one in-flight request per URL, so aborting a stale request
  // would also reject a newer caller for the same fire.
  return fetch(`${import.meta.env.VITE_API_URL}/history/footprints?fire=${encodeURIComponent(id)}&year=${year}`, { signal })
    .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
    .then((f: FireFile) => {
      FIRE_CACHE.set(key, f);
      while (FIRE_CACHE.size > 24) FIRE_CACHE.delete(FIRE_CACHE.keys().next().value as string);
      return f;
    });
}
const emptyYear = (year: number): YearPoints => ({ year, damage: [], fires: [], counts: {}, bbox: null, points: [] });

// Index into `structures` of whatever was picked: dot data are the indices; footprints and columns carry `s`.
const structureOf = (info: any): number | null =>
  info?.object == null ? null : info.layer?.id === 'damage-dots' ? info.object : info.object.s ?? null;

// Centre of the heaviest damage: the ~400 m cell (plus its neighbours) with the most damaged buildings,
// over all points or one fire's (damage index 4 = No Damage).
function worstDamageCentre(p: number[], fire: number | null): [number, number] | null {
  const C = 0.004;
  const cells = new Map<string, number>();
  const use = (i: number) => p[i + 2] !== 4 && (fire == null || p[i + 3] === fire);
  for (let i = 0; i < p.length; i += 4) if (use(i)) { const k = `${Math.floor(p[i] / C)},${Math.floor(p[i + 1] / C)}`; cells.set(k, (cells.get(k) || 0) + 1); }
  let best: [number, number] | null = null; let bestN = 0;
  for (const [k, n] of cells) if (n > bestN) { bestN = n; best = k.split(',').map(Number) as [number, number]; }
  if (!best) return null;
  let sx = 0, sy = 0, n = 0;
  for (let i = 0; i < p.length; i += 4) {
    if (use(i) && Math.abs(Math.floor(p[i] / C) - best[0]) <= 1 && Math.abs(Math.floor(p[i + 1] / C) - best[1]) <= 1) { sx += p[i]; sy += p[i + 1]; n++; }
  }
  return [sx / n, sy / n];
}

// Bounds of GeoJSON features (perimeters), for years or fires with no inspected buildings.
function bboxOf(features: any[]): BBox | null {
  let w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
  const walk = (c: any) => {
    if (typeof c?.[0] === 'number') { w = Math.min(w, c[0]); e = Math.max(e, c[0]); s = Math.min(s, c[1]); n = Math.max(n, c[1]); }
    else if (Array.isArray(c)) c.forEach(walk);
  };
  for (const f of features) walk(f?.geometry?.coordinates);
  return Number.isFinite(w) ? [w, s, e, n] : null;
}

type Props = {
  year: number;
  hasBuildings: boolean;                        // the 3D index has inspected buildings for this year
  perimeters?: any[];                           // the year's perimeters; the selected fire's flagged `_main`
  focus: Focus3D | null;                        // selected fire, or null for "All fires"
  fireCard?: ReactNode;                         // the same fire details card as the 2D map
  onPickPerimeter?: (props: any) => void;       // a tapped perimeter selects that fire
};

export default function History3D({ year, hasBuildings, perimeters = [], focus, fireCard, onPickPerimeter }: Props) {
  const boxRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const overlayRef = useRef<MapboxOverlay | null>(null);
  const pickPerimeterRef = useRef(onPickPerimeter);
  pickPerimeterRef.current = onPickPerimeter;
  const [data, setData] = useState<YearPoints | null>(null);
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const [attempt, setAttempt] = useState(0);
  const [noWebgl, setNoWebgl] = useState(false);
  const [pinned, setPinned] = useState<number | null>(null);   // tapped/clicked: stays until closed or empty map tapped
  const [hovered, setHovered] = useState<number | null>(null); // fine pointers only: a preview
  const [framing, setFraming] = useState<'close' | 'whole'>('whole');
  // Footprint files loaded for this year's fires (fire position -> file); `detailTick` re-renders when one lands.
  const detailRef = useRef(new Map<number, FireFile>());
  const [detailTick, setDetailTick] = useState(0);
  const [slowFire, setSlowFire] = useState<string | null>(null); // the picked fire's buildings still loading after 300 ms
  const inflightRef = useRef(new Map<number, AbortController>());
  const dataRef = useRef<YearPoints | null>(null);
  dataRef.current = data;

  const npts = data ? data.points.length / 4 : 0;
  // Each fire's first point index: point i of fire k is that fire file's structure i - offsets[k].
  const offsets = useMemo(() => {
    const o: number[] = []; let a = 0;
    for (const f of data?.fires || []) { o.push(a); a += f.n; }
    return o;
  }, [data]);
  const focusIdx = useMemo(() => (focus?.fireId && data ? data.fires.findIndex((f) => f.id === focus.fireId) : -1), [focus?.fireId, data]);
  const focusIdxRef = useRef(focusIdx);
  focusIdxRef.current = focusIdx;

  // Load footprint files for some of this year's fires (cached per fire; stale ones aborted by the caller).
  const ensureFires = (ks: number[], keep: number[] = []) => {
    const d = dataRef.current;
    if (!d) return;
    for (const [k, ctl] of inflightRef.current) if (!ks.includes(k) && !keep.includes(k)) { ctl.abort(); inflightRef.current.delete(k); }
    for (const k of ks) {
      if (detailRef.current.has(k) || inflightRef.current.has(k)) continue;
      const fire = d.fires[k];
      const cached = FIRE_CACHE.get(`${d.year}_${fire.id}`);
      if (cached) { detailRef.current.set(k, cached); setDetailTick((t) => t + 1); continue; }
      const ctl = new AbortController();
      inflightRef.current.set(k, ctl);
      const picked = k === focusIdxRef.current;
      const slow = picked ? window.setTimeout(() => setSlowFire(fire.name), 300) : 0;
      loadFireFile(d.year, fire.id, ctl.signal)
        .then((f) => { if (dataRef.current === d) { detailRef.current.set(k, f); setDetailTick((t) => t + 1); } })
        .catch(() => {})
        .finally(() => {
          if (inflightRef.current.get(k) === ctl) inflightRef.current.delete(k);
          if (picked) { window.clearTimeout(slow); setSlowFire(null); }
        });
    }
  };
  const ensureRef = useRef(ensureFires);
  ensureRef.current = ensureFires;

  // Zoomed in (12+): load footprints for the fires in view, plus the selected one.
  const loadInView = () => {
    const map = mapRef.current; const d = dataRef.current;
    if (!map || !d) return;
    const sel = focusIdxRef.current >= 0 ? [focusIdxRef.current] : [];
    if (map.getZoom() < DETAIL_ZOOM) { ensureRef.current(sel); return; }
    const b = map.getBounds();
    const ks = d.fires.map((f, k) => [f, k] as const)
      .filter(([f]) => f.bbox && f.bbox[0] <= b.getEast() && f.bbox[2] >= b.getWest() && f.bbox[1] <= b.getNorth() && f.bbox[3] >= b.getSouth())
      .map(([, k]) => k);
    ensureRef.current([...new Set([...sel, ...ks])]);
  };
  const loadInViewRef = useRef(loadInView);
  loadInViewRef.current = loadInView;

  // Footprints of the loaded fires (MultiPolygons become several rows) and their DINS points with no footprint.
  const { polygons, columns, roofs } = useMemo(() => {
    // Every building: its real footprint (or a typical 12 x 9 m house where DINS had no matched outline), its look
    // by type and damage, and a gable roof fitted to its long axis (2026-12-04: replaces boxes and cylinders).
    const polygons: { polygon: any; damage: string; s: number; wall: number[]; wallHeight: number }[] = [];
    const roofs: { pos: [number, number, number]; scale: [number, number, number]; yaw: number; color: number[]; s: number }[] = [];
    let unmatched = 0;
    for (const [k, file] of detailRef.current) {
      const off = offsets[k] ?? 0;
      for (const f of file.features) {
        const { damage, height = 4 } = f.properties; const s = off + f.properties.s;
        const category = file.structures?.[f.properties.s]?.category;
        const rings = f.geometry.type === 'Point' ? [[defaultHouse(f.geometry.coordinates[0], f.geometry.coordinates[1])]]
          : f.geometry.type === 'Polygon' ? [f.geometry.coordinates] : f.geometry.type === 'MultiPolygon' ? f.geometry.coordinates : [];
        if (f.geometry.type === 'Point') unmatched++;
        for (const poly of rings) {
          const fit = fitRoof(poly[0]);
          const look = buildingLook(damage, category, fit?.area ?? 100, fit?.width ?? 9, height, s);
          polygons.push({ polygon: poly, damage, s, wall: look.wall, wallHeight: look.wallHeight });
          if (fit && look.roof) roofs.push({ pos: [fit.center[0], fit.center[1], look.wallHeight], scale: [fit.length + 0.6, fit.width + 0.6, look.roofHeight], yaw: fit.yaw, color: look.roof, s });
        }
      }
    }
    return { polygons, columns: { length: unmatched }, roofs };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detailTick, offsets]);
  const mainRgb = useMemo(() => {
    const main = perimeters.filter((f) => f?.properties?._main);
    return main.length ? sizeRgb(Math.max(...main.map((f) => +f.properties.GIS_ACRES || 0))) : null;
  }, [perimeters]);
  // Dot draw order: least to most damaged, so from far out a cluster reads by its worst damage.
  const dotOrder = useMemo(() => {
    const p = data?.points || [];
    return Array.from({ length: npts }, (_, i) => i).sort((a, b) => p[b * 4 + 2] - p[a * 4 + 2]);
  }, [data, npts]);
  // Camera targets: the heaviest damage ("Worst damage") and the full extent ("Whole fire" / "All of California").
  const targets = useMemo(() => {
    const close = data && (focusIdx >= 0 || !focus) ? worstDamageCentre(data.points, focusIdx >= 0 ? focusIdx : null) : null;
    const whole = focus ? focus.bbox ?? (focusIdx >= 0 ? data!.fires[focusIdx].bbox : null) : CALIFORNIA;
    return { close, whole: whole ?? CALIFORNIA };
  }, [data, focus, focusIdx]);

  // The year's points: one light file per year (~0.1-0.2 MB gzip), cached for every visited year.
  useEffect(() => {
    let cancelled = false;
    setPinned(null); setHovered(null);
    for (const ctl of inflightRef.current.values()) ctl.abort();
    inflightRef.current.clear(); detailRef.current = new Map(); setDetailTick((t) => t + 1);
    if (!hasBuildings) { setData(emptyYear(year)); setStatus('ready'); return; }
    const cached = POINTS_CACHE.get(year);
    if (cached) { setData(cached); setStatus('ready'); return; }
    setStatus('loading');
    loadYearPoints(year)
      .then((d) => { if (!cancelled) { setData(d); setStatus('ready'); } })
      .catch(() => { if (!cancelled) setStatus('error'); });
    return () => { cancelled = true; };
  }, [year, hasBuildings, attempt]);

  // Map: created once, opening on all of California.
  useEffect(() => {
    if (!boxRef.current) return;
    let map: maplibregl.Map;
    try {
      map = new maplibregl.Map({
        container: boxRef.current,
        style: STYLE_URL,
        bounds: CALIFORNIA,
        fitBoundsOptions: { padding: 16 },
        pitch: STATE_PITCH,
        bearing: 0,
        maxPitch: 75,
        cooperativeGestures: COARSE,
        attributionControl: { compact: true, customAttribution: ATTRIBUTION },
      });
    } catch {
      setNoWebgl(true);
      return;
    }
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'top-right');
    // The basemap draws its own grey 3D buildings; hide them so only inspected buildings stand up.
    map.on('style.load', () => { if (map.getLayer('building-3d')) map.setLayoutProperty('building-3d', 'visibility', 'none'); });
    // Phones: start the credits collapsed behind their (i) button so they don't cover the map;
    // the same sources are written out under the map.
    if (boxRef.current.clientWidth < 640) map.once('load', () => boxRef.current?.querySelector('.maplibregl-ctrl-attrib')?.classList.remove('maplibregl-compact-show'));
    const overlay = new MapboxOverlay({
      interleaved: true, layers: [], pickingRadius: 2,
      onHover: HOVER ? (info: any) => setHovered(structureOf(info)) : undefined,
    });
    map.addControl(overlay);
    // Taps and clicks go through MapLibre's own click (it fires for touch taps too): a building pins its
    // card, a burned area selects that fire (same card as the 2D map), empty map closes the building card.
    map.on('click', (e) => {
      const info: any = overlay.pickObject({ x: e.point.x, y: e.point.y, radius: COARSE ? 10 : 2 });
      const s = structureOf(info);
      setPinned(s);
      if (s == null && String(info?.layer?.id ?? '').startsWith('fire-perimeters')) {
        const { _main, ...props } = info.object.properties || {};
        pickPerimeterRef.current?.(props);
      }
    });
    map.on('moveend', () => loadInViewRef.current());
    if (HOVER) map.getCanvas().addEventListener('mouseleave', () => setHovered(null));
    mapRef.current = map;
    overlayRef.current = overlay;
    return () => {
      for (const ctl of inflightRef.current.values()) ctl.abort();
      overlayRef.current = null; mapRef.current = null; map.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const frame = (mode: 'close' | 'whole') => {
    const map = mapRef.current;
    if (!map) return;
    if (mode === 'close' && targets.close) {
      map.easeTo({ center: targets.close, zoom: CLOSE_ZOOM, pitch: PITCH, bearing: 0, duration: ms(1200) });
      setFraming('close');
    } else {
      const [w, s, e, n] = targets.whole;
      const state = !focus;
      if (state) {
        map.fitBounds([[w, s], [e, n]], { padding: 16, pitch: STATE_PITCH, bearing: 0, duration: ms(600) });
      } else {
        const cam = map.cameraForBounds([[w, s], [e, n]], { padding: 48, maxZoom: 16 });
        if (cam) map.flyTo({ center: cam.center, zoom: cam.zoom, pitch: PITCH, bearing: 0, duration: ms(1600), curve: 1.42, essential: true });
      }
      setFraming('whole');
    }
  };
  // "All fires" (and every new year) = all of California; picking a fire flies to that whole fire and loads
  // its footprints. From there people pan and zoom freely; zooming in loads the footprints in view.
  useEffect(() => {
    if (!data || status !== 'ready') return;
    frame('whole');
    if (focusIdx >= 0) ensureFires([focusIdx]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, status, focus?.key, focusIdx]);

  useEffect(() => {
    const p = data?.points || [];
    const dmg = data?.damage || [];
    overlayRef.current?.setProps({
      layers: [
        new GeoJsonLayer({
          id: 'ca-border', data: caOutline as any, stroked: true, filled: false,
          getLineColor: [...BORDER, 230], lineWidthUnits: 'pixels', getLineWidth: 2, parameters: FLAT,
        }),
        // The year's burned areas: light fill + size-colored outline; the selected fire's perimeter emphasized.
        // Pickable: tapping one opens that fire's details.
        new GeoJsonLayer({
          id: 'fire-perimeters', data: { type: 'FeatureCollection', features: perimeters } as any, pickable: true,
          stroked: true, filled: true, lineWidthUnits: 'pixels', parameters: FLAT,
          getFillColor: (f: any) => [...sizeRgb(+f.properties.GIS_ACRES || 0), f.properties._main ? 46 : 22] as any,
          getLineColor: (f: any) => [...sizeRgb(+f.properties.GIS_ACRES || 0), f.properties._main ? 255 : 170] as any,
          getLineWidth: (f: any) => (f.properties._main ? 3.5 : 1.5),
          updateTriggers: { getFillColor: [perimeters], getLineColor: [perimeters], getLineWidth: [perimeters] },
        }),
        // Every inspected building as a dot (the light per-year payload), so damage shows from the state view;
        // up close the dots (3 m) sit under their extruded footprints.
        new ScatterplotLayer({
          id: 'damage-dots', data: dotOrder, pickable: true, parameters: FLAT,
          getPosition: (i: number) => [p[i * 4], p[i * 4 + 1]], getRadius: 3, radiusUnits: 'meters',
          radiusMinPixels: 2.5, radiusMaxPixels: 6, stroked: false,
          getFillColor: (i: number) => colorOf(dmg[p[i * 4 + 2]]),
        }),
        new PolygonLayer({
          id: 'damage-footprints', data: polygons, extruded: true, wireframe: false, pickable: true,
          getPolygon: (d: any) => d.polygon, getElevation: (d: any) => d.wallHeight,
          getFillColor: (d: any) => [...d.wall, 255] as [number, number, number, number], getLineColor: [255, 255, 255, 120],
          autoHighlight: HOVER, highlightColor: [0, 0, 0, 90],
          material: { ambient: 0.45, diffuse: 0.65, shininess: 8 },
        }),
        new SimpleMeshLayer({
          id: 'damage-roofs', data: roofs, mesh: ROOF_MESH as any, pickable: true,
          getPosition: (d: any) => d.pos, getScale: (d: any) => d.scale, getOrientation: (d: any) => [0, d.yaw, 0],
          getColor: (d: any) => [...d.color, 255] as [number, number, number, number], material: { ambient: 0.4, diffuse: 0.7, shininess: 4 },
          autoHighlight: HOVER, highlightColor: [0, 0, 0, 90],
        }),
      ],
    });
  }, [polygons, roofs, perimeters, data, dotOrder]);

  const rotate = (deg: number) => mapRef.current?.easeTo({ bearing: (mapRef.current.getBearing() + deg) % 360, duration: ms(300) });
  const tilt = () => { const m = mapRef.current; if (m) m.easeTo({ pitch: m.getPitch() > 20 ? 0 : PITCH, duration: ms(300) }); };
  const shown = pinned ?? hovered;
  // The picked building: damage + fire from the points; address and type once that fire's file has loaded.
  const s = useMemo(() => {
    if (shown == null || !data || shown >= npts) return null;
    const k = data.points[shown * 4 + 3];
    const full = detailRef.current.get(k)?.structures[shown - offsets[k]];
    return { damage: data.damage[data.points[shown * 4 + 2]], f: k, address: full?.address ?? null, type: full?.type ?? null, category: full?.category ?? null, loaded: !!full };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown, data, npts, offsets, detailTick]);
  const sFire = s ? data?.fires[s.f] : null;
  const isPinned = pinned != null;
  const fireCounts = focusIdx >= 0 ? data!.fires[focusIdx].counts : null;
  const yearTotal = DAMAGE.reduce((a, d) => a + (data?.counts[d.key] || 0), 0);

  return (
    <div className="history-3d" data-testid="history-3d" data-year={year} data-fires={data?.fires.length ?? 0}
      data-structures={npts} data-drawn={dotOrder.length} data-footprints={polygons.length} data-detail-fires={detailRef.current.size}
      data-columns={columns.length} data-framing={framing} data-focus={focus?.key ?? ''} data-perimeters={perimeters.length} data-status={status}>
      <style>{MAP_CSS}</style>
      <div className={`history-3d-main${fireCard ? ' has-card' : ''}`}>
        <div className="w-full h-96 rounded-lg overflow-hidden border relative">
          {/* Inline position: MapLibre's .maplibregl-map sets position: relative, which beat a class and collapsed the map to 0 px. */}
          <div ref={boxRef} style={{ position: 'absolute', inset: 0 }} role="region"
            aria-label={focus ? `3D map of the ${focus.name} Fire and other ${year} fires` : `3D map of buildings inspected after ${year} fires`} />
          <div className="absolute flex flex-col items-start gap-2" style={{ top: 10, left: 10, zIndex: 2 }}>
            <div className="flex gap-2">
              <button type="button" className={CTL} style={{ width: 44, height: 44 }} onClick={() => rotate(-45)} aria-label="Rotate left" title="Rotate left"><ArrowCounterClockwise size={20} aria-hidden="true" /></button>
              <button type="button" className={CTL} style={{ width: 44, height: 44 }} onClick={() => rotate(45)} aria-label="Rotate right" title="Rotate right"><ArrowClockwise size={20} aria-hidden="true" /></button>
              <button type="button" className={CTL} style={{ width: 44, height: 44 }} onClick={tilt} aria-label="Tilt or flatten the view" title="Tilt or flatten"><Angle size={20} aria-hidden="true" /></button>
            </div>
            {data && targets.close && (
              <button type="button" className={CTL} style={{ minHeight: 44, padding: '0 12px' }} onClick={() => frame(framing === 'close' ? 'whole' : 'close')}>
                {framing === 'close'
                  ? <><ArrowsOut size={18} aria-hidden="true" />{focus ? 'Whole fire' : 'All of California'}</>
                  : <><MagnifyingGlassPlus size={18} aria-hidden="true" />Worst damage</>}
              </button>
            )}
          </div>
          {slowFire && status === 'ready' && (
            <div className="absolute bg-white/95 border rounded-md shadow text-xs text-gray-800" role="status"
              style={{ top: 10, left: '50%', transform: 'translateX(-50%)', zIndex: 3, padding: '6px 10px', pointerEvents: 'none', whiteSpace: 'nowrap' }}>
              Loading {slowFire} Fire buildings…
            </div>
          )}
          {(status !== 'ready' || noWebgl) && (
            <div className="absolute inset-0 flex items-center justify-center text-sm text-gray-800" style={{ zIndex: 3, pointerEvents: 'none' }}>
              <div className="bg-white/95 border rounded-md shadow flex items-center gap-3" style={{ padding: '8px 12px', pointerEvents: 'auto' }} role="status">
                {noWebgl ? '3D view needs WebGL, which this browser has turned off.'
                  : status === 'loading' ? `Loading ${year} buildings…`
                  : <>Couldn't load {year}'s buildings.
                      <button type="button" className={CTL} style={{ minHeight: 44, padding: '0 12px' }} onClick={() => setAttempt((a) => a + 1)}>Try again</button></>}
              </div>
            </div>
          )}
          {s && (
            <div className="absolute bg-white border rounded-lg shadow-lg text-sm"
              role={isPinned ? 'status' : undefined} aria-hidden={isPinned ? undefined : true}
              style={{ left: 10, bottom: 28, zIndex: 3, padding: isPinned ? '10px 44px 10px 12px' : '10px 12px', maxWidth: 'min(300px, calc(100% - 20px))', pointerEvents: isPinned ? 'auto' : 'none' }}>
              {isPinned && (
                <button type="button" onClick={() => setPinned(null)} aria-label="Close building details" className={`absolute text-gray-700 rounded-md hover:bg-gray-100 cursor-pointer ${FOCUS}`}
                  style={{ top: 0, right: 0, width: 44, height: 44, display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }}>
                  <X size={16} aria-hidden="true" />
                </button>
              )}
              <div className="font-bold flex items-center gap-2">
                <span className="w-3 h-3 rounded-sm shrink-0" style={{ backgroundColor: `rgb(${(RGB[s.damage] || [156, 163, 175]).join(',')})` }} aria-hidden="true" />
                {DAMAGE.find((d) => d.key === s.damage)?.label || s.damage}
              </div>
              {s.address && <div>{s.address}</div>}
              {!s.loaded && <div className="text-xs text-gray-700">Zoom in for the address and the building's footprint.</div>}
              {(s.type || s.category) && <div className="text-xs text-gray-700">{[s.category, s.type].filter(Boolean).join(' · ')}</div>}
              <div className="text-xs text-gray-700" title="CAL FIRE does not publish inspection dates">
                Inspected after the {sFire?.name ? `${sFire.name} Fire` : 'fire'} of {fmtDate(sFire?.started ?? null) || year} (inspection date not published)
              </div>
            </div>
          )}
        </div>
        {fireCard && (
          <aside className="history-3d-card bg-white border rounded-lg p-4 text-sm space-y-3" aria-label="Fire details" data-testid="history-3d-fire-card">
            {fireCard}
          </aside>
        )}
      </div>

      <div className="mt-4 bg-gray-50 rounded-lg p-4 space-y-3">
        <p className="text-sm">Each building is shown in 3D, colored by how badly it was damaged, from CAL FIRE inspections.</p>
        {data && data.fires.length > 0 ? (
          <div>
            <h4 className="font-bold text-sm mb-2">Buildings inspected</h4>
            <table className="text-xs w-full" style={{ maxWidth: 420 }}>
              <thead>
                <tr className="text-left text-muted-foreground">
                  <th scope="col" className="font-medium" style={{ paddingBottom: 4 }}>Damage</th>
                  {fireCounts && <th scope="col" className="font-medium text-right">{focus!.name} Fire</th>}
                  <th scope="col" className="font-medium text-right">All {year} fires ({data.fires.length})</th>
                </tr>
              </thead>
              <tbody>
                {DAMAGE.map((d) => (
                  <tr key={d.key}>
                    <th scope="row" className="font-normal text-left" style={{ padding: '2px 0' }}>
                      <span className="inline-flex items-center gap-2">
                        <span className="w-3 h-3 rounded-sm shrink-0" style={{ backgroundColor: `rgb(${d.rgb.join(',')})` }} aria-hidden="true" />
                        {d.label}
                      </span>
                    </th>
                    {fireCounts && <td className="text-right font-bold" data-testid={`fire-count-${d.key}`}>{(fireCounts[d.key] || 0).toLocaleString()}</td>}
                    <td className="text-right font-bold" data-testid={`count-${d.key}`}>{(data.counts[d.key] || 0).toLocaleString()}</td>
                  </tr>
                ))}
                <tr className="border-t">
                  <th scope="row" className="font-normal text-left" style={{ paddingTop: 4 }}>Total</th>
                  {fireCounts && <td className="text-right font-bold">{DAMAGE.reduce((a, d) => a + (fireCounts[d.key] || 0), 0).toLocaleString()}</td>}
                  <td className="text-right font-bold" data-testid="count-total">{yearTotal.toLocaleString()}</td>
                </tr>
              </tbody>
            </table>
            {focus && !fireCounts && <p className="text-xs text-muted-foreground mt-2">CAL FIRE recorded no damaged buildings for the {focus.name} Fire, so only its burned area is shown.</p>}
            <p className="text-xs text-muted-foreground mt-2">Zoomed out, each inspected building is a dot in the same colors, so you can see where to zoom in; zoomed in, buildings stand up in 3D.</p>
          </div>
        ) : data ? (
          <p className="text-sm" data-testid="no-buildings">
            {year < 2013 ? 'CAL FIRE building inspections start in 2013, so this year shows burned areas only.' : `CAL FIRE has no building inspections for ${year} fires, so this year shows burned areas only.`}
          </p>
        ) : null}
        <div>
          <h4 className="font-bold text-sm mb-2">Map lines</h4>
          <ul className="grid grid-cols-2 gap-2 text-xs">
            {mainRgb && focus && (
              <li className="flex items-center gap-2 col-span-2">
                <span className="shrink-0" style={{ width: 20, height: 12, border: `3px solid rgb(${mainRgb.join(',')})`, background: `rgba(${mainRgb.join(',')},0.18)`, borderRadius: 2 }} aria-hidden="true" />
                <span>{focus.name} Fire burned area (thick outline)</span>
              </li>
            )}
            {SIZES.map((z) => (
              <li key={z.label} className="flex items-center gap-2">
                <span className="shrink-0" style={{ width: 20, height: 12, border: `1.5px solid rgb(${z.rgb.join(',')})`, background: `rgba(${z.rgb.join(',')},0.09)`, borderRadius: 2 }} aria-hidden="true" />
                <span>{focus ? 'Other ' : ''}{year} fires, {z.label}</span>
              </li>
            ))}
            <li className="flex items-center gap-2 col-span-2">
              <span className="shrink-0" style={{ width: 20, height: 0, borderTop: `2px solid rgb(${BORDER.join(',')})` }} aria-hidden="true" />
              <span>California border</span>
            </li>
          </ul>
        </div>
        <p className="text-xs text-muted-foreground">
          {COARSE ? 'Two fingers to move, tilt and rotate, or use the buttons. Tap a building for its details, or a burned area for that fire; tap empty map to close.'
            : 'Drag to move; right-drag to tilt and rotate, or use the buttons. Point at a building to preview it; click to keep its details open. Click a burned area for that fire.'}
          {' '}Short round columns are inspected buildings with no footprint on today's map (often because they were destroyed and cleared). Press Esc to go back.
        </p>
        <p className="text-xs text-muted-foreground">
          Sources: CAL FIRE Damage Inspection (DINS) · building footprints and heights from Overture Maps Foundation · fire perimeters from CAL FIRE FRAP and NIFC, as on the 2D map · basemap OpenFreeMap, © OpenMapTiles, © OpenStreetMap contributors.
        </p>
      </div>
    </div>
  );
}
