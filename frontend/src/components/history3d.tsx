// 3D view of one fire's damaged buildings (History page). Lazy-loaded so MapLibre and
// deck.gl's MapLibre bridge only download when someone opens it.
// Data: /api/history/footprints (Overture Maps footprints joined to CAL FIRE DINS).
import { useEffect, useMemo, useRef, useState } from 'react';
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import { MapboxOverlay } from '@deck.gl/mapbox';
import { ColumnLayer, PolygonLayer } from '@deck.gl/layers';
import { ArrowClockwise, ArrowCounterClockwise, Angle, X } from '@phosphor-icons/react';
import { apiFetch } from '../services/api';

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

const STYLE_URL = 'https://tiles.openfreemap.org/styles/liberty';
// The OpenFreeMap style supplies its own OpenFreeMap / OpenMapTiles / OpenStreetMap credit.
const ATTRIBUTION = 'Buildings: <a href="https://overturemaps.org" target="_blank" rel="noopener">Overture Maps</a> · Damage: CAL FIRE DINS';
const PITCH = 55;
const COARSE = typeof window !== 'undefined' && !!window.matchMedia?.('(pointer: coarse)').matches;
const REDUCED = typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
const fmtDate = (ms: number | null) => (ms ? new Date(ms).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' }) : null);

export default function History3D({ fire, start }: { fire: FootprintFire; start: { lat: number; lng: number; zoom: number } | null }) {
  const boxRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const overlayRef = useRef<MapboxOverlay | null>(null);
  const [data, setData] = useState<FireFile | null>(null);
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const [noWebgl, setNoWebgl] = useState(false);
  const [picked, setPicked] = useState<number | null>(null);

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

  useEffect(() => {
    let cancelled = false;
    setStatus('loading'); setData(null); setPicked(null);
    apiFetch(`/history/footprints?fire=${encodeURIComponent(fire.id)}&year=${fire.year}`)
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((d: FireFile) => { if (!cancelled) { setData(d); setStatus('ready'); } })
      .catch(() => { if (!cancelled) setStatus('error'); });
    return () => { cancelled = true; };
  }, [fire.id, fire.year]);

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
    const overlay = new MapboxOverlay({ interleaved: true, layers: [] });
    map.addControl(overlay);
    mapRef.current = map;
    overlayRef.current = overlay;
    return () => { overlayRef.current = null; mapRef.current = null; map.remove(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Frame the fire once its buildings arrive.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !data?.bbox) return;
    const [w, s, e, n] = data.bbox;
    map.fitBounds([[w, s], [e, n]], { padding: 32, pitch: PITCH, bearing: 0, duration: REDUCED ? 0 : 1200, maxZoom: 17 });
  }, [data]);

  useEffect(() => {
    const overlay = overlayRef.current;
    if (!overlay) return;
    const onPick = (info: any) => setPicked(info?.object ? info.object.s : null);
    overlay.setProps({
      layers: [
        new PolygonLayer({
          id: 'damage-footprints', data: polygons, extruded: true, wireframe: false, pickable: true,
          getPolygon: (d: any) => d.polygon, getElevation: (d: any) => d.height,
          getFillColor: (d: any) => colorOf(d.damage), getLineColor: [255, 255, 255, 120],
          autoHighlight: true, highlightColor: [0, 0, 0, 90],
          material: { ambient: 0.5, diffuse: 0.6, shininess: 16 },
          onHover: onPick, onClick: onPick,
        }),
        new ColumnLayer({
          id: 'damage-unmatched', data: columns, extruded: true, pickable: true, diskResolution: 12,
          radius: 4, getPosition: (d: any) => d.position, getElevation: 8,
          getFillColor: (d: any) => colorOf(d.damage),
          autoHighlight: true, highlightColor: [0, 0, 0, 90],
          onHover: onPick, onClick: onPick,
        }),
      ],
    });
  }, [polygons, columns]);

  const rotate = (deg: number) => mapRef.current?.easeTo({ bearing: (mapRef.current.getBearing() + deg) % 360, duration: REDUCED ? 0 : 400 });
  const tilt = () => { const m = mapRef.current; if (m) m.easeTo({ pitch: m.getPitch() > 20 ? 0 : PITCH, duration: REDUCED ? 0 : 400 }); };
  const s = picked != null ? data?.structures[picked] : null;
  const ctl = 'inline-flex items-center justify-center bg-white/95 border rounded-md shadow text-gray-800';

  return (
    <div data-testid="history-3d" data-structures={data?.structures.length ?? 0} data-drawn={drawn}
      data-footprints={polygons.length} data-columns={columns.length}>
      <div className="w-full h-96 rounded-lg overflow-hidden border relative">
        {/* Inline position: MapLibre's .maplibregl-map sets position: relative, which beat a class and collapsed the map to 0 px. */}
        <div ref={boxRef} style={{ position: 'absolute', inset: 0 }} role="region" aria-label={`3D map of buildings inspected after the ${fire.name} Fire`} />
        <div className="absolute flex gap-1" style={{ top: 10, left: 10, zIndex: 2 }}>
          <button type="button" className={ctl} style={{ width: 44, height: 44 }} onClick={() => rotate(-45)} aria-label="Rotate left" title="Rotate left"><ArrowCounterClockwise size={20} aria-hidden="true" /></button>
          <button type="button" className={ctl} style={{ width: 44, height: 44 }} onClick={() => rotate(45)} aria-label="Rotate right" title="Rotate right"><ArrowClockwise size={20} aria-hidden="true" /></button>
          <button type="button" className={ctl} style={{ width: 44, height: 44 }} onClick={tilt} aria-label="Tilt or flatten the view" title="Tilt / flatten"><Angle size={20} aria-hidden="true" /></button>
        </div>
        {(status !== 'ready' || noWebgl) && (
          <div className="absolute inset-0 flex items-center justify-center text-sm text-gray-800" style={{ zIndex: 3, pointerEvents: 'none' }}>
            <span className="bg-white/95 border rounded-md shadow" style={{ padding: '8px 12px' }} role="status">
              {noWebgl ? '3D view needs WebGL, which this browser has turned off.'
                : status === 'loading' ? 'Loading buildings…'
                : "Couldn't load this fire's buildings. Go back to the map and try again."}
            </span>
          </div>
        )}
        {s && (
          <div className="absolute bg-white border rounded-lg shadow-lg text-sm" role="status"
            style={{ left: 10, bottom: 28, zIndex: 3, padding: '10px 44px 10px 12px', maxWidth: 'min(300px, calc(100% - 20px))' }}>
            <button type="button" onClick={() => setPicked(null)} aria-label="Close building details" className="absolute text-gray-600"
              style={{ top: 0, right: 0, width: 44, height: 44, display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }}>
              <X size={16} aria-hidden="true" />
            </button>
            <div className="font-bold flex items-center gap-2">
              <span className="w-3 h-3 rounded-sm shrink-0" style={{ backgroundColor: `rgb(${(RGB[s.damage] || [156, 163, 175]).join(',')})` }} aria-hidden="true" />
              {DAMAGE.find((d) => d.key === s.damage)?.label || s.damage}
            </div>
            {s.address && <div>{s.address}</div>}
            {(s.type || s.category) && <div className="text-xs text-gray-700">{[s.category, s.type].filter(Boolean).join(' · ')}</div>}
            <div className="text-xs text-gray-700">
              Inspected after the fire that started {fmtDate(data?.started ?? null) || 'in ' + fire.year}
              <span className="block">(CAL FIRE does not publish the inspection date)</span>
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
        </div>
        <p className="text-xs text-muted-foreground">
          Drag to move; right-drag or two fingers to tilt and rotate, or use the buttons. Tap a building for its details. Short round columns are inspected buildings with no footprint on today's map (often because they were destroyed and cleared). Press Esc to go back.
        </p>
        <p className="text-xs text-muted-foreground">
          Sources: CAL FIRE Damage Inspection (DINS) · building footprints and heights from Overture Maps Foundation · basemap OpenFreeMap, © OpenMapTiles, © OpenStreetMap contributors.
        </p>
      </div>
    </div>
  );
}
