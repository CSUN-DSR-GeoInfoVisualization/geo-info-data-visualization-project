// Operations panel for the Risk Map: timeline (smooth playback), units, grouped layer toggles with a source
// and live status per layer, legends with numeric scales. Desktop: side panel. Mobile: bottom sheet.
import { useEffect, useRef, useState, type ElementType, type ReactNode, type MutableRefObject } from 'react';
import {
  MapTrifold, Thermometer, Fire, Wind, Flame, NavigationArrow, Play, Pause, CaretUp, Drop, Lightning, Planet, CloudSun, Warning,
  Broadcast, Cloud, House, Siren, FireTruck, Plugs, ArrowClockwise,
} from '@phosphor-icons/react';
import { type OpsForecast, loadOpsForecast, hourLabel, HOURS, SOURCE_LINE } from '../lib/opsWeather';
import { DANGER, HEAT_STOPS, dangerRgb, STATION_CLASSES, type SpeedUnit } from '../lib/opsField';
import { GUST_STOPS, gustRgb, emberRgb } from './WindParticles';
import { KV_CLASSES, PSPS_RGB } from './ops-feeds';
import { FRP_BANDS, AGE_STEPS } from '../lib/hotspots';
import { TIER_NAMES, TIER_RGB, PCT_BREAKS } from '../lib/modelHeat';
import { NEW_RGB } from './ops-hotspots';
import { FUEL_BANDS, EVAC_STYLE, SPREAD_NOTE, type OpsKey, type OpsToggles } from './ops-layers';

export type LayerStatus = { state: 'ok' | 'loading' | 'down' | 'off'; note?: string };

const RUN_META = 'https://api.open-meteo.com/data/ncep_hrrr_conus/static/meta.json';
const pacific = (ms: number) => new Date(ms).toLocaleTimeString('en-US', { timeZone: 'America/Los_Angeles', hour: '2-digit', minute: '2-digit', hour12: false, timeZoneName: 'short' });

export function useOpsForecast(enabled: boolean) {
  const [f, setF] = useState<OpsForecast | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [runAt, setRunAt] = useState<number | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!enabled || f) return;
    let off = false;
    setErr(null);
    loadOpsForecast().then((d) => { if (!off) setF(d); }, (e) => { if (!off) setErr(String(e?.message || e)); });
    fetch(RUN_META).then((r) => r.json()).then((m) => { if (!off && m?.last_run_initialisation_time) setRunAt(m.last_run_initialisation_time * 1000); }).catch(() => {});
    return () => { off = true; };
  }, [enabled, attempt]); // eslint-disable-line react-hooks/exhaustive-deps
  return { f, err, runAt, loading: enabled && !f && !err, retry: () => setAttempt((a) => a + 1) };
}

// Smooth playback: 1.5 s per forecast hour, interpolated every frame through tRef; React state follows at 10 Hz.
export function usePlayback(tRef: MutableRefObject<number>, setT: (t: number) => void, playing: boolean, setPlaying: (p: boolean) => void, motion: boolean) {
  useEffect(() => {
    if (!playing) return;
    if (tRef.current >= HOURS - 1) { tRef.current = 0; setT(0); }
    if (!motion) {
      const id = setInterval(() => {
        const n = Math.min(HOURS - 1, Math.floor(tRef.current) + 1);
        tRef.current = n; setT(n);
        if (n >= HOURS - 1) setPlaying(false);
      }, 1500);
      return () => clearInterval(id);
    }
    let raf = 0, last = performance.now(), lastSet = 0;
    const tick = (now: number) => {
      const t = Math.min(HOURS - 1, tRef.current + (now - last) / 1500);
      last = now; tRef.current = t;
      if (now - lastSet > 100 || t >= HOURS - 1) { lastSet = now; setT(t); }
      if (t >= HOURS - 1) { setPlaying(false); return; }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, motion]); // eslint-disable-line react-hooks/exhaustive-deps
}

type Def = { key: OpsKey | null; label: string; Icon: ElementType; source: string; soon?: string };
const GROUPS: { id: string; title: string; items: Def[] }[] = [
  { id: 'ops-sec-fire', title: 'Fire activity', items: [
    { key: 'fires', label: 'Active fires', Icon: Fire, source: 'NIFC WFIGS perimeters' },
    { key: 'hotspots', label: 'Satellite heat detections', Icon: Planet, source: 'NASA FIRMS (VIIRS + MODIS)' },
    { key: 'lightning', label: 'Lightning', Icon: Lightning, source: 'NOAA GOES-18 GLM, last 1 h' },
    { key: 'spread', label: 'Spread outlook', Icon: NavigationArrow, source: 'Guidance from HRRR wind' },
  ] },
  { id: 'ops-sec-weather', title: 'Weather', items: [
    { key: 'wind', label: 'Wind & gusts', Icon: Wind, source: 'NOAA HRRR via Open-Meteo' },
    { key: 'danger', label: 'Fire danger heat map (based off weather only)', Icon: Flame, source: 'Hot-Dry-Windy + FireScope tier, per hour' },
    { key: 'redflag', label: 'Red Flag & Fire Weather Watch', Icon: Warning, source: 'NWS' },
    { key: 'wxstations', label: 'Live weather stations', Icon: Broadcast, source: 'RAWS / ASOS via Iowa Mesonet' },
    { key: 'smoke', label: 'Smoke', Icon: Cloud, source: 'NOAA HMS analysis' },
  ] },
  { id: 'ops-sec-people', title: 'People & resources', items: [
    { key: 'evac', label: 'Evacuation zones', Icon: Siren, source: 'Cal OES / Genasys' },
    { key: 'shelters', label: 'Open shelters', Icon: House, source: 'FireScope shelters feed' },
    { key: 'facilities', label: 'Fire stations & air bases', Icon: FireTruck, source: 'USGS National Structures + CAL FIRE' },
    { key: 'outages', label: 'Power outages & shutoffs', Icon: Plugs, source: 'Cal OES + PG&E outage maps; SCE PSPS areas' },
    { key: 'tlines', label: 'Transmission lines', Icon: Lightning, source: 'CEC (non-commercial use) + DHS HIFLD' },
  ] },
  { id: 'ops-sec-base', title: 'Base', items: [
    { key: 'zones', label: 'Risk zones', Icon: MapTrifold, source: 'FireScope model, daily' },
    { key: 'modelheat', label: 'Fire danger heat map (based off our model)', Icon: Thermometer, source: 'FireScope model, daily 0.1° tiles' },
    { key: 'fuel', label: 'Fuel dryness', Icon: Drop, source: '100-hour fuel moisture, model inputs' },
  ] },
];
const SECTIONS = [
  { id: 'ops-sec-fire', short: 'Fire' }, { id: 'ops-sec-weather', short: 'Weather' }, { id: 'ops-sec-people', short: 'People' },
  { id: 'ops-sec-base', short: 'Base' }, { id: 'ops-sec-watch', short: 'Watch list' },
];

const CSS = `
.fs-ops-range { -webkit-appearance: none; appearance: none; display: block; width: 100%; height: 44px; margin: 0; background: transparent; touch-action: manipulation; cursor: pointer; }
.fs-ops-range:focus { outline: none; }
.fs-ops-range::-webkit-slider-runnable-track { height: 6px; border-radius: 999px; background: linear-gradient(to right, #dc2626 var(--pct), #e4e4e7 var(--pct)); }
.fs-ops-range::-moz-range-track { height: 6px; border-radius: 999px; background: #e4e4e7; }
.fs-ops-range::-moz-range-progress { height: 6px; border-radius: 999px; background: #dc2626; }
.fs-ops-range::-webkit-slider-thumb { -webkit-appearance: none; appearance: none; width: 20px; height: 20px; margin-top: -7px; border-radius: 50%; background: #fff; border: 2px solid #dc2626; box-shadow: 0 1px 3px rgba(0,0,0,.25); }
.fs-ops-range::-moz-range-thumb { width: 18px; height: 18px; border-radius: 50%; background: #fff; border: 2px solid #dc2626; box-shadow: 0 1px 3px rgba(0,0,0,.25); }
.fs-ops-range:focus-visible::-webkit-slider-thumb { box-shadow: 0 0 0 4px #dc262640; }
.fs-ops-range:focus-visible::-moz-range-thumb { box-shadow: 0 0 0 4px #dc262640; }
.fs-ops-grid { display: grid; gap: 16px; }
@media (min-width: 1024px) { .fs-ops-grid { grid-template-columns: minmax(0, 1fr) 380px; align-items: start; } }
/* map and rail share one height on desktop so the whole view fits without page scroll */
.fs-ops-maph { height: clamp(340px, 64vh, 720px); }
@media (min-width: 1024px) { .fs-ops-maph { height: max(480px, calc(100dvh - 150px)); } }
/* mobile: bottom sheet; desktop: sticky side rail. Both: pinned top + one internal scroll region */
.fs-ops-sheet { position: fixed; left: 0; right: 0; bottom: 0; z-index: 40; max-height: 78dvh; display: flex; flex-direction: column; overflow: hidden;
  border-radius: 16px 16px 0 0; box-shadow: 0 -8px 24px rgba(15,23,42,.18); padding-bottom: env(safe-area-inset-bottom); }
@media (min-width: 1024px) { .fs-ops-sheet { position: sticky; top: 72px; /* clears the sticky site navbar */ max-height: none; height: calc(max(480px, calc(100dvh - 150px)) + 52px);
  border-radius: 12px; box-shadow: none; padding-bottom: 0; } }
.fs-ops-top { flex: none; border-bottom: 1px solid var(--border, #e4e4e7); }
.fs-ops-scroll { flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain; scrollbar-gutter: stable;
  scrollbar-width: thin; scrollbar-color: #a1a1aa transparent; }
.fs-ops-scroll:focus-visible { outline: 2px solid #dc2626; outline-offset: -2px; }
.fs-ops-scroll::-webkit-scrollbar { width: 8px; }
.fs-ops-scroll::-webkit-scrollbar-thumb { background: #a1a1aa; border-radius: 999px; border: 2px solid transparent; background-clip: content-box; }
.fs-ops-scroll::-webkit-scrollbar-track { background: transparent; }
.fs-ops-index { position: sticky; top: 0; z-index: 2; display: flex; gap: 4px; padding: 8px 12px; background: var(--background, #fff); border-bottom: 1px solid var(--border, #e4e4e7); margin-bottom: 12px; }
@media (prefers-reduced-motion: no-preference) { .fs-ops-caret { transition: transform .2s cubic-bezier(.25,1,.5,1); } }
.fs-ops-row[data-on="true"] { background: color-mix(in oklch, var(--muted, #f4f4f5) 55%, transparent); }
@keyframes fs-ops-legend-in { from { opacity: 0; transform: translateY(-4px); } to { opacity: 1; transform: none; } }
@media (prefers-reduced-motion: no-preference) { .fs-ops-legend { animation: fs-ops-legend-in .18s cubic-bezier(.25,1,.5,1); } }
`;

const HAS_LEGEND = new Set<OpsKey>(['hotspots', 'modelheat', 'danger', 'wind', 'spread', 'wxstations', 'fuel', 'tlines', 'outages', 'evac']);

const Swatch = ({ rgb, a = 1 }: { rgb: readonly number[]; a?: number }) => (
  <span aria-hidden="true" className="inline-block h-3 w-4 shrink-0 rounded-sm border border-gray-400" style={{ background: `rgba(${rgb.join(',')},${a})` }} />
);

export function OpsPanel({ show, setShow, t, setT, playing, setPlaying, forecast, unit, setUnit, status, open, setOpen, hifld, setHifld, hotHours, setHotHours, dangerMode, setDangerMode, model, detail, children }: {
  show: OpsToggles; setShow: (s: OpsToggles) => void; t: number; setT: (t: number) => void;
  playing: boolean; setPlaying: (p: boolean) => void; forecast: ReturnType<typeof useOpsForecast>;
  unit: SpeedUnit; setUnit: (u: SpeedUnit) => void; status: Partial<Record<OpsKey, LayerStatus>>;
  open: boolean; setOpen: (o: boolean) => void; hifld: boolean; setHifld: (v: boolean) => void;
  hotHours: number; setHotHours: (h: number) => void; dangerMode: 'now' | 'peak'; setDangerMode: (m: 'now' | 'peak') => void;
  model: { model: string; date: string } | null; detail?: ReactNode; children?: ReactNode;
}) {
  const [desktop, setDesktop] = useState(() => typeof window !== 'undefined' && window.matchMedia('(min-width: 1024px)').matches);
  useEffect(() => {
    const m = window.matchMedia('(min-width: 1024px)');
    const on = () => setDesktop(m.matches);
    m.addEventListener('change', on);
    return () => m.removeEventListener('change', on);
  }, []);
  const { f, err, loading, retry, runAt } = forecast;
  const h = Math.round(t);
  const times = f?.times ?? [];
  const onCount = Object.values(show).filter(Boolean).length;
  const weatherOn = show.wind || show.danger || show.spread;
  const body = desktop || open;
  const tz = new Intl.DateTimeFormat('en-US', { timeZone: 'America/Los_Angeles', timeZoneName: 'short' }).formatToParts(new Date()).find((p) => p.type === 'timeZoneName')?.value ?? 'PT';

  // Section index: jump within the rail (never scrolls the page) and mark the section in view.
  const scrollRef = useRef<HTMLDivElement>(null);
  const indexRef = useRef<HTMLElement>(null);
  const [current, setCurrent] = useState(SECTIONS[0].id);
  const jump = (id: string) => {
    const box = scrollRef.current, el = document.getElementById(id);
    if (!box || !el) return;
    box.scrollTo({ top: el.offsetTop - (indexRef.current?.offsetHeight ?? 0) - 4, behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    setCurrent(id);
  };
  // a new pick shows at the top of the rail (inspector): bring it into view
  const pickId = (detail as any)?.props?.pick;
  useEffect(() => { if (pickId) scrollRef.current?.scrollTo({ top: 0 }); }, [pickId]);
  const onScroll = () => {
    const box = scrollRef.current;
    if (!box) return;
    const y = box.scrollTop + (indexRef.current?.offsetHeight ?? 0) + 12;
    let cur = SECTIONS[0].id;
    for (const s of SECTIONS) { const el = document.getElementById(s.id); if (el && el.offsetTop <= y) cur = s.id; }
    if (box.scrollTop + box.clientHeight >= box.scrollHeight - 2) cur = SECTIONS[SECTIONS.length - 1].id;
    setCurrent(cur);
  };

  return (
    <section aria-label="Map layers and forecast timeline" className="fs-ops-sheet border bg-background"
      onKeyDown={(e) => {
        // Space plays/pauses from the timeline or panel; buttons, selects and text fields keep their own Space
        const el = e.target as HTMLInputElement;
        if (e.key === ' ' && !['BUTTON', 'SELECT', 'TEXTAREA'].includes(el.tagName) && !(el.tagName === 'INPUT' && el.type !== 'range') && el !== scrollRef.current) { e.preventDefault(); setPlaying(!playing); }
      }}>
      <style>{CSS}</style>
      {/* pinned: title, timeline, units */}
      <div className="fs-ops-top p-3 lg:px-4 lg:pt-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">Operations view <span className="font-normal text-muted-foreground">({onCount} layers on)</span></h2>
          {!desktop && (
            <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-controls="ops-panel-body"
              className="flex min-h-11 items-center gap-1 rounded-md px-2 text-sm">
              {open ? 'Less' : 'Layers & watch list'}
              <CaretUp size={18} weight="duotone" aria-hidden="true" className={`fs-ops-caret ${open ? '' : 'rotate-180'}`} />
            </button>
          )}
        </div>
        <div className="mt-1">
          <div className="flex items-center gap-3">
            <button type="button" onClick={() => setPlaying(!playing)} aria-label={playing ? 'Pause forecast timeline' : 'Play forecast timeline'}
              className="grid h-11 w-11 shrink-0 place-items-center rounded-full border bg-background hover:bg-muted">
              {playing ? <Pause size={18} weight="duotone" aria-hidden="true" /> : <Play size={18} weight="duotone" aria-hidden="true" />}
            </button>
            <div className="min-w-0 flex-1">
              <input type="range" min={0} max={HOURS - 1} step={1} value={h} aria-label="Forecast hour" aria-valuetext={hourLabel(times, h)}
                onChange={(e) => { setPlaying(false); setT(Number(e.target.value)); }} className="fs-ops-range"
                style={{ ['--pct' as string]: `${(t / (HOURS - 1)) * 100}%` }} />
              <div className="relative -mt-2 h-3" aria-hidden="true">
                {Array.from({ length: HOURS }, (_, i) => (
                  <span key={i} className="absolute top-0 h-1.5 w-px bg-gray-400" style={{ left: `calc(10px + (100% - 20px) * ${i / (HOURS - 1)})` }} />
                ))}
              </div>
            </div>
            <span className="w-24 shrink-0 text-right text-sm font-semibold tabular-nums" data-testid="ops-hour">{hourLabel(times, h)}</span>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-xs text-muted-foreground">
            <span className="tabular-nums" data-testid="ops-source">
              {!f ? 'The 12-hour forecast loads when Wind, Fire danger or Spread is on.' : runAt ? `HRRR run ${pacific(runAt)}` : 'HRRR'}{times[h] ? ` · valid ${times[h].slice(11, 16)} ${tz}` : ''}{f?.stale ? ' · forecast service unavailable, showing this older forecast' : ''}
            </span>
            <span role="group" aria-label="Wind speed units" className="inline-flex overflow-hidden rounded-md border">
              {(['mph', 'kn'] as const).map((u) => (
                <button key={u} type="button" aria-pressed={unit === u} onClick={() => setUnit(u)}
                  className={`min-h-11 px-3 text-xs ${unit === u ? 'bg-primary text-primary-foreground' : 'bg-background'}`}>{u === 'mph' ? 'mph' : 'knots'}</button>
              ))}
            </span>
          </div>
          {weatherOn && loading && <p role="status" className="text-xs text-muted-foreground">Loading the 12-hour forecast…</p>}
          {weatherOn && err && (
            <p role="alert" className="flex flex-wrap items-center gap-2 text-xs text-red-700">Forecast unavailable: {err}.
              <button type="button" onClick={retry} className="inline-flex min-h-11 items-center gap-1 rounded-md border bg-background px-3 text-foreground"><ArrowClockwise size={14} weight="duotone" aria-hidden="true" />Retry</button></p>
          )}
        </div>
      </div>

      {body && (
        // own scroll region: the page never has to scroll to reach a layer
        <div id="ops-panel-body" ref={scrollRef} onScroll={onScroll} tabIndex={0} role="region" aria-label="Layers, legends and watch list" className="fs-ops-scroll">
          <nav ref={indexRef} aria-label="Panel sections" className="fs-ops-index">
            {SECTIONS.map((s) => (
              <button key={s.id} type="button" onClick={() => jump(s.id)} aria-current={current === s.id ? 'true' : undefined}
                className={`min-h-11 flex-1 rounded-md px-2 text-xs font-medium ${current === s.id ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted'}`}>{s.short}</button>
            ))}
          </nav>
          {detail && desktop && <div className="px-3 pb-4 lg:px-4" data-testid="rail-detail">{detail}</div>}
          <div className="space-y-5 px-3 pb-4 lg:px-4">
            {GROUPS.map((g) => (
              <div key={g.title} id={g.id}>
                <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{g.title}</h3>
                <ul className="divide-y rounded-md border">
                  {g.items.map(({ key, label, Icon, source, soon }) => {
                    const on = key ? show[key] : false;
                    const st = key ? status[key] : undefined;
                    const note = soon ?? (st?.state === 'down' ? `Unavailable: ${st.note ?? 'source down'}` : st?.state === 'loading' ? 'Loading…' : st?.note ?? '');
                    return (
                      <li key={label} className="fs-ops-row" data-on={on ? 'true' : 'false'}>
                        <button type="button" role="switch" aria-checked={on} aria-disabled={!key} disabled={!key}
                          aria-controls={key && on ? `ops-legend-${key}` : undefined}
                          onClick={() => key && setShow({ ...show, [key]: !on })}
                          className="flex min-h-11 w-full items-center gap-3 px-3 py-1.5 text-left text-sm disabled:cursor-not-allowed disabled:opacity-60 hover:bg-muted/60">
                          <Icon size={18} weight="duotone" aria-hidden="true" className="shrink-0" />
                          <span className="min-w-0 flex-1">
                            <span className="block">{label}</span>
                            <span className={`block text-xs ${st?.state === 'down' ? 'text-red-700' : 'text-muted-foreground'}`}>{source}{note ? ` · ${note}` : ''}</span>
                          </span>
                          <span aria-hidden="true" className={`relative h-5 w-9 shrink-0 rounded-full transition-colors ${on ? 'bg-primary' : 'bg-gray-300'}`}>
                            <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${on ? 'translate-x-4' : 'translate-x-0.5'}`} />
                          </span>
                        </button>
                        {key && on && HAS_LEGEND.has(key) && (
                          // the layer's legend lives in its own row and only while it is on (owner, 2026-12-01)
                          <div id={`ops-legend-${key}`} className="fs-ops-legend pb-3 pl-[42px] pr-3">
                            <Legends only={[key]} show={show} setShow={setShow} unit={unit} hifld={hifld} setHifld={setHifld} hotHours={hotHours} setHotHours={setHotHours} dangerMode={dangerMode} setDangerMode={setDangerMode} model={model} />
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
            {(show.wind || show.danger) && <p className="flex items-center gap-1 text-xs text-muted-foreground"><CloudSun size={14} weight="duotone" aria-hidden="true" />Tap the map for the weather and model inputs at that spot.</p>}
            <p className="text-xs text-muted-foreground">{SOURCE_LINE}; 0.5° grid (about 55 km), smoothed between points and hours.</p>
            <div id="ops-sec-watch">{children}</div>
          </div>
        </div>
      )}
    </section>
  );
}

function Legends({ only, show, setShow, unit, hifld, setHifld, hotHours, setHotHours, dangerMode, setDangerMode, model }: {
  only: OpsKey[]; show: OpsToggles; setShow: (s: OpsToggles) => void; unit: SpeedUnit; hifld: boolean; setHifld: (v: boolean) => void; hotHours: number; setHotHours: (h: number) => void;
  dangerMode: 'now' | 'peak'; setDangerMode: (m: 'now' | 'peak') => void; model: { model: string; date: string } | null;
}) {
  const on = (k: OpsKey) => only.includes(k) && show[k];
  const k = unit === 'kn' ? 0.868976 : 1;
  const max = 70;
  const ramp = GUST_STOPS.map(([v]) => `rgb(${gustRgb(v).join(',')}) ${(v / max) * 100}%`).join(', ');
  if (!only.some((x) => show[x])) return null;
  return (
    <div className="space-y-3 text-xs">
      {on('hotspots') && (
        <div>
          
          <div role="group" aria-label="Detection time window" className="mb-2 inline-flex overflow-hidden rounded-md border">
            {[6, 24, 48].map((hh) => (
              <button key={hh} type="button" aria-pressed={hotHours === hh} onClick={() => setHotHours(hh)}
                className={`min-h-11 min-w-11 px-3 text-xs ${hotHours === hh ? 'bg-primary text-primary-foreground' : 'bg-background'}`}>{hh} h</button>
            ))}
          </div>
          <p className="mb-1 text-muted-foreground">Intensity (fire radiative power):</p>
          <ul className="space-y-0.5">{FRP_BANDS.map((b) => <li key={b.word} className="flex items-center gap-2"><Swatch rgb={b.rgb} /><strong>{b.word[0].toUpperCase() + b.word.slice(1)}</strong> {b.range}</li>)}</ul>
          <p className="mb-1 mt-2 text-muted-foreground">Older passes fade:</p>
          <ul className="flex flex-wrap gap-x-3 gap-y-0.5">{AGE_STEPS.map((s) => <li key={s.label} className="flex items-center gap-1.5"><Swatch rgb={FRP_BANDS[1].rgb} a={s.alpha} />{s.label}</li>)}</ul>
          <ul className="mt-2 space-y-0.5">
            <li className="flex items-center gap-2"><span aria-hidden="true" className="inline-block h-3.5 w-3.5 shrink-0 rounded-full" style={{ border: `3px solid rgb(${NEW_RGB.join(',')})` }} /><strong>New:</strong> outside every known fire, a possible new start (ring pulses while the latest pass is under 12 h old)</li>
            <li className="flex items-center gap-2"><span aria-hidden="true" className="inline-block h-3.5 w-3.5 shrink-0 rounded-full border border-gray-800" />Inside or within 1 km of a known fire</li>
          </ul>
          <p className="mt-1 text-muted-foreground">Clusters join detections within 2 km; zoom in to see each detection as its ground footprint (VIIRS about 375 m, MODIS about 1 km). Source: NASA FIRMS (VIIRS + MODIS), about 4 to 6 passes a day. Not confirmed fires.</p>
        </div>
      )}
      {on('modelheat') && (
        <div>
          <ul className="space-y-0.5">{TIER_NAMES.map((n, i) => (
            <li key={n} className="flex items-center gap-2"><Swatch rgb={TIER_RGB[i]} a={0.75} /><strong>{n}</strong>
              <span className="tabular-nums text-muted-foreground">{i === 4 ? '97th percentile and up' : `${PCT_BREAKS[i]}th to ${PCT_BREAKS[i + 1]}th percentile`}</span></li>))}</ul>
          <p className="mt-1 text-muted-foreground">The FireScope model's chance that a fire starts and grows past 1,000 acres, as a percentile of ordinary days in the same region; the same five tiers and colors as the risk zones. {model ? `Model ${model.model}, grid ${model.date}.` : ''} Shade deepens within each tier as the percentile rises.</p>
          {show.zones && (
            <p className="mt-1 flex flex-wrap items-center gap-2">Risk zones are on and their fill covers this map.
              <button type="button" onClick={() => setShow({ ...show, zones: false })} className="min-h-11 rounded-md border bg-background px-3 hover:bg-muted">Turn risk zones off</button></p>
          )}
        </div>
      )}
      {on('danger') && (
        <div>
          <div role="group" aria-label="Weather heat map time" className="mb-2 inline-flex overflow-hidden rounded-md border">
            {([['now', 'Now (timeline hour)'], ['peak', 'Peak in next 12 h']] as const).map(([m, l]) => (
              <button key={m} type="button" aria-pressed={dangerMode === m} onClick={() => setDangerMode(m)}
                className={`min-h-11 px-3 text-xs ${dangerMode === m ? 'bg-primary text-primary-foreground' : 'bg-background'}`}>{l}</button>
            ))}
          </div>
          <p className="mb-1 font-medium" data-testid="danger-mode">{dangerMode === 'peak' ? "Showing each place's highest danger over the next 12 hours (tap for the hour it peaks)." : 'Showing the selected timeline hour; Hot-Dry-Windy usually drops after sunset.'}</p>
          {show.modelheat && <p className="mb-1 text-muted-foreground">Drawn over the model heat map: only where weather lifts danger to Elevated or higher.</p>}
          
          <div className="h-2.5 rounded-full border" aria-hidden="true"
            style={{ background: `linear-gradient(to right, ${HEAT_STOPS.map(([v]) => `rgb(${dangerRgb(v).join(',')}) ${(v / 3.5) * 100}%`).join(', ')})` }} />
          <div className="relative h-8 tabular-nums text-muted-foreground">
            {[['Low', 0, 'HDW 0'], ['Elevated', 1, '50'], ['Critical', 2, '150'], ['Extreme', 3, '300+']].map(([l, v, hh]) => (
              <span key={l as string} className={`absolute leading-tight ${v === 0 ? 'text-left' : '-translate-x-1/2 text-center'}`} style={{ left: `${((v as number) / 3.5) * 100}%` }}>{l}<br />{hh}</span>
            ))}
          </div>
          <ul className="mt-1 space-y-0.5">{DANGER.map((d) => <li key={d.label}><strong>{d.label}</strong>: {d.rule}</li>)}</ul>
          <p className="mt-1 text-muted-foreground">Fire weather only: how hot, dry and windy the air is. It does not know whether there is anything to burn, so it fades over desert, farmland and water (MODIS land cover); use the risk zones for the chance of a large fire. Green where the weather eases, red where it peaks; thin lines outline each class. Hot-Dry-Windy Index = vapor pressure deficit (hPa) × wind (m/s), Srock et al. 2018; surface values. FireScope tier High = 40% risk score and up. Class levels are FireScope's, not official thresholds.</p>
        </div>
      )}
      {on('wind') && (
        <div>
          
          <p className="mb-1 text-muted-foreground">Streaks flow with the 10 m wind; faster streaks mean stronger wind. Color is the gust speed:</p>
          <div className="h-2.5 rounded-full border" style={{ background: `linear-gradient(to right, ${ramp})` }} aria-hidden="true" />
          <div className="flex justify-between tabular-nums text-muted-foreground">
            {[0, 20, 35, 50, 70].map((v) => <span key={v}>{Math.round(v * k)}{v === 70 ? '+' : ''}</span>)}
          </div>
          <p className="text-muted-foreground">Gusts in {unit === 'kn' ? 'knots' : 'mph'}.</p>
        </div>
      )}
      {on('spread') && (
        <div>
          <div className="h-2.5 rounded-full border" aria-hidden="true" style={{ background: `linear-gradient(to right, ${[0, 0.3, 0.65, 1].map((a) => `rgb(${emberRgb(a).join(',')}) ${a * 100}%`).join(', ')})` }} />
          <div className="flex justify-between text-muted-foreground"><span>at the fire edge</span><span>farther downwind</span></div>
          <p className="text-muted-foreground">{SPREAD_NOTE}. Embers leave each active fire's edge and drift with the forecast wind; they travel farther where Hot-Dry-Windy is higher (about 30 km at most). With reduced motion: a static wedge. No acreage or rate of spread.</p></div>
      )}
      {on('wxstations') && (
        <div>
          <ul className="space-y-0.5">{STATION_CLASSES.map((c) => <li key={c.label} className="flex items-start gap-2"><Swatch rgb={c.rgb} /><span><strong>{c.label}</strong>: {c.rule}</span></li>)}
            <li className="flex items-center gap-2"><Swatch rgb={[148, 163, 184]} />no humidity or gust reported</li></ul>
          <p className="text-muted-foreground">Dark ring = RAWS fire-weather station. Zoom in for temperature, humidity and gust labels. Near common California Red Flag criteria; FireScope classes, not an NWS product.</p></div>
      )}
      {on('fuel') && (
        <div>
          <ul className="space-y-0.5">{FUEL_BANDS.map((b) => <li key={b.label} className="flex items-center gap-2"><Swatch rgb={b.rgb} a={0.5} /><strong>{b.label}</strong> {b.range}</li>)}<li className="text-muted-foreground">16% and up: not shaded</li></ul></div>
      )}
      {on('tlines') && (
        <div>
          <ul className="space-y-0.5">{KV_CLASSES.map((c) => <li key={c.label} className="flex items-center gap-2"><span aria-hidden="true" className="inline-block w-5 shrink-0 rounded" style={{ height: c.w + 1, background: `rgb(${c.rgb.join(',')})` }} />{c.label}</li>)}</ul>
          <label className="mt-1 flex min-h-11 items-center gap-2"><input type="checkbox" checked={hifld} onChange={(e) => setHifld(e.target.checked)} className="h-5 w-5" />Also show HIFLD lines (overlap CEC; adds lines CEC lacks)</label>
          <p className="text-muted-foreground">California Energy Commission lines (non-commercial use) by default; DHS HIFLD on request. Geometry simplified for display.</p></div>
      )}
      {on('outages') && (
        <div>
          <ul className="space-y-0.5">
            <li className="flex items-center gap-2"><Swatch rgb={PSPS_RGB} />Public Safety Power Shutoff (PSPS)</li>
            <li className="flex items-center gap-2"><Swatch rgb={[71, 85, 105]} />Other outage, or PSPS not reported by the utility</li>
          </ul>
          <p className="text-muted-foreground">Circle size grows with customers out. Shaded areas: active SCE PSPS shutoffs (the only utility with an open PSPS area feed).</p></div>
      )}
      {on('evac') && <div><ul className="space-y-0.5">{EVAC_STYLE.map((s) => <li key={s.key} className="flex items-center gap-2"><Swatch rgb={s.rgb} a={0.4} />{s.label}</li>)}</ul></div>}
    </div>
  );
}
