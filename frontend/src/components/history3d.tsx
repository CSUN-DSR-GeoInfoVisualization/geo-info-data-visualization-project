// 3D view of one fire's damaged buildings (History page). Lazy-loaded so MapLibre and
// deck.gl's MapLibre bridge only download when someone opens it.
// Data: /api/history/footprints (Overture Maps footprints joined to CAL FIRE DINS).
import { useEffect, useMemo, useRef, useState } from 'react';
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import { MapboxOverlay } from '@deck.gl/mapbox';
import { ColumnLayer, GeoJsonLayer, PolygonLayer, ScatterplotLayer } from '@deck.gl/layers';
import { ArrowClockwise, ArrowCounterClockwise, Angle, ArrowsOut, MagnifyingGlassPlus, X } from '@phosphor-icons/react';
import { apiFetch } from '../services/api';
// California outline dissolved from the risk maps' county file (scripts/build_california_outline.py).
import caOutline from '../Data/california-outline.json';

export type FootprintFire = { id: string; year: number; name: string };
type Structure = { damage: string; address: string | null; type: string | null; category: string | null; lon: number; lat: number };
type FireFile = {
  fire: string; year: number; started: number | null; bbox: [number, number, number, number];
  counts: Record<string, number>; structures: Structure[];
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
const MAP_CSS = `.history-3d .maplibregl-ctrl-group button { width: 44px; height: 44px; }`;
const FOCUS ='focus-visible:ring-[3px] focus-visible:ring-ring/50 outline-none';
const CTL = `inline-flex items-center justify-center gap-2 bg-white/95 border rounded-md shadow text-gray-800 text-sm font-medium hover:bg-gray-100 active:bg-gray-200 cursor-pointer ${FOCUS}`;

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

export default function History3D({ fire, start, perimeters = [] }: { fire: FootprintFire; start: { lat: number; lng: number; zoom: number } | null; perimeters?: any[] }) {
  const boxRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const overlayRef = useRef<MapboxOverlay | null>(null);
  const [data, setData] = useState<FireFile | null>(null);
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
  const worst = useMemo(() => (data ? worstDamageCentre(data.structures) : null), [data]);

  useEffect(() => {
    let cancelled = false;
    setStatus('loading'); setData(null); setPinned(null); setHovered(null);
    apiFetch(`/history/footprints?fire=${encodeURIComponent(fire.id)}&year=${fire.year}`)
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((d: FireFile) => { if (!cancelled) { setData(d); setStatus('ready'); } })
      .catch(() => { if (!cancelled) setStatus('error'); });
    return () => { cancelled = true; };
  }, [fire.id, fire.year, attempt]);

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
    // Taps and clicks go through MapLibre's own click (it fires for touch taps too), so a tap on a
    // building pins its card and a tap on empty map closes it. Fingers get a wider hit area.
    map.on('click', (e) => {
      const info = overlay.pickObject({ x: e.point.x, y: e.point.y, radius: COARSE ? 10 : 2 });
      setPinned(structureOf(info));
    });
    if (HOVER) map.getCanvas().addEventListener('mouseleave', () => setHovered(null));
    mapRef.current = map;
    overlayRef.current = overlay;
    return () => { overlayRef.current = null; mapRef.current = null; map.remove(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Opens on the heaviest damage (buildings large enough to read as 3D and to tap); "Whole fire" frames the fire.
  const frame = (mode: 'close' | 'whole') => {
    const map = mapRef.current;
    if (!map || !data) return;
    if (mode === 'close' && worst) {
      map.easeTo({ center: worst, zoom: CLOSE_ZOOM, pitch: PITCH, bearing: 0, duration: ms(1200) });
    } else {
      const [w, s, e, n] = data.bbox;
      map.fitBounds([[w, s], [e, n]], { padding: 32, pitch: PITCH, bearing: 0, duration: ms(1200), maxZoom: 17 });
    }
    setFraming(mode);
  };
  useEffect(() => {
    if (!data) return;
    // 2026-12-01 owner: "3D view still isn't working" — the whole-fire view on desktop looked flat (houses ~1 px),
    // so every screen now opens on the heaviest damage, where buildings visibly stand up; "Whole fire" is one tap away.
    frame(worst ? 'close' : 'whole');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  useEffect(() => {
    overlayRef.current?.setProps({
      layers: [
        new GeoJsonLayer({
          id: 'ca-border', data: caOutline as any, stroked: true, filled: false,
          getLineColor: [...BORDER, 230], lineWidthUnits: 'pixels', getLineWidth: 2, parameters: FLAT,
        }),
        // The year's burned areas: light fill + size-colored outline; this fire's own perimeter emphasized.
        new GeoJsonLayer({
          id: 'fire-perimeters', data: { type: 'FeatureCollection', features: perimeters } as any,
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
  const isPinned = pinned != null;

  return (
    <div className="history-3d" data-testid="history-3d" data-structures={data?.structures.length ?? 0} data-drawn={drawn}
      data-footprints={polygons.length} data-columns={columns.length} data-framing={framing}>
      <style>{MAP_CSS}</style>
      <div className="w-full h-96 rounded-lg overflow-hidden border relative">
        {/* Inline position: MapLibre's .maplibregl-map sets position: relative, which beat a class and collapsed the map to 0 px. */}
        <div ref={boxRef} style={{ position: 'absolute', inset: 0 }} role="region" aria-label={`3D map of buildings inspected after the ${fire.name} Fire`} />
        <div className="absolute flex flex-col items-start gap-2" style={{ top: 10, left: 10, zIndex: 2 }}>
          <div className="flex gap-2">
            <button type="button" className={CTL} style={{ width: 44, height: 44 }} onClick={() => rotate(-45)} aria-label="Rotate left" title="Rotate left"><ArrowCounterClockwise size={20} aria-hidden="true" /></button>
            <button type="button" className={CTL} style={{ width: 44, height: 44 }} onClick={() => rotate(45)} aria-label="Rotate right" title="Rotate right"><ArrowClockwise size={20} aria-hidden="true" /></button>
            <button type="button" className={CTL} style={{ width: 44, height: 44 }} onClick={tilt} aria-label="Tilt or flatten the view" title="Tilt or flatten"><Angle size={20} aria-hidden="true" /></button>
          </div>
          {data && worst && (
            <button type="button" className={CTL} style={{ minHeight: 44, padding: '0 12px' }} onClick={() => frame(framing === 'close' ? 'whole' : 'close')}>
              {framing === 'close'
                ? <><ArrowsOut size={18} aria-hidden="true" />Whole fire</>
                : <><MagnifyingGlassPlus size={18} aria-hidden="true" />Worst damage</>}
            </button>
          )}
        </div>
        {(status !== 'ready' || noWebgl) && (
          <div className="absolute inset-0 flex items-center justify-center text-sm text-gray-800" style={{ zIndex: 3, pointerEvents: 'none' }}>
            <div className="bg-white/95 border rounded-md shadow flex items-center gap-3" style={{ padding: '8px 12px', pointerEvents: 'auto' }} role="status">
              {noWebgl ? '3D view needs WebGL, which this browser has turned off.'
                : status === 'loading' ? 'Loading buildings…'
                : <>Couldn't load this fire's buildings.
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
              Inspected after the fire of {fmtDate(data?.started ?? null) || fire.year} (inspection date not published)
            </div>
          </div>
        )}
      </div>

      <div className="mt-4 bg-gray-50 rounded-lg p-4 space-y-3">
        <p className="text-sm">Each building is shown in 3D, colored by how badly it was damaged, from CAL FIRE inspections.</p>
        <div>
          <h4 className="font-bold text-sm mb-2">{fire.name} Fire ({fire.year}): buildings inspected</h4>
          <ul className="grid grid-cols-2 gap-2 text-xs">
            {DAMAGE.map((d) => (
              <li key={d.key} className="flex items-center gap-2">
                <span className="w-3 h-3 rounded-sm shrink-0" style={{ backgroundColor: `rgb(${d.rgb.join(',')})` }} aria-hidden="true" />
                <span>{d.label}: <strong data-testid={`count-${d.key}`}>{data ? (data.counts[d.key] || 0).toLocaleString() : '…'}</strong></span>
              </li>
            ))}
          </ul>
          <p className="text-xs text-muted-foreground mt-2">Zoomed out, each inspected building is a dot in the same colors, so you can see where to zoom in.</p>
        </div>
        <div>
          <h4 className="font-bold text-sm mb-2">Map lines</h4>
          <ul className="grid grid-cols-2 gap-2 text-xs">
            {mainRgb && (
              <li className="flex items-center gap-2 col-span-2">
                <span className="shrink-0" style={{ width: 20, height: 12, border: `3px solid rgb(${mainRgb.join(',')})`, background: `rgba(${mainRgb.join(',')},0.18)`, borderRadius: 2 }} aria-hidden="true" />
                <span>{fire.name} Fire burned area (thick outline)</span>
              </li>
            )}
            {SIZES.map((z) => (
              <li key={z.label} className="flex items-center gap-2">
                <span className="shrink-0" style={{ width: 20, height: 12, border: `1.5px solid rgb(${z.rgb.join(',')})`, background: `rgba(${z.rgb.join(',')},0.09)`, borderRadius: 2 }} aria-hidden="true" />
                <span>Other {fire.year} fires, {z.label}</span>
              </li>
            ))}
            <li className="flex items-center gap-2 col-span-2">
              <span className="shrink-0" style={{ width: 20, height: 0, borderTop: `2px solid rgb(${BORDER.join(',')})` }} aria-hidden="true" />
              <span>California border</span>
            </li>
          </ul>
        </div>
        <p className="text-xs text-muted-foreground">
          {COARSE ? 'Two fingers to move, tilt and rotate, or use the buttons. Tap a building for its details; tap empty map to close them.'
            : 'Drag to move; right-drag to tilt and rotate, or use the buttons. Point at a building to preview it; click to keep its details open.'}
          {' '}Short round columns are inspected buildings with no footprint on today's map (often because they were destroyed and cleared). Press Esc to go back.
        </p>
        <p className="text-xs text-muted-foreground">
          Sources: CAL FIRE Damage Inspection (DINS) · building footprints and heights from Overture Maps Foundation · fire perimeters from CAL FIRE FRAP and NIFC, as on the 2D map · basemap OpenFreeMap, © OpenMapTiles, © OpenStreetMap contributors.
        </p>
      </div>
    </div>
  );
}
