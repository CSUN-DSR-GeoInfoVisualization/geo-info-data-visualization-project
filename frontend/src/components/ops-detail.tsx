// "Why here" card for a tapped point, danger zone, spread marker or watch-list row: the weather drivers at
// the selected hour, the peak of the next 12 h, and the FireScope model inputs for the area beneath.
import { useState } from 'react';
import { X } from '@phosphor-icons/react';
import { INPUTS, BASE_INPUTS, type InputKey, type BaseKey } from './ZoneV35Details';
import { hdwClass, compass, hourLabel, HOURS } from '../lib/opsWeather';
import { type Field, sampleAll, countyAt, dangerScore, dangerClass, speed, type SpeedUnit } from '../lib/opsField';
import { SPREAD_NOTE, type OpsPick } from './ops-layers';

// How far a reading sits on the fire-prone side of typical (0 = typical, 1 = strongly). A reading guide for
// ordering the list, not the model's own weights. Units follow the zone payload (m/s, %, kPa, mm, deg C).
const PUSH: Partial<Record<InputKey | BaseKey, (v: number) => number>> = {
  kbdi: (v) => (v - 300) / 300, humidity: (v) => (40 - v) / 30, wind: (v) => (v - 4) / 4, air_temp_encoded: (v) => (v * 0.02 - 273.15 - 20) / 10,
  gust_event: (v) => (v - 8) / 10, rh_min_event: (v) => (35 - v) / 25, rh_max_overnight: (v) => (75 - v) / 35,
  fm100: (v) => (18 - v) / 10, fm1000: (v) => (20 - v) / 10, rain_7d: (v) => (3 - v) / 3, wet_pct: (v) => (100 - v) / 50,
  offshore_event: (v) => v / 4, vpd_max_event: (v) => (v - 1) / 2, temp_anom: (v) => v / 3, rh_anom: (v) => -v / 15,
  soil: (v) => (0.25 - v) / 0.12, veg_anom: (v) => -v / 0.15, tree_stress: (v) => v / 0.3, years_since_fire: (v) => (v - 10) / 30,
  slope: (v) => (v - 10) / 20, lightning_risk: (v) => v / 0.3, spc_dry_thunder: (v) => v, own_dry_thunder: (v) => v / 2,
  night_thunder: (v) => v / 0.25, night_thunder_150: (v) => v / 0.25,
};

const row = 'flex items-baseline justify-between gap-3 py-0.5';

export function OpsDetail({ pick, fd, t, unit, countyRisk, onClose, model, peakHour, dangerMode }: {
  pick: OpsPick; fd: Field | null; t: number; unit: SpeedUnit; countyRisk: Record<string, any> | null; onClose: () => void;
  model?: { tier: string; text: string; model: string; date: string } | null; peakHour?: { score: number; hour: number } | null; dangerMode?: 'now' | 'peak' | null;
}) {
  const [all, setAll] = useState(false);
  const county = countyAt(pick.lon, pick.lat);
  const zone = pick.zone ?? (county ? countyRisk?.[county] : null);
  const tier: string = zone?.label ?? '';
  const f = fd?.f;
  const h = Math.round(t);
  const w = fd ? sampleAll(fd, pick.lon, pick.lat, t) : null;
  let peak = { v: -1, h: 0 }, gpk = { v: -1, h: 0, from: 0 };
  if (fd) for (let k = 0; k < HOURS; k++) {
    const s = sampleAll(fd, pick.lon, pick.lat, k);
    if (s.hdw > peak.v) peak = { v: s.hdw, h: k };
    if (s.gust > gpk.v) gpk = { v: s.gust, h: k, from: s.fromDeg };
  }
  const danger = w ? dangerClass(dangerScore(w.hdw, tier)) : null;
  // all 28 inputs: the 22 fire-weather and place inputs (zone.inputs) plus the 6 base inputs (zone.features)
  const DEFS = [...INPUTS, ...BASE_INPUTS] as unknown as [InputKey | BaseKey, any, string, string, (v: number) => string][];
  const inputs = [
    ...Object.entries((zone?.inputs ?? {}) as Record<string, number | null>),
    ...Object.entries((zone?.features ?? {}) as Record<string, number | null>).filter(([k]) => BASE_INPUTS.some(([b]) => b === k)),
  ]
    .filter(([k, v]) => typeof v === 'number' && DEFS.some(([key]) => key === k))
    .map(([k, v]) => ({ k: k as InputKey | BaseKey, v: v as number, push: PUSH[k as InputKey | BaseKey]?.(v as number) ?? 0 }))
    .sort((a, b) => b.push - a.push);
  const shownInputs = all ? inputs : inputs.slice(0, 6);
  const title = pick.title ?? pick.evac?.ZONE_NAME ?? pick.evac?.NAME ?? pick.shelter?.shelter_name ?? (zone?.name || (county ? `${county} County` : 'This point'));

  return (
    <section aria-live="polite" aria-label={`Details for ${title}`} className="relative mt-3 rounded-lg border bg-background p-4 pr-12 text-sm">
      <button onClick={onClose} aria-label="Close details" className="absolute right-0 top-0 grid h-11 w-11 place-items-center text-muted-foreground">
        <X size={16} weight="duotone" aria-hidden="true" />
      </button>
      <div className="text-base font-semibold">{title}</div>
      <div className="text-xs text-muted-foreground tabular-nums">
        {county ? `${county} County · ` : ''}{pick.lat.toFixed(3)}°, {pick.lon.toFixed(3)}°{tier ? ` · FireScope tier ${tier}` : ''}
      </div>
      {model && (
        <p className="mt-2" data-testid="model-tile"><span className="font-medium">FireScope model: {model.tier}.</span> {model.text} <span className="text-muted-foreground">Model {model.model}, grid {model.date}.</span></p>
      )}
      {dangerMode === 'peak' && peakHour && f
        ? <p className="mt-2 font-medium" data-testid="peak-line">Weather fire danger peaks at {f.times[peakHour.hour]?.slice(11, 16)} ({hourLabel(f.times, peakHour.hour)}): {dangerClass(peakHour.score)?.label ?? 'Low'}</p>
        : danger && <p className="mt-2 font-medium">Fire danger at {f ? hourLabel(f.times, h) : ''}: {danger.label}</p>}
      {pick.cone && <p className="mt-2">{SPREAD_NOTE}.{w ? ` Pointing toward ${compass((w.fromDeg + 180) % 360)}.` : ''}</p>}
      {pick.evac && <p className="mt-2">{String(pick.evac.STATUS ?? 'Evacuation zone')}{pick.evac.ZONE_ID ? ` · zone ${pick.evac.ZONE_ID}` : ''}</p>}
      {pick.shelter && <p className="mt-2">Open shelter · {[pick.shelter.address_1, pick.shelter.city].filter(Boolean).join(', ')}</p>}
      {pick.text && <p className="mt-2">{pick.text}</p>}
      {pick.info && (
        <dl className="mt-2 tabular-nums">
          {pick.info.filter(([, v]) => v != null && v !== '').map(([k, v]) => <div key={k} className={row}><dt className="text-muted-foreground">{k}</dt><dd className="text-right">{String(v)}</dd></div>)}
        </dl>
      )}

      {w && f && (
        <div className="mt-3 grid gap-x-6 gap-y-3 sm:grid-cols-2">
          <div>
            <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Weather at {hourLabel(f.times, h)}</h4>
            <dl className="tabular-nums">
              <div className={row}><dt>Temperature</dt><dd>{Math.round(w.temp)}°F</dd></div>
              <div className={row}><dt>Humidity</dt><dd>{Math.round(w.rh)}%</dd></div>
              <div className={row}><dt>Drying power (VPD)</dt><dd>{w.vpd.toFixed(2)} kPa</dd></div>
              <div className={row}><dt>Wind</dt><dd>{speed(w.speed, unit)} from {compass(w.fromDeg)}</dd></div>
              <div className={row}><dt>Gusts</dt><dd>{speed(w.gust, unit)}</dd></div>
              <div className={row}><dt>Hot-Dry-Windy</dt><dd>{Math.round(w.hdw)} ({hdwClass(w.hdw).label})</dd></div>
            </dl>
          </div>
          <div>
            <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Next 12 hours</h4>
            <dl className="tabular-nums">
              <div className={row}><dt>Peak Hot-Dry-Windy</dt><dd>{Math.round(peak.v)} ({hdwClass(peak.v).label}) at {f.times[peak.h]?.slice(11, 16)}</dd></div>
              <div className={row}><dt>Strongest gust</dt><dd>{speed(gpk.v, unit)} from {compass(gpk.from)} at {f.times[gpk.h]?.slice(11, 16)}</dd></div>
            </dl>
          </div>
        </div>
      )}

      {inputs.length > 0 && (
        <div className="mt-3">
          <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Why this area scores {tier ? tier.toLowerCase() : 'as it does'}: FireScope model inputs</h4>
          <p className="mb-1 text-xs text-muted-foreground">Most fire-prone first: ordered by how far each reading is on the dry, hot or windy side of typical (a reading guide, not the model's weights).</p>
          <ul>
            {shownInputs.map(({ k, v, push }) => {
              const def = DEFS.find(([key]) => key === k)!;
              const [, Icon, label, hint, render] = def;
              return (
                <li key={k} className="flex items-start justify-between gap-3 border-t py-1.5 first:border-t-0">
                  <span className="flex min-w-0 items-start gap-2">
                    <Icon size={16} weight="duotone" aria-hidden="true" className="mt-0.5 shrink-0" />
                    <span><span className="font-medium">{label}</span><span className="block text-xs text-muted-foreground">{hint}</span></span>
                  </span>
                  <span className="shrink-0 text-right tabular-nums">{render(v)}
                    <span className="block text-xs text-muted-foreground">{push > 0.25 ? 'pushes risk up' : push < -0.25 ? 'holds risk down' : 'near typical'}</span>
                  </span>
                </li>
              );
            })}
          </ul>
          {inputs.length > 6 && (
            <button type="button" onClick={() => setAll(!all)} className="mt-1 min-h-11 text-sm underline">{all ? 'Show fewer' : `Show all ${inputs.length} inputs`}</button>
          )}
          {zone?.grid_date && <p className="text-xs text-muted-foreground">Model {zone.model}, inputs for {zone.grid_date}.</p>}
        </div>
      )}
    </section>
  );
}
