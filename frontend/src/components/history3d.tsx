// 3D view of a year's damaged buildings (History page). Lazy-loaded so MapLibre and
// deck.gl's MapLibre bridge only download when someone opens it.
// Data: /api/history/footprints/year (every fire of the year: Overture Maps footprints joined to CAL FIRE DINS).
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import { MapboxOverlay } from '@deck.gl/mapbox';
import { ColumnLayer, GeoJsonLayer, PolygonLayer, ScatterplotLayer } from '@deck.gl/layers';
import { ArrowClockwise, ArrowCounterClockwise, Angle, ArrowsOut, MagnifyingGlassPlus, X } from '@phosphor-icons/react';
import { apiFetch } from '../services/api';
// California outline dissolved from the risk maps' county file (scripts/build_california_outline.py).
import caOutline from '../Data/california-outline.json';

type BBox = [number, number, number, number];
export type FootprintFire = { id: string; year: number; name: string };
// The fire the page has selected: its 3D-index id (null when CAL FIRE inspected no buildings) and perimeter bounds.
export type Focus3D = { key: string; name: string; fireId: string | null; bbox: BBox | null };
type Structure = { damage: string; address: string | null; type: string | null; category: string | null; lon: number; lat: number; f: number };
type YearFire = { id: string; name: string; started: number | null; counts: Record<string, number>; bbox: BBox | null };
type YearFile = {
  year: number; fires: YearFire[]; counts: Record<string, number>; bbox: BBox | null; structures: Structure[];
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

// A year's file is up to ~2 MB gzip / ~30k buildings; keep the last two years in memory so flipping back is instant.
const YEAR_CACHE = new Map<number, YearFile>();
const remember = (y: number, d: YearFile) => {
  YEAR_CACHE.delete(y); YEAR_CACHE.set(y, d);
  while (YEAR_CACHE.size > 2) YEAR_CACHE.delete(YEAR_CACHE.keys().next().value as number);
};
const emptyYear = (year: number): YearFile => ({ year, fires: [], counts: {}, bbox: null, structures: [], features: [] });

// Index into `structures` of whatever was picked: dot data are the indices; footprints and columns carry `s`.
const structureOf = (info: any): number | null =>
  info?.object == null ? null : info.layer?.id === 'damage-dots' ? info.object : info.object.s ?? null;

// Centre of the heaviest damage: the ~400 m cell (plus its neighbours) with the most damaged buildings.
function worstDamageCentre(structures: Structure[]): [number, number] | null {
  const C = 0.004;
  const cells = new Map<string, number>();
  const damaged = structures.filter((s) => s.damage !== 'No Damage');
  const key = (x: number, y: number) => `${x},${y}`;
  for (const s of damaged) { const k = key(Math.floor(s.lon / C), Math.floor(s.lat / C)); cells.set(k, (cells.get(k) || 0) + 1); }
  let best: [number, number] | null = null; let bestN = 0;
  for (const [k, n] of cells) if (n > bestN) { bestN = n; best = k.split(',').map(Number) as [number, number]; }
  if (!best) return null;
  let sx = 0, sy = 0, n = 0;
  for (const s of damaged) {
    if (Math.abs(Math.floor(s.lon / C) - best[0]) <= 1 && Math.abs(Math.floor(s.lat / C) - best[1]) <= 1) { sx += s.lon; sy += s.lat; n++; }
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
  start: { lat: number; lng: number; zoom: number } | null;
  perimeters?: any[];                           // the year's perimeters; the selected fire's flagged `_main`
  focus: Focus3D | null;                        // selected fire, or null for "All fires"
  fireCard?: ReactNode;                         // the same fire details card as the 2D map
  onPickPerimeter?: (props: any) => void;       // a tapped perimeter selects that fire
};

export default function History3D({ year, hasBuildings, start, perimeters = [], focus, fireCard, onPickPerimeter }: Props) {
  const boxRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const overlayRef = useRef<MapboxOverlay | null>(null);
  const pickPerimeterRef = useRef(onPickPerimeter);
  pickPerimeterRef.current = onPickPerimeter;
  const [data, setData] = useState<YearFile | null>(null);
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const [attempt, setAttempt] = useState(0);
  const [noWebgl, setNoWebgl] = useState(false);
  const [pinned, setPinned] = useState<number | null>(null);   // tapped/clicked: stays until closed or empty map tapped
  const [hovered, setHovered] = useState<number | null>(null); // fine pointers only: a preview
  const [framing, setFraming] = useState<'close' | 'whole'>('whole');

  // Footprints split per polygon (MultiPolygons become several rows) and the leftover DINS points.
  const { polygons, columns, drawn } = useMemo(() => {
    const polygons: { polygon: any; damage: string; height: number; s: number }[] = [];
    const columns: { position: [number, number]; damage: string; s: number }[] = [];
    const drawn = new Set<number>();
    for (const f of data?.features || []) {
      const { damage, height = 4, s } = f.properties;
      drawn.add(s);
      if (f.geometry.type === 'Point') columns.push({ position: f.geometry.coordinates, damage, s });
      else if (f.geometry.type === 'Polygon') polygons.push({ polygon: f.geometry.coordinates, damage, height, s });
      else if (f.geometry.type === 'MultiPolygon') for (const p of f.geometry.coordinates) polygons.push({ polygon: p, damage, height, s });
    }
    return { polygons, columns, drawn: drawn.size };
  }, [data]);
  const mainRgb = useMemo(() => {
    const main = perimeters.filter((f) => f?.properties?._main);
    return main.length ? sizeRgb(Math.max(...main.map((f) => +f.properties.GIS_ACRES || 0))) : null;
  }, [perimeters]);
  // Dot draw order: least to most damaged, so from far out a cluster reads by its worst damage.
  const dotOrder = useMemo(() => {
    const rank = Object.fromEntries(DAMAGE.map((d, i) => [d.key, DAMAGE.length - i]));
    return (data?.structures || []).map((_, i) => i).sort((a, b) => (rank[data!.structures[a].damage] || 0) - (rank[data!.structures[b].damage] || 0));
  }, [data]);
  const focusIdx = useMemo(() => (focus?.fireId && data ? data.fires.findIndex((f) => f.id === focus.fireId) : -1), [focus?.fireId, data]);
  // Camera targets: the heaviest damage ("Worst damage") and the full extent ("Whole fire" / "All fires").
  const targets = useMemo(() => {
    const structures = data?.structures || [];
    const mine = focusIdx >= 0 ? structures.filter((s) => s.f === focusIdx) : focus ? [] : structures;
    const whole = focus
      ? focus.bbox ?? (focusIdx >= 0 ? data!.fires[focusIdx].bbox : null)
      : data?.bbox ?? bboxOf(perimeters);
    return { close: worstDamageCentre(mine), whole: whole ?? CALIFORNIA };
  }, [data, focus, focusIdx, perimeters]);

  // The year's buildings: one merged file per year; changing the Year reloads it.
  useEffect(() => {
    let cancelled = false;
    setPinned(null); setHovered(null);
    if (!hasBuildings) { setData(emptyYear(year)); setStatus('ready'); return; }
    const cached = YEAR_CACHE.get(year);
    if (cached) { setData(cached); setStatus('ready'); return; }
    setStatus('loading');
    apiFetch(`/history/footprints/year?year=${year}`)
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((d: YearFile) => { if (!cancelled) { remember(year, d); setData(d); setStatus('ready'); } })
      .catch(() => { if (!cancelled) setStatus('error'); });
    return () => { cancelled = true; };
  }, [year, hasBuildings, attempt]);

  // Map: created once. Opens where the Google map was (MapLibre zoom = Google zoom - 1), tilted.
  useEffect(() => {
    if (!boxRef.current) return;
    let map: maplibregl.Map;
    try {
      map = new maplibregl.Map({
        container: boxRef.current,
        style: STYLE_URL,
        center: start ? [start.lng, start.lat] : [-119.8, 36.7],
        zoom: start ? Math.max(0, start.zoom - 1) : 5,
        pitch: PITCH,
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
    if (HOVER) map.getCanvas().addEventListener('mouseleave', () => setHovered(null));
    mapRef.current = map;
    overlayRef.current = overlay;
    return () => { overlayRef.current = null; mapRef.current = null; map.remove(); };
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
      map.fitBounds([[w, s], [e, n]], { padding: 32, pitch: PITCH, bearing: 0, duration: ms(1200), maxZoom: 15 });
      setFraming('whole');
    }
  };
  // New year, or a fire picked from the list or the map: fly there. Fires with buildings open on their heaviest
  // damage (buildings large enough to read as 3D and to tap); fires without open on their burned area.
  useEffect(() => {
    if (!data || status !== 'ready') return;
    frame(targets.close ? 'close' : 'whole');
    // Years without buildings frame on their perimeters, which can arrive after the (empty) building data.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, status, focus?.key, data?.fires.length ? null : perimeters]);

  useEffect(() => {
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
        // Every inspected building as a dot, so damage clusters show from far out; up close the
        // dots (3 m) sit under their extruded footprints.
        new ScatterplotLayer({
          id: 'damage-dots', data: dotOrder, pickable: true, parameters: FLAT,
          getPosition: (i: number) => [data!.structures[i].lon, data!.structures[i].lat], getRadius: 3, radiusUnits: 'meters',
          radiusMinPixels: 2.5, radiusMaxPixels: 6, stroked: false,
          getFillColor: (i: number) => colorOf(data!.structures[i].damage),
        }),
        new PolygonLayer({
          id: 'damage-footprints', data: polygons, extruded: true, wireframe: false, pickable: true,
          getPolygon: (d: any) => d.polygon, getElevation: (d: any) => d.height,
          getFillColor: (d: any) => colorOf(d.damage), getLineColor: [255, 255, 255, 120],
          autoHighlight: HOVER, highlightColor: [0, 0, 0, 90],
          material: { ambient: 0.5, diffuse: 0.6, shininess: 16 },
        }),
        new ColumnLayer({
          id: 'damage-unmatched', data: columns, extruded: true, pickable: true, diskResolution: 12,
          radius: 5, getPosition: (d: any) => d.position, getElevation: 8,
          getFillColor: (d: any) => colorOf(d.damage),
          autoHighlight: HOVER, highlightColor: [0, 0, 0, 90],
        }),
      ],
    });
  }, [polygons, columns, perimeters, data, dotOrder]);

  const rotate = (deg: number) => mapRef.current?.easeTo({ bearing: (mapRef.current.getBearing() + deg) % 360, duration: ms(300) });
  const tilt = () => { const m = mapRef.current; if (m) m.easeTo({ pitch: m.getPitch() > 20 ? 0 : PITCH, duration: ms(300) }); };
  const shown = pinned ?? hovered;
  const s = shown != null ? data?.structures[shown] : null;
  const sFire = s ? data?.fires[s.f] : null;
  const isPinned = pinned != null;
  const fireCounts = focusIdx >= 0 ? data!.fires[focusIdx].counts : null;
  const yearTotal = DAMAGE.reduce((a, d) => a + (data?.counts[d.key] || 0), 0);

  return (
    <div className="history-3d" data-testid="history-3d" data-year={year} data-fires={data?.fires.length ?? 0}
      data-structures={data?.structures.length ?? 0} data-drawn={drawn} data-footprints={polygons.length}
      data-columns={columns.length} data-framing={framing} data-focus={focus?.key ?? ''} data-perimeters={perimeters.length}>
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
                  ? <><ArrowsOut size={18} aria-hidden="true" />{focus ? 'Whole fire' : 'All fires'}</>
                  : <><MagnifyingGlassPlus size={18} aria-hidden="true" />Worst damage</>}
              </button>
            )}
          </div>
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
            <p className="text-xs text-muted-foreground mt-2">Zoomed out, each inspected building is a dot in the same colors, so you can see where to zoom in.</p>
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
