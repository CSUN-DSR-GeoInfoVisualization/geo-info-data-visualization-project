// Firefighter operations view for the Risk Map: layer toggles, 12-hour timeline, wind arrows,
// Hot-Dry-Windy heat surface and downwind spread cones (guidance only). Layers are handed to
// FirePerimetersOverlay so they share its single deck overlay (zones < heat < fires < spread < wind).
import { useEffect, useMemo, useState, type ElementType } from 'react';
import { MapTrifold, Fire, Wind, ThermometerHot, NavigationArrow, Play, Pause, CaretDown, Check, X, WarningCircle } from '@phosphor-icons/react';
import { IconLayer, SolidPolygonLayer } from '@deck.gl/layers';
import type { Layer } from '@deck.gl/core';
import {
  type OpsForecast, loadOpsForecast, hdw, hdwClass, HDW_CLASSES, gustClass, GUST_CLASSES, compass, downwind,
  hourLabel, nearestCell, spreadCone, cellSquare, SOURCE_LINE, HOURS,
} from '../lib/opsWeather';

export type OpsToggles = { zones: boolean; fires: boolean; wind: boolean; heat: boolean; spread: boolean };
export type OpsPick =
  | { kind: 'cell'; i: number; area?: boolean } // area: from the heat surface, which covers all of CA
  | { kind: 'cone'; name: string; i: number };

export const SPREAD_NOTE = 'Likely spread direction: guidance only, not an official fire-behavior prediction';

export function useOpsForecast(enabled: boolean) {
  const [f, setF] = useState<OpsForecast | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!enabled || f) return;
    let off = false;
    setErr(null);
    loadOpsForecast().then((d) => { if (!off) setF(d); }, (e) => { if (!off) setErr(String(e?.message || e)); });
    return () => { off = true; };
  }, [enabled, attempt]); // eslint-disable-line react-hooks/exhaustive-deps
  return { f, err, loading: enabled && !f && !err, retry: () => setAttempt((a) => a + 1) };
}

// Arrow pointing north; IconLayer rotates it (mask: true lets getColor tint it).
const ARROW = {
  url: 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64"><path d="M32 4 L50 30 L37 30 L37 60 L27 60 L27 30 L14 30 Z" fill="white"/></svg>'),
  width: 64, height: 64, mask: true,
};

const fireCenter = (feature: any): { lon: number; lat: number; rKm: number } | null => {
  const g = feature?.geometry;
  const polys = g?.type === 'Polygon' ? [g.coordinates] : g?.type === 'MultiPolygon' ? g.coordinates : [];
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (const p of polys) for (const [x, y] of p[0] ?? []) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
  if (!isFinite(x0)) return null;
  const lat = (y0 + y1) / 2;
  const rKm = Math.max(1, (Math.max((x1 - x0) * 111.32 * Math.cos((lat * Math.PI) / 180), (y1 - y0) * 110.57)) / 2);
  return { lon: (x0 + x1) / 2, lat, rKm };
};

export function useOpsLayers(f: OpsForecast | null, hour: number, perimeters: any, show: OpsToggles, onPick: (p: OpsPick) => void) {
  const idx = useMemo(() => (f ? f.cells.map((_, i) => i) : []), [f]);
  const squares = useMemo(() => (f ? f.cells.map((c) => cellSquare(c)) : []), [f]);
  const fires = useMemo(() => (perimeters?.features ?? []).map((ft: any) => ({
    name: ft.properties?.poly_IncidentName || ft.properties?.attr_IncidentName || 'Fire', c: fireCenter(ft),
  })).filter((x: any) => x.c), [perimeters]);

  const cones = useMemo(() => {
    if (!f) return [];
    return fires.flatMap((fire: any) => {
      const i = nearestCell(f.cells, fire.c.lon, fire.c.lat);
      if (i < 0) return [];
      const h = hdw(f.vpd[i][hour], f.wind[i][hour]);
      const bearing = downwind(f.dir[i][hour]);
      return [{ name: fire.name, i, lon: fire.c.lon, lat: fire.c.lat, bearing, polygon: spreadCone(fire.c.lon, fire.c.lat, fire.c.rKm, bearing, h) }];
    });
  }, [f, fires, hour]);

  return useMemo(() => {
    if (!f) return { below: [] as Layer[], above: [] as Layer[] };
    const heat = new SolidPolygonLayer<number>({
      id: 'ops-heat', data: idx, visible: show.heat, pickable: true,
      getPolygon: (i) => squares[i],
      getFillColor: (i) => {
        const c = hdwClass(hdw(f.vpd[i][hour], f.wind[i][hour]));
        return [...c.rgb, c.min === 0 ? 0 : 120] as [number, number, number, number]; // Low stays unshaded
      },
      updateTriggers: { getFillColor: hour },
      onClick: (info) => { if (info.index >= 0) onPick({ kind: 'cell', i: info.index, area: true }); return info.index >= 0; },
    });
    const pickCone = (info: any) => { if (info.object) onPick({ kind: 'cone', name: info.object.name, i: info.object.i }); return !!info.object; };
    const spread = new SolidPolygonLayer<any>({
      id: 'ops-spread', data: cones, visible: show.spread, pickable: true,
      getPolygon: (d) => d.polygon, getFillColor: [124, 58, 237, 90], onClick: pickCone,
    });
    // Fixed-size direction marker: the cone is only a few pixels wide at state zoom.
    const spreadArrow = new IconLayer<any>({
      id: 'ops-spread-arrow', data: cones, visible: show.spread, pickable: true, getIcon: () => ARROW, sizeUnits: 'pixels',
      getPosition: (d) => [d.lon, d.lat], getSize: 30, getAngle: (d) => -d.bearing, getColor: [124, 58, 237, 255], onClick: pickCone,
    });
    const size = (i: number) => Math.min(14 + f.wind[i][hour] * 0.9, 52);
    const angle = (i: number) => -downwind(f.dir[i][hour]);
    const halo = new IconLayer<number>({
      id: 'ops-wind-halo', data: idx, visible: show.wind, getIcon: () => ARROW, sizeUnits: 'pixels',
      getPosition: (i) => [f.cells[i].lon, f.cells[i].lat], getSize: (i) => size(i) + 5, getAngle: angle,
      getColor: [17, 24, 39, 200], updateTriggers: { getSize: hour, getAngle: hour },
    });
    const arrows = new IconLayer<number>({
      id: 'ops-wind', data: idx, visible: show.wind, pickable: true, getIcon: () => ARROW, sizeUnits: 'pixels',
      getPosition: (i) => [f.cells[i].lon, f.cells[i].lat], getSize: size, getAngle: angle,
      getColor: (i) => [...gustClass(f.gust[i][hour]).rgb, 255] as [number, number, number, number],
      updateTriggers: { getSize: hour, getAngle: hour, getColor: hour },
      onClick: (info) => { if (info.index >= 0) onPick({ kind: 'cell', i: info.index }); return info.index >= 0; },
    });
    return { below: [heat] as Layer[], above: [spread, halo, arrows, spreadArrow] as Layer[] };
  }, [f, idx, squares, cones, hour, show.heat, show.spread, show.wind, onPick]);
}

const pt = (ms: number) => new Date(ms).toLocaleTimeString('en-US', { timeZone: 'America/Los_Angeles', hour: '2-digit', minute: '2-digit', hour12: false });

export function OpsPickCard({ pick, f, hour, onClose }: { pick: OpsPick; f: OpsForecast; hour: number; onClose: () => void }) {
  const i = pick.i;
  const h = hdw(f.vpd[i][hour], f.wind[i][hour]);
  const rows: [string, string][] = [
    ['Wind', `${Math.round(f.wind[i][hour])} mph from ${compass(f.dir[i][hour])} (${Math.round(f.dir[i][hour])}°)`],
    ['Gusts', `${Math.round(f.gust[i][hour])} mph (${gustClass(f.gust[i][hour]).label})`],
    ['Temperature', `${Math.round(f.temp[i][hour])}°F`],
    ['Humidity', `${Math.round(f.rh[i][hour])}%`],
    ['Heat & dryness', `${hdwClass(h).label} (HDW ${Math.round(h)})`],
    ['Time', hourLabel(f.times, hour)],
  ];
  return (
    // Below the map, not over it: one tap also opens the zone popup, and a phone map is small.
    <section aria-live="polite" aria-label={pick.kind === 'cone' ? `${pick.name} spread outlook` : 'Forecast at this point'}
      className="relative mt-3 rounded-lg border bg-background p-3 pr-11 text-sm">
      <button onClick={onClose} aria-label="Close forecast details" className="absolute right-0 top-0 grid h-11 w-11 place-items-center text-muted-foreground">
        <X size={16} weight="duotone" aria-hidden="true" />
      </button>
      <div className="mb-1 text-sm font-semibold">{pick.kind === 'cone' ? pick.name : 'Forecast here'}</div>
      {pick.kind === 'cone' && (
        <p className="mb-2">{SPREAD_NOTE}. Pointing toward {compass(downwind(f.dir[i][hour]))}.</p>
      )}
      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-3">
        {rows.map(([k, v]) => (<div key={k}><dt className="text-xs text-muted-foreground">{k}</dt><dd className="tabular-nums">{v}</dd></div>))}
      </dl>
    </section>
  );
}

const LAYER_DEFS: { key: keyof OpsToggles; label: string; Icon: ElementType }[] = [
  { key: 'zones', label: 'Risk zones', Icon: MapTrifold },
  { key: 'fires', label: 'Active fires', Icon: Fire },
  { key: 'wind', label: 'Wind & gusts', Icon: Wind },
  { key: 'heat', label: 'Heat & dryness', Icon: ThermometerHot },
  { key: 'spread', label: 'Spread outlook', Icon: NavigationArrow },
];

const swatch = (rgb: readonly number[], extra = '') => (
  <span aria-hidden="true" className={`inline-block h-3 w-4 shrink-0 rounded-sm border border-gray-400 ${extra}`} style={{ background: `rgb(${rgb.join(',')})` }} />
);

export function OpsPanel({ show, setShow, hour, setHour, forecast }: {
  show: OpsToggles; setShow: (s: OpsToggles) => void; hour: number; setHour: (h: number) => void;
  forecast: ReturnType<typeof useOpsForecast>;
}) {
  const [open, setOpen] = useState(() => typeof window === 'undefined' || window.matchMedia('(min-width: 640px)').matches);
  const [playing, setPlaying] = useState(false);
  const { f, err, loading, retry } = forecast;
  const weatherOn = show.wind || show.heat || show.spread;
  const onCount = Object.values(show).filter(Boolean).length;

  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => setHour(Math.min(HOURS - 1, hour + 1)), 1200);
    if (hour >= HOURS - 1) setPlaying(false);
    return () => clearInterval(t);
  }, [playing, hour, setHour]);

  // One plain-language line per hour (also announced to screen readers).
  const summary = useMemo(() => {
    if (!f) return '';
    let gi = 0, hi = 0;
    f.cells.forEach((_, i) => {
      if (f.gust[i][hour] > f.gust[gi][hour]) gi = i;
      if (hdw(f.vpd[i][hour], f.wind[i][hour]) > hdw(f.vpd[hi][hour], f.wind[hi][hour])) hi = i;
    });
    const hv = hdw(f.vpd[hi][hour], f.wind[hi][hour]);
    return `Strongest gust in California: ${Math.round(f.gust[gi][hour])} mph from ${compass(f.dir[gi][hour])}. Highest heat & dryness: ${hdwClass(hv).label} (HDW ${Math.round(hv)}).`;
  }, [f, hour]);

  return (
    <section aria-label="Map layers and forecast timeline" className="mt-3 rounded-lg border bg-muted/40 p-3">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-controls="ops-panel-body"
        className="flex min-h-11 w-full items-center justify-between gap-2 text-left text-sm font-semibold">
        <span>Map layers <span className="font-normal text-muted-foreground">({onCount} on · {hourLabel(f?.times ?? [], hour)})</span></span>
        <CaretDown size={18} weight="duotone" aria-hidden="true" className={`transition-transform duration-200 ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && (
        <div id="ops-panel-body" className="mt-2 space-y-3">
          <div className="flex flex-wrap gap-2">
            {LAYER_DEFS.map(({ key, label, Icon }) => (
              <button key={key} type="button" role="switch" aria-checked={show[key]} onClick={() => setShow({ ...show, [key]: !show[key] })}
                className={`inline-flex min-h-11 items-center gap-2 rounded-md border px-3 text-sm transition-colors ${show[key] ? 'border-primary bg-primary text-primary-foreground' : 'bg-background hover:bg-muted'}`}>
                <Icon size={18} weight="duotone" aria-hidden="true" />
                {label}
                {show[key] ? <Check size={14} weight="duotone" aria-hidden="true" /> : <span className="text-xs text-muted-foreground">off</span>}
              </button>
            ))}
          </div>

          <div>
            <div className="flex items-center gap-3">
              <button type="button" onClick={() => { if (hour >= HOURS - 1) setHour(0); setPlaying(!playing); }}
                aria-label={playing ? 'Pause forecast timeline' : 'Play forecast timeline'}
                className="grid h-11 w-11 shrink-0 place-items-center rounded-md border bg-background hover:bg-muted">
                {playing ? <Pause size={18} weight="duotone" aria-hidden="true" /> : <Play size={18} weight="duotone" aria-hidden="true" />}
              </button>
              {/* native range: the house Slider cannot name its thumb for screen readers */}
              <input type="range" min={0} max={HOURS - 1} step={1} value={hour} aria-label="Forecast hour"
                aria-valuetext={hourLabel(f?.times ?? [], hour)}
                onChange={(e) => { setPlaying(false); setHour(Number(e.target.value)); }}
                className="h-11 w-full min-w-0 cursor-pointer" style={{ accentColor: 'var(--primary)' }} />
              <span className="w-28 shrink-0 text-right text-sm font-semibold tabular-nums" data-testid="ops-hour">{hourLabel(f?.times ?? [], hour)}</span>
            </div>
            <div className="flex justify-between pl-14 pr-32 text-xs text-muted-foreground" aria-hidden="true"><span>Now</span><span>+12 h</span></div>
            {!weatherOn && <p className="mt-1 text-xs text-muted-foreground">Turn on wind, heat or spread to step through the next 12 hours (Pacific time).</p>}
            {weatherOn && loading && <p role="status" className="mt-1 text-xs text-muted-foreground">Loading the 12-hour forecast…</p>}
            {weatherOn && err && (
              <p role="alert" className="mt-1 flex flex-wrap items-center gap-2 text-xs text-red-700">
                Forecast unavailable: {err}.
                <button type="button" onClick={retry} className="min-h-11 rounded-md border bg-background px-3 text-foreground">Retry</button>
              </p>
            )}
            {weatherOn && f && <p aria-live="polite" className="mt-1 text-xs" data-testid="ops-summary">{summary}</p>}
          </div>

          {weatherOn && f && (
            <div className="grid gap-3 text-xs sm:grid-cols-2">
              {show.wind && (
                <div>
                  <h4 className="mb-1 font-semibold">Wind & gusts</h4>
                  <p className="mb-1 text-muted-foreground">Arrows point where the wind blows to; longer means stronger. Color is the gust speed:</p>
                  <ul className="space-y-0.5">{GUST_CLASSES.map((c) => <li key={c.label} className="flex items-center gap-2">{swatch(c.rgb)}{c.label}</li>)}</ul>
                </div>
              )}
              {show.heat && (
                <div>
                  <h4 className="mb-1 font-semibold">Heat & dryness (Hot-Dry-Windy Index)</h4>
                  <p className="mb-1 text-muted-foreground">Vapor pressure deficit (hPa) × wind (m/s), per Srock et al. 2018. Bands are FireScope display levels; the paper sets none.</p>
                  <ul className="space-y-0.5">{HDW_CLASSES.map((c) => <li key={c.label} className="flex items-center gap-2">{c.min === 0 ? swatch([255, 255, 255], 'opacity-60') : swatch(c.rgb)}<strong>{c.label}</strong> {c.range}{c.min === 0 ? ' (not shaded)' : ''}</li>)}</ul>
                </div>
              )}
              {show.spread && (
                <div className="sm:col-span-2">
                  <h4 className="mb-1 flex items-center gap-2 font-semibold">{swatch([124, 58, 237])}Spread outlook</h4>
                  <p>{SPREAD_NOTE}. Each active fire gets a wedge toward the downwind side at the selected hour; it grows with heat & dryness (capped at 30 km). No acreage or rate of spread.</p>
                </div>
              )}
              <p className="text-muted-foreground sm:col-span-2" data-testid="ops-source">{SOURCE_LINE}. Fetched {pt(f.fetchedAt)} Pacific. 0.5° grid (about 55 km).</p>
            </div>
          )}
        </div>
      )}
      <p className="mt-2 flex items-start gap-2 text-xs">
        <WarningCircle size={16} weight="duotone" aria-hidden="true" className="mt-px shrink-0" />
        <span>
          Planning aid, not an official forecast. Always follow NWS Red Flag Warnings and incident command.{' '}
          <a className="underline" href="https://www.weather.gov/fire" target="_blank" rel="noreferrer">NWS fire weather</a> ·{' '}
          <a className="underline" href="https://www.nifc.gov/fire-information/nfn" target="_blank" rel="noreferrer">NIFC fire news</a> ·{' '}
          <a className="underline" href="https://www.fire.ca.gov/incidents" target="_blank" rel="noreferrer">CAL FIRE incidents</a>
        </span>
      </p>
    </section>
  );
}
