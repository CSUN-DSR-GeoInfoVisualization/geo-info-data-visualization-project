import { useState, useEffect, useRef, useMemo, useCallback, memo, lazy, Suspense } from "react";
import { loadGeoJson } from "../lib/geojsonCache";
import { apiFetch } from "../services/api";
import { Calendar, TrendUp, Fire, MapPin, DownloadSimple, Info, Clock, Warning, ArrowLeft, X, Cube, MapTrifold, Play, Pause, Columns, House } from "@phosphor-icons/react";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { Button } from "./ui/button";
import { Badge } from "./ui/badge";
import { Input } from "./ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";
import { Switch } from "./ui/switch";
import { Checkbox } from "./ui/checkbox";
import { Map as GoogleMap, useMap } from '@vis.gl/react-google-maps';
import { GoogleMapsOverlay } from '@deck.gl/google-maps';
import { GeoJsonLayer, ScatterplotLayer } from '@deck.gl/layers';
import type { FootprintFire, Focus3D } from './history3d';

// Bounds of GeoJSON features (kept here: importing it from the lazy 3D chunk would pull that chunk in).
const bboxOfFeatures = (features: any[]): [number, number, number, number] | null => {
  let w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
  const walk = (c: any) => {
    if (typeof c?.[0] === 'number') { w = Math.min(w, c[0]); e = Math.max(e, c[0]); s = Math.min(s, c[1]); n = Math.max(n, c[1]); }
    else if (Array.isArray(c)) c.forEach(walk);
  };
  for (const f of features) walk(f?.geometry?.coordinates);
  return Number.isFinite(w) ? [w, s, e, n] : null;
};

// 3D building-damage view (MapLibre + deck.gl), downloaded only when opened.
const History3D = lazy(() => import('./history3d'));
// Year vs year view, downloaded only when opened.
const HistoryCompare = lazy(() => import('./history-compare'));

// Seconds each year stays on screen during playback, counted from when that year's data has arrived.
const HOLD_MS = 1800;
const DINS_START = 2013;

// What each layer has for the year on screen. Years and layers with nothing still play; they say so, with the reason.
function YearStatus({ year, fireData, perimError, dinsSummary }: { year: number; fireData: any; perimError: boolean; dinsSummary: Record<string, any> }) {
  let fires: string, firesNone = false;
  if (perimError) fires = `Couldn't load the fire outlines for ${year}. Playback moves on; pick ${year} again later.`;
  // fireData can still hold the previous year for a moment while this year loads: never pair it with this year's label
  else if (fireData == null || (fireData.features[0]?.properties?.YEAR_ != null && Number(fireData.features[0].properties.YEAR_) !== year)) fires = 'Loading\u2026';
  else if (!fireData.features.length) { fires = `No data found for ${year}: neither CAL FIRE nor NIFC mapped a fire that year.`; firesNone = true; }
  else {
    const acres = fireData.features.reduce((s: number, f: any) => s + (Number(f?.properties?.GIS_ACRES) || 0), 0);
    fires = `${fireData.features.length.toLocaleString()} fires, ${Math.round(acres).toLocaleString()} acres burned`;
  }
  let dmg: string, dmgNone = false;
  if (year < DINS_START) { dmg = `No data found for ${year}: CAL FIRE building inspections start in ${DINS_START}.`; dmgNone = true; }
  else if (!DINS_SUMMARY.has(year)) dmg = 'Loading\u2026';
  else {
    let total = 0, destroyed = 0;
    for (const v of damageIndex(dinsSummary).values()) { total += v.total; destroyed += v.destroyed; }
    if (!total) { dmg = `No data found for ${year}: no building inspections recorded.`; dmgNone = true; }
    else dmg = `${destroyed.toLocaleString()} destroyed of ${total.toLocaleString()} inspected`;
  }
  const row = (Icon: any, label: string, text: string, none: boolean) => (
    <li className="flex items-start gap-2">
      <Icon className="h-4 w-4 shrink-0 text-muted-foreground" style={{ marginTop: 2 }} aria-hidden="true" />
      <span><span className="font-medium">{label}:</span> <span className={none ? 'text-muted-foreground' : ''}>{text}</span></span>
    </li>
  );
  return (
    <ul className="space-y-1.5 text-sm" aria-live="polite" aria-label={`Data for ${year}`}>
      {row(Fire, 'Burned areas', fires, firesNone)}
      {row(House, 'Damaged buildings', dmg, dmgNone)}
    </ul>
  );
}

// Year caches shared by the 2D map and the 3D view. Simplified perimeters (/perimeters?simplify=1, ~0.13 MB gzip
// vs ~1.4 MB) are what 3D shows; full ones are what 2D draws. Requests in flight are shared.
type Perims = { feats: any[]; note: string | null };
const PERIMS_FULL = new Map<number, Perims>();
const PERIMS_SIMPLE = new Map<number, Perims>();
const PERIMS_INFLIGHT = new Map<string, Promise<Perims>>();
export function loadPerims(year: number, simple: boolean): Promise<Perims> {
  const cache = simple ? PERIMS_SIMPLE : PERIMS_FULL;
  const hit = PERIMS_FULL.get(year) ?? cache.get(year);
  if (hit) return Promise.resolve(hit);
  const key = `${year}:${simple ? 's' : 'f'}`;
  let p = PERIMS_INFLIGHT.get(key);
  if (!p) {
    p = apiFetch(`/history/perimeters?year=${year}${simple ? '&simplify=1' : ''}`)
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((data: any) => {
        const v = { feats: Array.isArray(data?.features) ? data.features : [], note: data?.note || null };
        cache.set(year, v);
        return v;
      })
      .finally(() => PERIMS_INFLIGHT.delete(key));
    PERIMS_INFLIGHT.set(key, p);
  }
  return p;
}
const DINS_SUMMARY = new Map<number, Record<string, any>>();
export function loadDinsSummary(year: number): Promise<Record<string, any>> {
  const hit = DINS_SUMMARY.get(year);
  if (hit) return Promise.resolve(hit);
  return apiFetch(`/history/dins?year=${year}&summary=1`)
    .then((r) => (r.ok ? r.json() : {}))
    .then((d: any) => { const sum = d?.inspection_summary || {}; DINS_SUMMARY.set(year, sum); return sum; });
}

// Fire size colors (outline legend below the map); shared with the compare maps.
export const colorForAcres = (acres: number): [number, number, number, number] => {
  if (acres >= 10000) return [139, 0, 0, 240];
  if (acres >= 1000) return [220, 38, 38, 240];
  if (acres >= 100) return [249, 115, 22, 240];
  return [234, 179, 8, 240];
};

// Historical fire perimeters overlay — mirrors the research page's
// `UnifiedResearchOverlay` pattern: a single GoogleMapsOverlay per map,
// data passed in as a prop (no internal fetch), layers rebuilt in one effect.
// Build a stable key for a fire feature (OBJECTID when present, otherwise
// composite of name/year/incident).
const keyFor = (p: any) => `${p?.OBJECTID ?? ''}-${p?.FIRE_NAME ?? ''}-${p?.YEAR_ ?? ''}-${p?.INC_NUM ?? ''}`;

// CAL FIRE CAUSE codes (FRAP perimeters schema).
const CAUSE_LABELS: Record<number, string> = {
  1: 'Lightning',
  2: 'Equipment Use',
  3: 'Smoking',
  4: 'Campfire',
  5: 'Debris Burning',
  6: 'Railroad',
  7: 'Arson',
  8: 'Playing with Fire',
  9: 'Miscellaneous',
  10: 'Vehicle',
  11: 'Powerline',
  12: 'Firefighter Training',
  13: 'Non-Firefighter Training',
  14: 'Unknown / Unidentified',
  15: 'Structure',
  16: 'Aircraft',
  17: 'Volcanic',
  18: 'Escaped Prescribed Burn',
  19: 'Illegal Alien Campfire',
};
const causeLabel = (v: any): string => {
  if (v == null || v === '') return '—';
  const n = Number(v);
  if (Number.isFinite(n) && CAUSE_LABELS[n]) return `${CAUSE_LABELS[n]} (${n})`;
  return String(v);
};

// --- Export helpers (selected-year fire perimeters) ---
// CSV is the attributes-only view (no geometry) for spreadsheet analysis;
// GeoJSON exports the raw FeatureCollection as-is for GIS tools.
const CSV_COLUMNS: { key: string; header: string }[] = [
  { key: 'FIRE_NAME', header: 'Fire Name' },
  { key: 'YEAR_', header: 'Year' },
  { key: 'GIS_ACRES', header: 'Acres' },
  { key: 'ALARM_DATE', header: 'Start Date' },
  { key: 'CONT_DATE', header: 'Containment Date' },
  { key: 'CAUSE', header: 'Cause' },
  { key: 'INC_NUM', header: 'Incident Number' },
];

const csvCell = (v: any): string => {
  const s = v == null ? '' : String(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

// FRAP ALARM_DATE / CONT_DATE arrive as epoch milliseconds — render them as
// ISO YYYY-MM-DD (locale-independent, sorts correctly in a spreadsheet)
// instead of dumping the raw timestamp.
const csvDate = (v: any): string => {
  if (v == null || v === '') return '';
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? String(v) : d.toISOString().slice(0, 10);
};

// Largest-first, matching the order used everywhere else on the page.
const featuresToCsv = (features: any[]): string => {
  const rows = features
    .slice()
    .sort((a, b) => (b.properties?.GIS_ACRES || 0) - (a.properties?.GIS_ACRES || 0))
    .map((f) => {
      const p = f.properties || {};
      return CSV_COLUMNS.map(({ key }) => {
        if (key === 'CAUSE') return csvCell(causeLabel(p.CAUSE));
        if (key === 'ALARM_DATE' || key === 'CONT_DATE') return csvCell(csvDate(p[key]));
        return csvCell(p[key]);
      }).join(',');
    });
  return [CSV_COLUMNS.map((c) => c.header).join(','), ...rows].join('\n');
};

const triggerDownload = (filename: string, mime: string, content: string) => {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
};

// Page-local layout rules. The compiled Tailwind CSS has no sm: utilities, so the
// in-map summary card's phone/desktop placement lives here: on phones it is a
// bottom sheet (scrolls inside, leaves the top of the map visible) instead of a
// 280 px column that covered the whole map.
const HISTORY_CSS = `
.history-map-card { position: absolute; left: 12px; right: 12px; bottom: 12px; max-height: 45%; z-index: 50; pointer-events: auto; }
@media (min-width: 640px) { .history-map-card { right: auto; top: 12px; width: 280px; max-height: none; } }
`;

const COARSE_POINTER = typeof window !== 'undefined' && !!window.matchMedia?.('(pointer: coarse)').matches;

// Normalise FRAP FIRE_NAME / DINS INCIDENTNAME for fuzzy matching.
// FRAP uses upper-case names sometimes with " FIRE" or "(COMPLEX)" suffix;
// DINS uses mixed case. Collapse to a comparable key.
// 3D index match key (2026-12-01): CAL FIRE's damage records and the perimeters spell names differently
// ("LNU Lightning Cmplx" vs "LNU LIGHTNING COMPLEX", "Saddleridge" vs "SADDLE RIDGE"); 77 of 334 never matched.
const key3d = (s: any): string => String(s || '').toUpperCase().replace(/\s*\([^)]*\)\s*$/, '')
  .replace(/\bCMPLX\b/g, 'COMPLEX').replace(/\b(FIRE|COMPLEX)\b/g, '').replace(/[^A-Z0-9]/g, '');

const normFireName = (s: any): string => String(s || '')
  .toUpperCase()
  .replace(/\s+FIRE\b/g, '')
  .replace(/\s*\([^)]*\)\s*$/g, '')
  .replace(/[^A-Z0-9]+/g, ' ')
  .trim();

type DamageTally = { total: number; destroyed: number; major: number; minor: number; affected: number; noDamage: number; other: number };
// Incident name -> damage breakdown, from CAL FIRE's per-incident inspection tally (counts undamaged and
// inaccessible inspections the map omits).
export const damageIndex = (dinsSummary: Record<string, { name: string; counts: Record<string, number> }>) => {
  const m = new Map<string, { total: number; destroyed: number; major: number; minor: number; affected: number; noDamage: number; other: number }>();
  for (const inc of Object.values(dinsSummary || {})) {
    const name = normFireName(inc.name);
    if (!name) continue;
    const cur = m.get(name) || { total: 0, destroyed: 0, major: 0, minor: 0, affected: 0, noDamage: 0, other: 0 };
    for (const [d, n] of Object.entries(inc.counts || {})) {
      cur.total += n;
      if (d.includes('Destroyed')) cur.destroyed += n;
      else if (d.includes('Major')) cur.major += n;
      else if (d.includes('Minor')) cur.minor += n;
      else if (d.includes('Affected')) cur.affected += n;
      else if (d.includes('No Damage')) cur.noDamage += n;
      else cur.other += n;
    }
    m.set(name, cur);
  }
  return m;
};

// Pre-2013 structure counts matched to a fire (data/structure_counts.py: ICS-209-PLUS, CAL FIRE Top 20).
type PreCounts = { rows: { destroyed: number; damaged: number | null; source: string }[]; sources: Record<string, { name: string; url?: string }> };

// The selected fire's details card: shared by the 2D map's in-map card and the 3D view's panel.
function FireDetails({ fire, damage, pre, onBack }: { fire: any; damage: DamageTally | null | undefined; pre: PreCounts | null; onBack: () => void }) {
  return (
    <>
      <div className="flex items-center gap-2">
        <Fire className="h-4 w-4 text-red-500 shrink-0" />
        <span className="font-bold text-base">{fire.FIRE_NAME || 'Unknown Fire'}</span>
      </div>
      <div className="space-y-1 text-xs">
        {fire.YEAR_ != null && <div><strong>Year:</strong> {fire.YEAR_}</div>}
        {fire.INC_NUM && <div><strong>Incident #:</strong> {fire.INC_NUM}</div>}
        {fire.GIS_ACRES != null && <div><strong>Acres:</strong> {Number(fire.GIS_ACRES).toLocaleString(undefined, { maximumFractionDigits: 1 })}</div>}
        {fire.AGENCY && <div><strong>Agency:</strong> {fire.AGENCY}</div>}
        {fire.UNIT_ID && <div><strong>Unit:</strong> {fire.UNIT_ID}</div>}
        {fire.SOURCE && <div><strong>Source:</strong> {fire.SOURCE}{fire.YEAR_SOURCE ? ` (year ${fire.YEAR_SOURCE})` : ''}</div>}
        {fire.ALARM_DATE && (
          <div><strong>Start:</strong> {fireStart(fire.ALARM_DATE)}</div>
        )}
        {fire.CONT_DATE && (
          <div><strong>Contained:</strong> {fireStart(fire.CONT_DATE)}</div>
        )}
        {fire.CAUSE != null && fire.CAUSE !== '' && <div><strong>Cause:</strong> {causeLabel(fire.CAUSE)}</div>}
        {fire.COMPLEX_NAME && <div><strong>Complex:</strong> {fire.COMPLEX_NAME}</div>}
      </div>
      {/* Per-fire DINS damage summary. CAL FIRE only inspects fires
          that destroyed structures, so a missing entry means the fire
          burned wildland with no buildings affected — that's the most
          common case in California. */}
      <div className="border-t" style={{ paddingTop: 8 }}>
        <div className="text-xs font-medium text-muted-foreground mb-1">{pre ? 'Buildings destroyed (reported counts)' : 'Buildings damaged (CAL FIRE inspections)'}</div>
        {fire.YEAR_ != null && Number(fire.YEAR_) < 2013 ? (
          pre ? (
        <div className="text-xs space-y-1" data-testid="pre2013-counts">
          {pre.rows.map((r, i) => (
            <div key={i}>
              <strong>{r.destroyed.toLocaleString()}</strong> destroyed{r.damaged ? <>, <strong>{r.damaged.toLocaleString()}</strong> damaged</> : null}
              {' '}<span className="text-muted-foreground">({pre.sources[r.source]?.url
                ? <a href={pre.sources[r.source].url} target="_blank" rel="noopener" className="underline">{pre.sources[r.source].name}</a>
                : pre.sources[r.source]?.name || r.source})</span>
            </div>
          ))}
          <div className="text-muted-foreground">Counts only: no building locations exist before 2013.</div>
        </div>
      ) : (
        <div className="text-xs text-muted-foreground">Building damage records start in 2013.</div>
      )
        ) : damage ? (
          <div className="text-xs space-y-1">
            <div><strong>{damage.total.toLocaleString()}</strong> buildings inspected</div>
            {damage.destroyed > 0 && <div className="text-red-800">• {damage.destroyed.toLocaleString()} destroyed (&gt;50%)</div>}
            {damage.major > 0 && <div className="text-orange-800">• {damage.major.toLocaleString()} major (25–50%)</div>}
            {damage.minor > 0 && <div className="text-yellow-800">• {damage.minor.toLocaleString()} minor (10–25%)</div>}
            {damage.affected > 0 && <div className="text-green-800">• {damage.affected.toLocaleString()} affected (1–10%)</div>}
            {damage.noDamage > 0 && <div className="text-blue-800">• {damage.noDamage.toLocaleString()} inspected, no damage</div>}
          </div>
        ) : (
          <div className="text-xs text-muted-foreground">No damaged buildings on record: this fire burned wildland.</div>
        )}
      </div>
      <button
        onClick={onBack}
        className="text-sm text-red-800 font-medium underline inline-flex items-center gap-1"
        style={{ minHeight: 44 }}
      >
        <ArrowLeft size={14} aria-hidden="true" /> Back to summary
      </button>
    </>
  );
}

const HistoricalFirePerimetersOverlay = memo(function HistoricalFirePerimetersOverlay({ fireData, selectedFire, onSelect, dinsSummary, loadError, enabled = true, preCounts = null }: { fireData: any; selectedFire: any; onSelect: (props: any | null) => void; dinsSummary: Record<string, { name: string; counts: Record<string, number> }>; loadError: boolean; enabled?: boolean; preCounts?: PreCounts | null }) {
  // Build incident-name → damage breakdown map (for the selected-fire card and
  // the year aggregate). Built from CAL FIRE's per-incident inspection tally,
  // which still counts undamaged/inaccessible inspections that the map omits.
  const damageByFire = useMemo(() => damageIndex(dinsSummary), [dinsSummary]);
  const yearDamageTotal = useMemo(() => {
    let total = 0; let destroyed = 0; let firesWithDamage = 0;
    for (const v of damageByFire.values()) {
      total += v.total; destroyed += v.destroyed;
      if (v.destroyed + v.major + v.minor + v.affected > 0) firesWithDamage += 1;
    }
    return { total, destroyed, firesWithDamage };
  }, [damageByFire]);
  const selectedFireDamage = selectedFire ? damageByFire.get(normFireName(selectedFire.FIRE_NAME)) : null;
  const map = useMap();
  const overlayRef = useRef<GoogleMapsOverlay | null>(null);
  const onSelectRef = useRef(onSelect);
  useEffect(() => { onSelectRef.current = onSelect; }, [onSelect]);
  // Keep the latest onSelect / selectedFire in refs so the deck.gl layer's
  // click handler and line-color accessor can read them without the layer
  // being rebuilt on every parent re-render.

  // Create the overlay ONCE per map, destroy only on unmount.
  useEffect(() => {
    if (!map) return;
    const deckOverlay = new GoogleMapsOverlay({ layers: [] });
    deckOverlay.setMap(map);
    overlayRef.current = deckOverlay;
    return () => {
      deckOverlay.setMap(null);
      deckOverlay.finalize();
      overlayRef.current = null;
    };
  }, [map]);

  // Rebuild layer ONLY when fireData changes — exactly the same contract the
  // research map's UnifiedResearchOverlay uses for its NIFC perimeter layer.
  // Selection is popup-only; no per-feature highlight = no layer rebuild on
  // click = no GeoJSON re-tessellation on the main thread = no freeze.
  useEffect(() => {
    const overlay = overlayRef.current;
    if (!overlay) return;
    if (!enabled || !fireData?.features?.length) {
      overlay.setProps({ layers: [] });
      return;
    }
    overlay.setProps({
      layers: [
        new GeoJsonLayer({
          id: 'historical-fire-perimeters',
          data: fireData,
          // pickable is deliberately FALSE. deck.gl's GPU picking pass on a
          // GeoJSON FeatureCollection with hundreds of MultiPolygons is the
          // last remaining freeze vector on this map — every repeatable hang
          // report has been on clicking a polygon. Selection is done via the
          // header dropdown, which is identical behaviour-wise to the research
          // map's navbar pick flow.
          pickable: true,
          stroked: true,
          filled: true,
          lineWidthMinPixels: 3,
          getLineWidth: 3,
          getLineColor: (f: any) => colorForAcres(f.properties.GIS_ACRES || 0),
          getFillColor: (f: any) => colorForAcres(f.properties.GIS_ACRES || 0),
          onClick: (info: any) => {
            if (info?.object?.properties) onSelectRef.current(info.object.properties);
          },
          updateTriggers: {
            getFillColor: [fireData.features.length],
            getLineColor: [fireData.features.length],
          },
        }),
      ],
    });
  }, [fireData, enabled]);

  // Render tooltips
  // Aggregate stats used when no individual fire is selected. Computed inline
  // because the parent already memoizes fireData per year; the per-render cost
  // here is one pass over fireData.features.
  let aggregate: { count: number; totalAcres: number; avgAcres: number; largest: any; year: number | null } = {
    count: 0, totalAcres: 0, avgAcres: 0, largest: null, year: null,
  };
  if (fireData?.features?.length) {
    let totalAcres = 0;
    let largest = fireData.features[0];
    for (const f of fireData.features) {
      const a = Number(f?.properties?.GIS_ACRES) || 0;
      totalAcres += a;
      if (a > (Number(largest?.properties?.GIS_ACRES) || 0)) largest = f;
    }
    const count = fireData.features.length;
    aggregate = {
      count,
      totalAcres,
      avgAcres: count > 0 ? Math.round(totalAcres / count) : 0,
      largest,
      year: largest?.properties?.YEAR_ ?? null,
    };
  }

  return (
    <>
      {/* Always-on left in-map info card (matches the Research map pattern).
          Aggregate stats when no fire is picked; specific fire info once a
          user clicks one or selects from the dropdown. */}
      <div className="history-map-card bg-white/95 backdrop-blur-sm rounded-xl shadow-lg border overflow-y-auto">
        <div className="p-4 text-sm space-y-3">
          {selectedFire ? (
            <>
              <FireDetails fire={selectedFire} damage={selectedFireDamage} pre={preCounts} onBack={() => onSelect(null)} />
            </>
          ) : (
            <>
              <div className="flex items-center gap-2">
                <Fire className="h-4 w-4 text-red-500 shrink-0" />
                <span className="font-bold text-base">All fires this year</span>
              </div>
              {loadError ? (
                <p className="text-xs text-red-800">
                  Couldn't load this year's fire perimeters. Check your connection, then pick another year and come back, or reload the page.
                </p>
              ) : fireData == null ? (
                // Still in-flight — fetch hasn't resolved yet.
                <p className="text-xs text-muted-foreground">Loading fire perimeters…</p>
              ) : aggregate.count === 0 ? (
                // Fetch resolved with zero features — the year genuinely had
                // no recorded fire perimeters above the min-acres threshold.
                // Previously we showed the same 'Loading…' message in both
                // states, which looked like an infinite spinner.
                <p className="text-xs text-muted-foreground">
                  No fire perimeters recorded for this year.
                </p>
              ) : (
                <>
                  <div className="space-y-1 text-xs">
                    <div><strong>Year:</strong> {aggregate.year ?? '—'}</div>
                    <div><strong>Total fires:</strong> {aggregate.count.toLocaleString()}</div>
                    <div><strong>Total acres:</strong> {Math.round(aggregate.totalAcres).toLocaleString()}</div>
                    <div><strong>Average size:</strong> {aggregate.avgAcres.toLocaleString()} ac</div>
                    <div className="border-t" style={{ paddingTop: 8 }}>
                      <div className="text-xs font-medium text-muted-foreground mb-1">Largest fire</div>
                      <div className="font-medium">{aggregate.largest?.properties?.FIRE_NAME || 'Unnamed'}</div>
                      <div className="text-xs text-muted-foreground">
                        {Math.round(Number(aggregate.largest?.properties?.GIS_ACRES) || 0).toLocaleString()} ac
                        {aggregate.largest?.properties?.CAUSE != null && aggregate.largest?.properties?.CAUSE !== '' ? ` · ${causeLabel(aggregate.largest.properties.CAUSE)}` : ''}
                      </div>
                    </div>
                  </div>
                  {yearDamageTotal.total > 0 && (
                    <div className="border-t" style={{ paddingTop: 8 }}>
                      <div className="text-xs font-medium text-muted-foreground mb-1">Buildings damaged</div>
                      <div className="text-xs">
                        <strong>{yearDamageTotal.destroyed.toLocaleString()}</strong> destroyed across <strong>{yearDamageTotal.firesWithDamage}</strong> {yearDamageTotal.firesWithDamage === 1 ? 'fire' : 'fires'}
                      </div>
                      <div className="text-xs text-muted-foreground mt-1">
                        {yearDamageTotal.total.toLocaleString()} buildings inspected by CAL FIRE (DINS)
                      </div>
                    </div>
                  )}
                  <p className="text-xs text-muted-foreground border-t" style={{ paddingTop: 8 }}>
                    Tap a fire on the map or pick one from the Fire list to see its details. Most California fires burn only wildland; a year's building losses usually come from 1 to 3 fires near towns.
                  </p>
                </>
              )}
            </>
          )}
        </div>
      </div>
    </>
  );
});

// DINS Damage Overlay Component — receives dinsData from the parent so the
// fetch happens once per year and is shared with the fire-info card.
const DINS_OPACITY = 0.85;
const DINS_RADIUS = 30;

// Only show a field when CAL FIRE actually recorded it (no "Year built: 0").
const known = (v: any) => v != null && v !== '' && v !== 0 && v !== 'Unknown';
const fireStart = (ms: any) => (ms ? new Date(ms).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' }) : '');

function DINSDamageOverlay({
  enabled,
  dinsData,
  fireCauseByName,
}: {
  enabled: boolean;
  dinsData: any[];
  fireCauseByName: Map<string, string>;
}) {
  const opacity = DINS_OPACITY;
  const radius = DINS_RADIUS;
  const map = useMap();
  const overlayRef = useRef<GoogleMapsOverlay | null>(null);
  const [hoveredStructure, setHoveredStructure] = useState<any>(null);
  const [selectedStructure, setSelectedStructure] = useState<any>(null);

  const getDamageColor = (damage: string, opacityVal: number): [number, number, number, number] => {
    const alpha = opacityVal * 255;
    if (damage?.includes('Destroyed')) return [220, 38, 38, alpha];
    if (damage?.includes('Major'))     return [249, 115, 22, alpha];
    if (damage?.includes('Minor'))     return [234, 179, 8,  alpha];
    if (damage?.includes('Affected'))  return [34, 197, 94,  alpha];
    if (damage?.includes('No Damage')) return [59, 130, 246, alpha];
    return [156, 163, 175, alpha];
  };

  // Create the overlay ONCE when the map is ready, destroy only on unmount
  useEffect(() => {
    if (!map) return;
    const deckOverlay = new GoogleMapsOverlay({ layers: [] });
    deckOverlay.setMap(map);
    overlayRef.current = deckOverlay;
    return () => {
      deckOverlay.setMap(null);
      deckOverlay.finalize();
      overlayRef.current = null;
    };
  }, [map]);

  // Update layers via setProps — reuses the same WebGL context, no leak
  useEffect(() => {
    if (!overlayRef.current) return;

    if (!enabled || dinsData.length === 0) {
      overlayRef.current.setProps({ layers: [] });
      return;
    }

    overlayRef.current.setProps({
      layers: [
        new ScatterplotLayer({
          id: 'dins-damage',
          data: dinsData,
          pickable: true,
          stroked: true,
          filled: true,
          radiusScale: 1,
          radiusMinPixels: 2,
          radiusMaxPixels: 50,
          lineWidthMinPixels: 1,

          getPosition: (d: any) => [d.properties.LONGITUDE, d.properties.LATITUDE],

          getRadius: (d: any) => {
            const damage = d.properties?.DAMAGE || '';
            if (damage.includes('Destroyed')) return radius * 2.5;
            if (damage.includes('Major'))     return radius * 2;
            if (damage.includes('Minor'))     return radius * 1.5;
            if (damage.includes('Affected'))  return radius * 1.25;
            return radius;
          },

          getFillColor: (d: any) => getDamageColor(d.properties?.DAMAGE || '', opacity),

          getLineColor: (d: any) => {
            if (hoveredStructure && d.properties?.OBJECTID === hoveredStructure.OBJECTID) {
              return [0, 255, 255, 255];
            }
            return [255, 255, 255, 200];
          },

          getLineWidth: (d: any) => {
            if (hoveredStructure && d.properties?.OBJECTID === hoveredStructure.OBJECTID) return 3;
            return 1;
          },

          onHover: (info: any) => {
            setHoveredStructure(info.object ? info.object.properties : null);
          },

          onClick: (info: any) => {
            if (info.object) setSelectedStructure(info.object.properties);
          },

          updateTriggers: {
            getFillColor: [opacity],
            getRadius: [radius],
            getLineColor: [hoveredStructure],
            getLineWidth: [hoveredStructure]
          }
        })
      ]
    });
  }, [dinsData, enabled, opacity, radius, hoveredStructure]);

  return (
    <>
      {hoveredStructure && !selectedStructure && (
        <div
          style={{
            position: 'absolute',
            top: '10px',
            left: '10px',
            backgroundColor: 'rgba(0, 0, 0, 0.85)',
            color: 'white',
            padding: '10px 14px',
            borderRadius: '6px',
            fontSize: '13px',
            zIndex: 1000,
            pointerEvents: 'none',
            maxWidth: '280px'
          }}
        >
          <div className="font-bold mb-1">{hoveredStructure.SITEADDRESS || [hoveredStructure.CITY, hoveredStructure.COUNTY].filter(Boolean).join(', ') || 'Address not recorded'}</div>
          <div className="text-xs">
            <div><strong>Damage:</strong> {hoveredStructure.DAMAGE}</div>
            <div><strong>Fire:</strong> {hoveredStructure.INCIDENTNAME} Fire{hoveredStructure.INCIDENTSTARTDATE ? ` (started ${fireStart(hoveredStructure.INCIDENTSTARTDATE)})` : ''}</div>
          </div>
        </div>
      )}

      {selectedStructure && (
        <div
          style={{
            position: 'absolute',
            top: '10px',
            right: '10px',
            zIndex: 1000,
            pointerEvents: 'auto',
            backgroundColor: 'white',
            padding: '16px',
            borderRadius: '8px',
            boxShadow: '0 2px 8px rgba(0,0,0,0.15)',
            // Fit inside the map frame (h-96, overflow hidden) so the bottom rows stay reachable.
            maxWidth: 'min(350px, calc(100% - 20px))',
            maxHeight: 'calc(100% - 20px)',
            overflowY: 'auto'
          }}
        >
          <button
            type="button"
            onClick={() => setSelectedStructure(null)}
            aria-label="Close structure details"
            className="text-gray-600 text-xl"
            style={{ position: 'absolute', top: 0, right: 0, width: 44, height: 44 }}
          >
            <X size={20} aria-hidden="true" />
          </button>
          <h3 className="font-bold text-base mb-3" style={{ paddingRight: 28 }}>{selectedStructure.SITEADDRESS || [selectedStructure.CITY, selectedStructure.COUNTY].filter(Boolean).join(', ') || 'Address not recorded'}</h3>
          <div className="space-y-2 text-sm">
            <div>
              <strong>Damage:</strong>{' '}
              <span className={
                selectedStructure.DAMAGE?.includes('Destroyed') ? 'text-red-800 font-bold' :
                selectedStructure.DAMAGE?.includes('Major') ? 'text-orange-800 font-bold' :
                selectedStructure.DAMAGE?.includes('Minor') ? 'text-yellow-800 font-bold' :
                selectedStructure.DAMAGE?.includes('Affected') ? 'text-green-800 font-bold' :
                'text-gray-800 font-bold'
              }>
                {selectedStructure.DAMAGE}
              </span>
            </div>
            <div><strong>Damaged by:</strong> {selectedStructure.INCIDENTNAME} Fire{selectedStructure.INCIDENTSTARTDATE ? `, started ${fireStart(selectedStructure.INCIDENTSTARTDATE)}` : ''}</div>
            {fireCauseByName.get(normFireName(selectedStructure.INCIDENTNAME)) && (
              <div><strong>Fire cause:</strong> {fireCauseByName.get(normFireName(selectedStructure.INCIDENTNAME))}</div>
            )}
            {known(selectedStructure.WHATDIDFIRESTARTFROM) && <div><strong>How fire reached it:</strong> {selectedStructure.WHATDIDFIRESTARTFROM}</div>}
            {known(selectedStructure.WHEREFIRESTARTEDONSTRUCTURE) && <div><strong>Where it ignited:</strong> {selectedStructure.WHEREFIRESTARTEDONSTRUCTURE}</div>}
            {known(selectedStructure.DEFENSIVEACTIONS) && <div><strong>Defense actions:</strong> {selectedStructure.DEFENSIVEACTIONS}</div>}
            {known(selectedStructure.STRUCTURETYPE) && <div><strong>Structure:</strong> {selectedStructure.STRUCTURETYPE}</div>}
            {known(selectedStructure.YEARBUILT) && <div><strong>Year built:</strong> {selectedStructure.YEARBUILT}</div>}
            {selectedStructure.CITY && <div><strong>City:</strong> {selectedStructure.CITY}</div>}
            {selectedStructure.COUNTY && <div><strong>County:</strong> {selectedStructure.COUNTY}</div>}
            <div className="text-xs text-muted-foreground" style={{ paddingTop: 4 }}>Source: CAL FIRE Damage Inspection (DINS)</div>
          </div>
        </div>
      )}
    </>
  );
}

export function History() {
  // Default to the most recent *complete* fire year (current year − 1) so the
  // map opens on a year that actually has full CAL FIRE records.
  const [selectedYear, setSelectedYear] = useState<number>(new Date().getFullYear() - 1);
  const [show3d, setShow3d] = useState(false);
  // View: one year (default), play a range of years, or compare two years side by side.
  const [mode, setMode] = useState<'year' | 'range' | 'compare'>('year');
  const [rangeFrom, setRangeFrom] = useState<number>(() => new Date().getFullYear() - 11);
  const [rangeTo, setRangeTo] = useState<number>(() => new Date().getFullYear() - 1);
  const [playing, setPlaying] = useState(false);
  const lo = Math.min(rangeFrom, rangeTo), hi = Math.max(rangeFrom, rangeTo); // either order: plays from the earlier year
  // DINS structures for the selected year — fetched ONCE here and shared with
  // both overlays plus the fire info card (so the per-fire damage breakdown
  // doesn't trigger a duplicate fetch).
  const [dinsData, setDinsData] = useState<any[]>([]);
  const [dinsSummary, setDinsSummary] = useState<Record<string, any>>({});
  const [dinsCount, setDinsCount] = useState<number | null>(null);
  // In 3D only the per-incident tally is needed (fire card): /dins?summary=1 (a few KB) instead of the ~1.3 MB
  // point layer, which loads when the page goes back to 2D. Tallies are cached per year (and preloaded for ±1).
  const dinsFullYear = useRef<number | null>(null);
  useEffect(() => {
    if (!selectedYear || selectedYear < 2013) {
      setDinsData([]);
      setDinsSummary({});
      setDinsCount(0);
      dinsFullYear.current = selectedYear;
      return;
    }
    let cancelled = false;
    if (show3d) {
      const hit = DINS_SUMMARY.get(selectedYear);
      if (hit) setDinsSummary(hit);
      else loadDinsSummary(selectedYear).then((sum) => { if (!cancelled) setDinsSummary(sum); });
      return () => { cancelled = true; };
    }
    if (dinsFullYear.current === selectedYear) return;
    setDinsCount(null);
    setDinsData([]);
    apiFetch(`/history/dins?year=${selectedYear}`)
      .then((r) => (r.ok ? r.json() : { features: [] }))
      .then((data: any) => {
        if (cancelled) return;
        const feats = data?.features || [];
        dinsFullYear.current = selectedYear;
        DINS_SUMMARY.set(selectedYear, data?.inspection_summary || {});
        setDinsData(feats);
        setDinsSummary(data?.inspection_summary || {});
        setDinsCount(feats.length);
      })
      .catch((e) => {
        if (cancelled) return;
        console.error('DINS fetch failed for year', selectedYear, e);
        setDinsData([]);
        setDinsCount(0);
      });
    return () => { cancelled = true; };
  }, [selectedYear, show3d]);
  const selectedYears = [selectedYear]; // kept as an array locally so the existing overlay contract still works
  const mapTypeId: 'roadmap' = 'roadmap';
  const [searchQuery, setSearchQuery] = useState("");
  const [focusedFireKey, setFocusedFireKey] = useState<string | null>(null);
  const [selectedFire, setSelectedFire] = useState<any>(null);
  const [yearNote, setYearNote] = useState<string | null>(null); // e.g. a year with no mapped fires in any source
  const [perimError, setPerimError] = useState(false);

  // 3D view: which fires have footprint data, and the camera to open at.
  const toggle3dRef = useRef<HTMLButtonElement | null>(null);
  const [footprintIndex, setFootprintIndex] = useState<(FootprintFire & { counts?: Record<string, number> })[]>([]);
  useEffect(() => {
    apiFetch('/history/footprints/index?v=2')  // bump v when the index format changes (browsers cache it 1 h)
      .then((r) => (r.ok ? r.json() : { fires: [] }))
      .then((d: any) => setFootprintIndex(Array.isArray(d?.fires) ? d.fires : []))
      .catch(() => setFootprintIndex([]));
  }, []);
  // The selected fire's 3D-index entry (null when CAL FIRE inspected none of its buildings, e.g. Garnet 2025).
  const fire3d = useMemo(() => {
    if (!selectedFire) return null;
    const year = Number(selectedFire.YEAR_ ?? selectedYear);
    const sameYear = footprintIndex.filter((f) => f.year === year);
    if (!sameYear.length) return null;
    const k = key3d(selectedFire.FIRE_NAME);
    // By name first; else by the perimeters that actually contain the fire's inspected buildings (index
    // `perimeters`, built from the DINS points): complexes are split in the perimeter data (LNU 2020 =
    // Hennessey + Walbridge), and bounding boxes matched unrelated neighbours.
    return sameYear.find((f) => key3d(f.name) === k)
      || sameYear.find((f) => ((f as any).perimeters as string[] | undefined)?.some((n) => key3d(n) === k))
      || null;
  }, [selectedFire, selectedYear, footprintIndex]);
  // 3D shows the whole year (every inspected building + every perimeter); it works for any year with mapped fires.
  const yearHas3d = footprintIndex.some((f) => f.year === selectedYear);
  const open3d = () => setShow3d(true);
  const close3d = useCallback(() => { setShow3d(false); requestAnimationFrame(() => toggle3dRef.current?.focus()); }, []);
  useEffect(() => {
    if (!show3d) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') close3d(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [show3d, close3d]);

  // Display controls — both layers independently toggleable; DINS off by default
  // (30k+ points; user opts in). Perimeters always render filled at full opacity.
  const [showPerimeters, setShowPerimeters] = useState(true);
  const [showDins, setShowDins] = useState(false);
  const [fireData, setFireData] = useState<any>(null); // Filtered features for the selected year
  // The year's perimeters for the 3D view (already loaded for the 2D map); the selected fire's own perimeter(s)
  // flagged `_main` so they draw emphasized. Matched the same way as fire3d: by name, else the index's `perimeters`.
  const [fullTick, setFullTick] = useState(0);
  const perims3d = useMemo(() => {
    if (!fireData?.features?.length) return [];
    const keys = new Set<string>(selectedFire ? [key3d(selectedFire.FIRE_NAME), ...(((fire3d as any)?.perimeters as string[] | undefined) || []).map(key3d)] : []);
    const full = keys.size ? PERIMS_FULL.get(selectedYear)?.feats : undefined;
    const fullGeom = full && full !== fireData.features ? new Map(full.map((f: any) => [keyFor(f.properties || {}), f.geometry])) : null;
    return fireData.features.map((f: any) => {
      const main = keys.has(key3d(f.properties?.FIRE_NAME));
      return { ...f, geometry: (main && fullGeom?.get(keyFor(f.properties || {}))) || f.geometry, properties: { ...f.properties, _main: main } };
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fireData, fire3d, selectedFire, fullTick]);
  // A fire picked in 3D gets its full-detail outline (the year's full perimeters, fetched once in the background).
  useEffect(() => {
    if (!show3d || !selectedFire || PERIMS_FULL.has(selectedYear)) return;
    let cancelled = false;
    loadPerims(selectedYear, false).then(() => { if (!cancelled) setFullTick((t) => t + 1); }).catch(() => {});
    return () => { cancelled = true; };
  }, [show3d, selectedFire, selectedYear]);
  const can3d = (fireData?.features?.length ?? 0) > 0 || yearHas3d;
  const reason3d = can3d ? null : `No fires are mapped for ${selectedYear}, so there is nothing to show in 3D.`;
  // The 3D view's focus: the selected fire (if it belongs to the year shown), flown to and emphasized.
  const focus3d = useMemo<Focus3D | null>(() => {
    if (!selectedFire || Number(selectedFire.YEAR_) !== selectedYear) return null;
    const name = fire3d?.name || String(selectedFire.FIRE_NAME || 'Unnamed').toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
    return { key: keyFor(selectedFire), name, fireId: fire3d?.id ?? null, bbox: bboxOfFeatures(perims3d.filter((f: any) => f.properties._main)) };
  }, [selectedFire, selectedYear, fire3d, perims3d]);
  // Fire-level structure counts before DINS (1999-2012 ICS-209-PLUS, CAL FIRE Top 20): fetched once, only when a
  // pre-2013 fire is opened; matched by name + year, and by the report's origin point lying near the perimeter.
  const [structureCounts, setStructureCounts] = useState<{ sources: PreCounts['sources']; fires: any[] } | null>(null);
  const needsCounts = !!selectedFire && Number(selectedFire.YEAR_) < 2013;
  useEffect(() => {
    if (!needsCounts || structureCounts) return;
    apiFetch('/history/structure-counts').then((r) => (r.ok ? r.json() : null)).then((d) => d && setStructureCounts(d)).catch(() => {});
  }, [needsCounts, structureCounts]);
  const preCounts = useMemo<PreCounts | null>(() => {
    if (!needsCounts || !structureCounts) return null;
    const k = key3d(selectedFire.FIRE_NAME); const y = Number(selectedFire.YEAR_);
    const feat = (fireData?.features || []).find((f: any) => keyFor(f.properties || {}) === keyFor(selectedFire));
    const bb = feat ? bboxOfFeatures([feat]) : null;
    const near = (r: any) => r.lat == null || !bb || (r.lon >= bb[0] - 0.25 && r.lon <= bb[2] + 0.25 && r.lat >= bb[1] - 0.25 && r.lat <= bb[3] + 0.25);
    const rows = structureCounts.fires.filter((r: any) => r.year === y && key3d(r.name) === k && near(r));
    return rows.length ? { rows, sources: structureCounts.sources } : null;
  }, [needsCounts, structureCounts, selectedFire, fireData]);
  const damage3d = useMemo(() => damageIndex(dinsSummary), [dinsSummary]);
  // Fire name -> FRAP-recorded cause, so a damaged structure's popup can say what
  // started the fire that damaged it.
  const fireCauseByName = useMemo(() => {
    const m = new Map<string, string>();
    for (const f of fireData?.features || []) {
      const p = f?.properties || {};
      const n = normFireName(p.FIRE_NAME);
      if (n && p.CAUSE != null && p.CAUSE !== '') m.set(n, causeLabel(p.CAUSE));
    }
    return m;
  }, [fireData]);
  const [allFeatures, setAllFeatures] = useState<any[] | null>(null); // Full dataset, loaded once
  const [availableYears, setAvailableYears] = useState<number[]>([]); // Derived from loaded data
  // Prefetch on idle so opening 3D is instant: the 3D chunk, and the selected year's points (~0.1-0.2 MB);
  // in 3D also the neighbouring years, so stepping through years is instant.
  useEffect(() => {
    if (!yearHas3d && !show3d) return;
    const run = () => {
      const near = show3d ? [selectedYear - 1, selectedYear + 1].filter((y) => availableYears.includes(y)) : [];
      import('./history3d').then((m) => {
        for (const y of [selectedYear, ...near]) if (footprintIndex.some((f) => f.year === y)) m.loadYearPoints(y).catch(() => {});
      }).catch(() => {});
      for (const y of near) {
        loadPerims(y, true).catch(() => {});
        if (y >= 2013) loadDinsSummary(y).catch(() => {});
      }
    };
    const w = window as any;
    const id = w.requestIdleCallback ? w.requestIdleCallback(run, { timeout: 4000 }) : window.setTimeout(run, 1500);
    return () => (w.cancelIdleCallback ? w.cancelIdleCallback(id) : window.clearTimeout(id));
  }, [selectedYear, yearHas3d, show3d, availableYears, footprintIndex]);
  const [showYearDropdown, setShowYearDropdown] = useState(false);
  const [loadingYears, setLoadingYears] = useState(false);

  // Memoize the fire-dropdown options so the heavy sort doesn't re-run on
  // every state change. Declared AFTER fireData to avoid a TDZ ReferenceError.
  const fireOptions = useMemo(() => {
    const feats = (fireData?.features || []).slice();
    feats.sort((a: any, b: any) => (b.properties?.GIS_ACRES || 0) - (a.properties?.GIS_ACRES || 0));
    return feats.map((f: any) => {
      const p = f.properties || {};
      const key = keyFor(p);
      const name = p.FIRE_NAME || 'Unnamed';
      const acres = p.GIS_ACRES ? Math.round(p.GIS_ACRES).toLocaleString() : '?';
      return { key, label: `${name} · ${acres} ac` };
    });
  }, [fireData]);

  const handleOverlaySelect = useCallback((props: any | null) => {
    setSelectedFire(props);
    setFocusedFireKey(props ? `${props.OBJECTID ?? ''}-${props.FIRE_NAME ?? ''}-${props.YEAR_ ?? ''}-${props.INC_NUM ?? ''}` : null);
  }, []);

  const hasFeatures = (fireData?.features?.length ?? 0) > 0;

  const handleExportCsv = useCallback(() => {
    const features: any[] = fireData?.features || [];
    if (!features.length) return;
    triggerDownload(`firescope-history-${selectedYear}.csv`, 'text/csv;charset=utf-8', featuresToCsv(features));
  }, [fireData, selectedYear]);

  const handleExportGeoJson = useCallback(() => {
    if (!fireData?.features?.length) return;
    triggerDownload(`firescope-history-${selectedYear}.geojson`, 'application/geo+json', JSON.stringify(fireData));
  }, [fireData, selectedYear]);

  // Memoize the option list JSX — 400+ <option> children would otherwise
  // re-reconcile on every parent render, including selection state changes.
  const quickStats = useMemo(() => {
    const feats: any[] = fireData?.features || [];
    if (feats.length === 0) return null;
    let largest = feats[0];
    for (const f of feats) {
      if ((f.properties?.GIS_ACRES || 0) > (largest.properties?.GIS_ACRES || 0)) largest = f;
    }
    return { largest };
  }, [fireData]);

  const fireOptionElements = useMemo(
    () => fireOptions.map((o: { key: string; label: string }) => (
      <option key={o.key} value={o.key}>{o.label}</option>
    )),
    [fireOptions]
  );

  const [stats, setStats] = useState({
    totalFires: 0,
    totalAcres: 0,
    yearRange: '',
    averageSize: 0,
  });

  // 1. Populate the year dropdown from the backend (CAL FIRE FRAP covers 1878→present).
  //    The trimmed static file we used to load only had 2024-2025; the backend
  //    proxy returns the full historical range with 30-min server-side caching.
  useEffect(() => {
    setLoadingYears(true);
    apiFetch('/history/perimeters/years')
      .then((r) => r.ok ? r.json() : null)
      .then((data: any) => {
        const years: number[] = Array.isArray(data?.years) ? data.years : [];
        if (years.length) {
          setAvailableYears(years);
          const minY = years[years.length - 1];
          const maxY = years[0];
          setStats((s) => ({ ...s, yearRange: minY === maxY ? `${minY}` : `${minY}-${maxY}` }));
          setSelectedYear((y) => (years.includes(y) ? y : years[0]));
        }
      })
      .catch((e) => console.warn('Year list fetch failed:', e))
      .finally(() => setLoadingYears(false));
  }, []);

  // 2. When the year changes, fetch THAT year's perimeters from the backend.
  //    Per-year cache so flipping back and forth between years you've already
  //    viewed is instant. Backend caches each (year, min_acres) for 30 min,
  //    so cold years still come in fast on subsequent dashboard loads.
  const appliedRef = useRef<any[] | null>(null);
  const applyPerims = useCallback((feats: any[], note: string | null) => {
    if (appliedRef.current === feats) return;  // same data: no re-render, no 3D re-tessellation
    appliedRef.current = feats;
    setPerimError(false);
    setYearNote(note);
    setAllFeatures(feats);
    setFireData({ type: 'FeatureCollection', features: feats });
    const totalFires = feats.length;
    const totalAcres = feats.reduce((sum: number, f: any) => sum + (f.properties?.GIS_ACRES || 0), 0);
    setStats((s) => ({
      ...s,
      totalFires,
      totalAcres: Math.round(totalAcres),
      averageSize: totalFires > 0 ? Math.round(totalAcres / totalFires) : 0,
    }));
  }, []);
  useEffect(() => {
    const year = selectedYears[0];
    if (!year) return;
    // Show what is cached at once (full, else simplified); 2D then upgrades to full detail, 3D stays light.
    const cached = PERIMS_FULL.get(year) ?? PERIMS_SIMPLE.get(year);
    if (cached) applyPerims(cached.feats, cached.note);
    if (PERIMS_FULL.has(year) || (show3d && cached)) return;

    let cancelled = false;
    if (!cached) {
      // Clear the previous year so the card shows "Loading" rather than the old
      // year's numbers (or a false "no perimeters") while this year loads.
      appliedRef.current = null;
      setAllFeatures(null);
      setFireData(null);
      setPerimError(false);
    }
    loadPerims(year, show3d)
      .then((p) => { if (!cancelled) applyPerims(p.feats, p.note); })
      .catch((e) => {
        if (cancelled) return;
        console.warn(`Perimeters for ${year} failed:`, e);
        if (!cached) setPerimError(true);
      });

    return () => { cancelled = true; };
  }, [selectedYear, show3d, applyPerims]);

  // Playback: each year stays until its data has arrived (or failed), then HOLD_MS more; stops after the last year.
  useEffect(() => {
    if (!playing) return;
    const y = selectedYear;
    if (y < lo || y > hi) { setSelectedYear(lo); return; }
    let off = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    if (y < hi) loadPerims(y + 1, false).catch(() => {}); // warm the next year so the step is quick
    Promise.allSettled([loadPerims(y, false), y >= DINS_START ? loadDinsSummary(y) : null]).then(() => {
      if (!off) timer = setTimeout(() => (y >= hi ? setPlaying(false) : setSelectedYear(y + 1)), HOLD_MS);
    });
    return () => { off = true; clearTimeout(timer); };
  }, [playing, selectedYear, lo, hi]);
  const togglePlay = () => {
    if (playing) { setPlaying(false); return; }
    if (show3d) close3d();
    if (selectedYear < lo || selectedYear >= hi) setSelectedYear(lo); // start over from the earlier year
    setPlaying(true);
  };
  const pickMode = (m: 'year' | 'range' | 'compare') => { setPlaying(false); if (show3d) close3d(); setMode(m); };

  // Legacy filter pass kept for code paths that still expect allFeatures to be present.
  // No-op now that the per-year fetch above sets fireData directly.
  useEffect(() => {
    if (!allFeatures) return;
    const features = selectedYears.length
      ? allFeatures.filter((f) => selectedYears.includes(Number(f?.properties?.YEAR_)))
      : allFeatures;
    // Act only on a real partial filter. All kept = fireData already holds these; none kept = a stale pass (the
    // year just changed and allFeatures still holds the previous year's), which used to blank the map for a render.
    if (features.length === allFeatures.length || features.length === 0) return;
    setFireData({ type: 'FeatureCollection', features });
    const totalFires = features.length;
    const totalAcres = features.reduce((sum: number, f: any) => sum + (f.properties?.GIS_ACRES || 0), 0);
    setStats((s) => ({
      ...s,
      totalFires,
      totalAcres,
      averageSize: totalFires > 0 ? Math.round(totalAcres / totalFires) : 0,
    }));
  }, [selectedYear, allFeatures]);

  // Close dropdown when clicking outside
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      const target = event.target as HTMLElement;
      if (showYearDropdown && !target.closest('.year-filter-dropdown')) {
        setShowYearDropdown(false);
      }
    };

    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [showYearDropdown]);

  return (
    <div className="space-y-6">
      <style>{HISTORY_CSS}</style>
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold mb-2">Historical Wildfire Data</h1>
          <p className="text-muted-foreground">
            Where California wildfires burned each year, how big they were, and which ones damaged homes{stats.yearRange ? ` (${stats.yearRange})` : ''}.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={handleExportCsv} disabled={!hasFeatures} style={{ minHeight: 44 }} title="Spreadsheet of this year's fires: name, acres, dates, cause">
            <DownloadSimple className="h-4 w-4 mr-2" />
            Export CSV
          </Button>
          <Button variant="outline" onClick={handleExportGeoJson} disabled={!hasFeatures} style={{ minHeight: 44 }} title="This year's fire perimeters as GeoJSON for GIS tools">
            <DownloadSimple className="h-4 w-4 mr-2" />
            Export GeoJSON
          </Button>
        </div>
      </div>

      {/* Statistics Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-2">
              <Fire className="h-5 w-5 text-orange-500" />
              <div>
                <div className="text-2xl font-bold">{stats.totalFires.toLocaleString()}</div>
                <div className="text-sm text-muted-foreground">
                  Fires mapped in {selectedYear}
                </div>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-2">
              <TrendUp className="h-5 w-5 text-red-500" />
              <div>
                <div className="text-2xl font-bold" title={`${Math.round(stats.totalAcres).toLocaleString()} acres`}>{stats.totalAcres >= 1000000 ? `${(stats.totalAcres / 1000000).toFixed(2)}M` : Math.round(stats.totalAcres).toLocaleString()}</div>
                <div className="text-sm text-muted-foreground">
                  Acres burned in {selectedYear}
                </div>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-2">
              <MapPin className="h-5 w-5 text-blue-500" />
              <div>
                <div className="text-2xl font-bold">{stats.averageSize.toLocaleString()}</div>
                <div className="text-sm text-muted-foreground">
                  Average fire size in {selectedYear} (acres)
                </div>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="pt-6">
            <div className="flex items-center gap-2">
              <Calendar className="h-5 w-5 text-green-500" />
              <div>
                <div className="text-2xl font-bold">{stats.yearRange}</div>
                <div className="text-sm text-muted-foreground">Years on record</div>
              </div>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Main Content */}
      <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
        {/* Map Container */}
        <div className="lg:col-span-3">
          <Card>
            <CardHeader>
              <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
                <CardTitle className="flex items-center gap-2">
                  <MapPin className="h-5 w-5" />
                  Historical Fire Perimeters Map
                </CardTitle>
                <div className="flex flex-wrap items-center gap-2">
                  {/* One View menu (owner 2026-12-03): Map, 3D view, Play years, Compare years. */}
                  <div className="flex items-center gap-2">
                    <span id="history-view-label" className="text-sm text-muted-foreground">View:</span>
                    <Select value={show3d ? '3d' : mode}
                      onValueChange={(v) => { if (v === '3d') { setPlaying(false); setMode('year'); open3d(); } else pickMode(v as 'year' | 'range' | 'compare'); }}>
                      <SelectTrigger ref={toggle3dRef} className="w-52" aria-labelledby="history-view-label"
                        aria-describedby={reason3d && !show3d ? 'history-3d-reason' : undefined} style={{ minHeight: 44 }}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {([['year', 'Map', MapTrifold], ['3d', '3D view', Cube], ['range', 'Play years', Play], ['compare', 'Compare years', Columns]] as const).map(([v, label, Icon]) => (
                          <SelectItem key={v} value={v} disabled={v === '3d' && !can3d && !show3d}>
                            <span className="inline-flex items-center gap-2"><Icon className="h-4 w-4" aria-hidden="true" />{label}</span>
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>

                  {mode !== 'compare' && (<>
                  {/* Fire-name dropdown — lists every fire for the selected year;
                      browser-native scroll after the first 6 options. Selecting a
                      fire pans the map to that polygon via focusedFireKey. */}
                  <div className="flex items-center gap-2 min-w-0" style={{ maxWidth: '100%' }}>
                    <label htmlFor="history-fire" className="text-sm text-muted-foreground shrink-0">Fire:</label>
                    <select
                      id="history-fire"
                      value={focusedFireKey || ""}
                      onChange={(e) => {
                        const key = e.target.value || null;
                        setFocusedFireKey(key);
                        if (!key) { setSelectedFire(null); return; }
                        const feats: any[] = fireData?.features || [];
                        const f = feats.find((ft: any) => keyFor(ft.properties || {}) === key);
                        setSelectedFire(f ? f.properties : null);
                      }}
                      size={1}
                      className="text-sm border rounded px-2 bg-background min-w-0"
                      // w-56 is not in the compiled CSS; without a width the native select grew to its longest fire name.
                      style={{ width: '16rem', maxWidth: '100%', minHeight: 44 }}
                    >
                      <option value="">All fires ({fireOptions.length})</option>
                      {fireOptionElements}
                    </select>
                  </div>
                  </>)}

                  {mode === 'year' && (<>
                  {/* Year Filter — shadcn Select with a fixed-height scrolling
                      popup so the list doesn't run off the page with 75+ years. */}
                  <div className="flex items-center gap-2">
                    <span id="history-year-label" className="text-sm text-muted-foreground">Year:</span>
                    <Select
                      value={String(selectedYear)}
                      onValueChange={(v) => setSelectedYear(Number(v))}
                    >
                      <SelectTrigger className="w-24" aria-labelledby="history-year-label" style={{ minHeight: 44 }}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent
                        style={{ maxHeight: '14rem' }}
                      >
                        {availableYears.map((y) => (
                          <SelectItem key={y} value={String(y)}>{y}</SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>

                  </>)}
                </div>
              </div>
              {reason3d && !show3d && (
                <p id="history-3d-reason" className="text-xs text-muted-foreground">{reason3d}</p>
              )}
            </CardHeader>
            <CardContent>
              {show3d && (
                <Suspense fallback={<div className="w-full h-96 rounded-lg border flex items-center justify-center text-sm text-muted-foreground" role="status">Loading 3D view…</div>}>
                  <History3D
                    year={selectedYear}
                    hasBuildings={yearHas3d}
                    perimeters={perims3d}
                    focus={focus3d}
                    onPickPerimeter={handleOverlaySelect}
                    fireCard={focus3d ? (
                      <FireDetails fire={selectedFire} damage={damage3d.get(normFireName(selectedFire.FIRE_NAME))} pre={preCounts} onBack={() => handleOverlaySelect(null)} />
                    ) : null}
                  />
                </Suspense>
              )}
              {/* Google Map — stays mounted under the 3D view so "Back to map" returns to the same place. */}
              <div className="w-full h-96 rounded-lg overflow-hidden border relative" style={show3d || mode === 'compare' ? { display: 'none' } : undefined}>
                {mode === 'range' && (
                  // The year on screen, large enough to read while the map changes; the status list below carries it for screen readers.
                  <span className="absolute rounded-md border bg-background/95 font-semibold tabular-nums shadow-sm"
                    style={{ top: 12, right: 12, zIndex: 2, padding: '2px 12px', fontSize: '2rem', lineHeight: 1.25 }} aria-hidden="true">{selectedYear}</span>
                )}
                <GoogleMap
                  style={{ width: '100%', height: '100%' }}
                  defaultCenter={{ lat: 36.7, lng: -119.8 }}
                  defaultZoom={6}
                  mapTypeId={mapTypeId}
                  // Touch screens: one finger scrolls the page, two fingers pan the map,
                  // so the map can't trap page scrolling on phones/tablets.
                  gestureHandling={COARSE_POINTER ? 'cooperative' : 'greedy'}
                  disableDefaultUI={true}
                >
                  {/* Fire Perimeters Layer — full FRAP geometry from the trimmed
                      static GeoJSON, filtered client-side by selected year. */}
                  {/* Always mounted (layers emptied when off) so its overlay is attached first and the
                      damaged-buildings overlay below always draws on top of the burn areas. Unmounting
                      re-attached it last, drawing burn areas over the buildings (2026-11-30). */}
                  {(
                    <HistoricalFirePerimetersOverlay
                      enabled={showPerimeters}
                      fireData={fireData}
                      selectedFire={selectedFire}
                      onSelect={handleOverlaySelect}
                      dinsSummary={dinsSummary}
                      loadError={perimError}
                      preCounts={preCounts}
                    />
                  )}
                  {/* Structure Damage (DINS) — sits on top of the perimeter
                      polygons so destroyed/damaged structure dots are visible
                      against the burn area. */}
                  <DINSDamageOverlay
                    enabled={showDins}
                    dinsData={dinsData}
                    fireCauseByName={fireCauseByName}
                  />
                </GoogleMap>
              </div>

              {mode === 'range' && !show3d && (
                <div className="mt-4 rounded-lg border p-4 space-y-3">
                  <div className="flex flex-wrap items-center gap-3">
                    {([['history-from', 'From', rangeFrom, setRangeFrom], ['history-to', 'To', rangeTo, setRangeTo]] as const).map(([id, label, v, set]) => (
                      <div key={id} className="flex items-center gap-2">
                        <span id={id} className="text-sm text-muted-foreground">{label}</span>
                        <Select value={String(v)} onValueChange={(x) => { setPlaying(false); set(Number(x)); }}>
                          <SelectTrigger className="w-24" aria-labelledby={id} style={{ minHeight: 44 }}><SelectValue /></SelectTrigger>
                          <SelectContent style={{ maxHeight: '14rem' }}>
                            {availableYears.map((y) => <SelectItem key={y} value={String(y)}>{y}</SelectItem>)}
                          </SelectContent>
                        </Select>
                      </div>
                    ))}
                    <Button type="button" onClick={togglePlay} style={{ minHeight: 44 }} aria-label={playing ? 'Pause' : `Play ${lo} to ${hi}`}>
                      {playing ? <Pause className="h-4 w-4 mr-2" aria-hidden="true" /> : <Play className="h-4 w-4 mr-2" aria-hidden="true" />}
                      {playing ? 'Pause' : 'Play'}
                    </Button>
                    <span className="text-sm text-muted-foreground">{hi - lo + 1} years, about 2 seconds each</span>
                  </div>
                  <div>
                    <input type="range" min={lo} max={hi} step={1} value={Math.min(hi, Math.max(lo, selectedYear))}
                      onChange={(e) => { setPlaying(false); setSelectedYear(Number(e.target.value)); }}
                      aria-label="Year" aria-valuetext={String(selectedYear)} className="w-full cursor-pointer"
                      style={{ minHeight: 44, accentColor: 'rgb(220, 38, 38)' }} />
                    <div className="flex justify-between text-xs text-muted-foreground tabular-nums"><span>{lo}</span><span>{hi}</span></div>
                  </div>
                  <YearStatus year={selectedYear} fireData={fireData} perimError={perimError} dinsSummary={dinsSummary} />
                </div>
              )}

              {mode === 'compare' && (
                <Suspense fallback={<div className="w-full h-72 rounded-lg border flex items-center justify-center text-sm text-muted-foreground" role="status">Loading the comparison…</div>}>
                  <HistoryCompare years={availableYears} coarse={COARSE_POINTER}
                    initialA={availableYears.includes(selectedYear - 1) ? selectedYear - 1 : selectedYear} initialB={selectedYear} />
                </Suspense>
              )}

              {/* Layer Controls */}
              <div className="mt-4 bg-gray-50 rounded-lg p-4 space-y-4" style={show3d || mode === 'compare' ? { display: 'none' } : undefined}>
                <div className="flex flex-wrap items-center gap-4">
                  <div className="flex items-center gap-2" style={{ minHeight: 44 }}>
                    <Switch id="layer-perim" checked={showPerimeters} onCheckedChange={setShowPerimeters} />
                    <label htmlFor="layer-perim" className="text-sm font-medium cursor-pointer">Burned areas (fire perimeters)</label>
                  </div>
                  <div className="flex items-center gap-2" style={{ minHeight: 44 }}>
                    <Switch id="layer-dins" checked={showDins} onCheckedChange={setShowDins} />
                    <label htmlFor="layer-dins" className="text-sm font-medium cursor-pointer">
                      Damaged buildings
                      {showDins && (
                        <span className="text-xs text-muted-foreground" style={{ marginLeft: 8 }}>
                          {selectedYear < 2013
                            ? '(coverage starts 2013)'
                            : dinsCount === null
                            ? '(loading…)'
                            : `(${dinsCount.toLocaleString()} buildings in ${selectedYear})`}
                        </span>
                      )}
                    </label>
                  </div>
                </div>

                <div className="border-t" style={{ paddingTop: 12 }}>
                  <h4 className="font-bold text-sm mb-2">Fire size (outline color)</h4>
                  <div className="grid grid-cols-2 gap-2 text-xs">
                    <div className="flex items-center gap-2"><div className="w-5 h-3 border border-white rounded" style={{ backgroundColor: 'rgb(234, 179, 8)' }} /><span>&lt;100 ac</span></div>
                    <div className="flex items-center gap-2"><div className="w-5 h-3 border border-white rounded" style={{ backgroundColor: 'rgb(249, 115, 22)' }} /><span>100–1k ac</span></div>
                    <div className="flex items-center gap-2"><div className="w-5 h-3 border border-white rounded" style={{ backgroundColor: 'rgb(220, 38, 38)' }} /><span>1k–10k ac</span></div>
                    <div className="flex items-center gap-2"><div className="w-5 h-3 border border-white rounded" style={{ backgroundColor: 'rgb(139, 0, 0)' }} /><span>10k+ ac</span></div>
                  </div>
                </div>

                {showDins && (
                  <div className="border-t" style={{ paddingTop: 12 }}>
                    <h4 className="font-bold text-sm mb-2">Building damage <span className="text-xs text-muted-foreground" style={{ fontWeight: 400 }}>(CAL FIRE inspections, 2013 to present)</span></h4>
                    <div className="grid grid-cols-2 gap-2 text-xs">
                      <div className="flex items-center gap-2"><div className="w-3 h-3 rounded-full" style={{ backgroundColor: 'rgb(220, 38, 38)' }} /><span>Destroyed (&gt;50%)</span></div>
                      <div className="flex items-center gap-2"><div className="w-3 h-3 rounded-full" style={{ backgroundColor: 'rgb(249, 115, 22)' }} /><span>Major (25–50%)</span></div>
                      <div className="flex items-center gap-2"><div className="w-3 h-3 rounded-full" style={{ backgroundColor: 'rgb(234, 179, 8)' }} /><span>Minor (10–25%)</span></div>
                      <div className="flex items-center gap-2"><div className="w-3 h-3 rounded-full" style={{ backgroundColor: 'rgb(34, 197, 94)' }} /><span>Affected (&gt;0–10%)</span></div>
                      <div className="flex items-center gap-2"><div className="w-3 h-3 rounded-full" style={{ backgroundColor: 'rgb(59, 130, 246)' }} /><span>No Damage</span></div>
                      <div className="flex items-center gap-2"><div className="w-3 h-3 rounded-full" style={{ backgroundColor: 'rgb(156, 163, 175)' }} /><span>Inaccessible</span></div>
                    </div>
                    <p className="text-xs text-muted-foreground mt-2">
                      Source: CAL FIRE Damage Inspection Program (POSTFIRE_MASTER_DATA_SHARE). 132,000+ structures statewide, 2013–present. Pre-2013 fires don't have DINS records.
                    </p>
                  </div>
                )}

                <p className="text-xs text-muted-foreground">
                  Tap or click a burned area for its details. Tap a damage dot for that building's address and what happened to it.
                </p>
              </div>
            </CardContent>
          </Card>
        </div>

        {/* Sidebar */}
        <div className="space-y-4">
          {/* Quick Stats */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Info className="h-5 w-5" />
                Quick Stats
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              {!quickStats ? (
                <p className="text-muted-foreground text-xs">{perimError ? "Couldn't load this year's fires." : fireData == null ? 'Loading this year’s fires…' : 'No fires recorded for this year.'}</p>
              ) : (
                <>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Largest Fire:</span>
                    <span className="font-medium text-right">
                      {quickStats.largest.properties?.FIRE_NAME || 'Unknown'} ({quickStats.largest.properties?.YEAR_})
                      <span className="block text-xs text-muted-foreground">{Math.round(quickStats.largest.properties?.GIS_ACRES || 0).toLocaleString()} ac</span>
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Peak Season:</span>
                    <span className="font-medium">July – October</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-muted-foreground">Counties in CA:</span>
                    <span className="font-medium">58</span>
                  </div>
                </>
              )}
            </CardContent>
          </Card>

          {/* Data Info */}
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Clock className="h-5 w-5" />
                Data Information
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              <p className="text-muted-foreground">
                Perimeters: CAL FIRE FRAP (full polygon geometry, 1878–present).<br />
                Structure damage: CAL FIRE DINS post-fire assessments (<strong>2013–present</strong>; older fires have no DINS records because the program didn't exist).
              </p>
              <p className="text-xs text-muted-foreground">
                Data range: <strong>{stats.yearRange || '—'}</strong> · Source files updated periodically; not live.
              </p>
              <div className="border-t" style={{ paddingTop: 8 }}>
                <div className="flex items-start gap-2">
                  <Warning className="h-4 w-4 text-orange-500 shrink-0" style={{ marginTop: 2 }} />
                  <p className="text-xs text-muted-foreground">
                    {yearNote ? <><strong>{yearNote}</strong> </> : null}
                    Every fire in CAL FIRE's record, plus fires found only in NIFC's interagency fire history. Fires never mapped by either agency cannot be shown.
                  </p>
                </div>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}