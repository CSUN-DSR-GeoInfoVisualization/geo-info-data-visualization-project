// Watch list: where to get ready first. Ranks forecast cells by peak Hot-Dry-Windy over the next 12 h,
// ties broken by the FireScope tier beneath, then by closeness to an active fire. Optional "my station"
// (USGS National Structures fire stations, see scripts/fetch_ca_fire_stations.py) limits it to a radius.
import { useEffect, useMemo, useState } from 'react';
import { MapPin, Crosshair, X } from '@phosphor-icons/react';
import type { OpsForecast } from '../lib/opsWeather';
import { compass } from '../lib/opsWeather';
import { rankCells, fromStation, speed, dangerClass, dangerScore, COUNTY_NAMES, type SpeedUnit, type WatchRow } from '../lib/opsField';
import type { Station } from './ops-layers';

type StationRow = [string, string, string, number, number];
let stationsPromise: Promise<StationRow[]> | null = null;
export const loadStations = () => (stationsPromise ??= import('../Data/ca-fire-stations.json').then((m: any) => (m.default ?? m).rows as StationRow[]));

const store = {
  get<T>(k: string, d: T): T { try { const v = localStorage.getItem(k); return v ? (JSON.parse(v) as T) : d; } catch { return d; } },
  set(k: string, v: unknown) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
};
export const useStored = <T,>(k: string, d: T) => {
  const [v, setV] = useState<T>(() => store.get(k, d));
  return [v, (x: T) => { setV(x); store.set(k, x); }] as const;
};

export function WatchList({ f, cellCounty, tierOf, fires, unit, station, setStation, radiusMi, setRadiusMi, onSelect }: {
  f: OpsForecast; cellCounty: string[]; tierOf: (c: string) => string; fires: { lon: number; lat: number }[]; unit: SpeedUnit;
  station: Station | null; setStation: (s: Station | null) => void; radiusMi: number; setRadiusMi: (r: number) => void;
  onSelect: (r: WatchRow) => void;
}) {
  const [county, setCounty] = useState('');
  const [limit, setLimit] = useState(10);
  const [q, setQ] = useState('');
  const [stations, setStations] = useState<StationRow[] | null>(null);
  const [geoErr, setGeoErr] = useState('');
  useEffect(() => { loadStations().then(setStations, () => setStations([])); }, []);

  const rows = useMemo(() => rankCells(f, cellCounty, tierOf, fires, station ? { station, radiusMi } : { county: county || undefined }),
    [f, cellCounty, tierOf, fires, station, radiusMi, county]);
  const matches = useMemo(() => {
    const s = q.trim().toLowerCase();
    if (!stations || s.length < 2) return [];
    return stations.filter((r) => r[0].toLowerCase().includes(s) || r[1].toLowerCase().includes(s)).slice(0, 8);
  }, [stations, q]);
  // place name: city of the nearest fire station (cheap, already loaded)
  const placeOf = (r: WatchRow) => {
    if (!stations?.length) return '';
    let best = stations[0], bd = Infinity;
    for (const s of stations) { const d = (s[3] - r.lat) ** 2 + (s[4] - r.lon) ** 2; if (d < bd) { bd = d; best = s; } }
    return best[1];
  };

  return (
    <section aria-label="Highest heat zones, next 12 hours" className="space-y-2">
      <h3 className="text-sm font-semibold">Highest heat zones, next 12 h</h3>
      <p className="text-xs text-muted-foreground">Priority: highest Hot-Dry-Windy in the next 12 hours; FireScope risk breaks ties, then closeness to an active fire.</p>

      <div className="space-y-1">
        <label htmlFor="ops-station-q" className="text-xs font-medium">My station</label>
        {station ? (
          <div className="flex min-h-11 items-center justify-between gap-2 rounded-md border bg-background px-3 text-sm">
            <span className="flex min-w-0 items-center gap-2"><MapPin size={16} weight="duotone" aria-hidden="true" className="shrink-0" />
              <span className="truncate">{station.name}{station.city ? `, ${station.city}` : ''}</span></span>
            <button type="button" onClick={() => setStation(null)} aria-label="Clear my station" className="grid h-11 w-11 shrink-0 place-items-center"><X size={16} weight="duotone" aria-hidden="true" /></button>
          </div>
        ) : (
          <>
            <div className="flex gap-2">
              <input id="ops-station-q" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search 3,174 California fire stations"
                className="min-h-11 w-full min-w-0 rounded-md border bg-background px-3 text-sm" autoComplete="off" />
              <button type="button" title="Use my location" aria-label="Use my location"
                onClick={() => { setGeoErr(''); navigator.geolocation?.getCurrentPosition((p) => setStation({ name: 'My location', lat: p.coords.latitude, lon: p.coords.longitude }), () => setGeoErr('Location unavailable; search for a station instead.')); }}
                className="grid h-11 w-11 shrink-0 place-items-center rounded-md border bg-background hover:bg-muted"><Crosshair size={18} weight="duotone" aria-hidden="true" /></button>
            </div>
            {geoErr && <p role="alert" className="text-xs text-red-700">{geoErr}</p>}
            {matches.length > 0 && (
              <ul role="listbox" aria-label="Matching fire stations" className="max-h-64 overflow-auto rounded-md border bg-background">
                {matches.map((s) => (
                  <li key={`${s[0]}${s[3]}`}>
                    <button type="button" role="option" aria-selected={false} onClick={() => { setStation({ name: s[0], city: s[1], county: s[2], lat: s[3], lon: s[4] }); setQ(''); }}
                      className="block min-h-11 w-full px-3 py-1.5 text-left text-sm hover:bg-muted">
                      {s[0]}<span className="block text-xs text-muted-foreground">{s[1]}{s[2] ? ` · ${s[2]} County` : ''}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </div>

      <div className="flex gap-2">
        {station ? (
          <label className="flex min-h-11 flex-1 items-center gap-2 text-sm">Within
            <select value={radiusMi} onChange={(e) => setRadiusMi(Number(e.target.value))} className="min-h-11 flex-1 rounded-md border bg-background px-2" aria-label="Radius around my station">
              {[15, 30, 60].map((r) => <option key={r} value={r}>{r} miles</option>)}
            </select>
          </label>
        ) : (
          <select value={county} onChange={(e) => { setCounty(e.target.value); setLimit(10); }} className="min-h-11 w-full rounded-md border bg-background px-2 text-sm" aria-label="Filter by county">
            <option value="">All California</option>
            {COUNTY_NAMES.map((c) => <option key={c} value={c}>{c} County</option>)}
          </select>
        )}
      </div>

      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">No forecast cells {station ? `within ${radiusMi} miles of this station` : 'in this county'} (the grid is 0.5°, about 55 km; small counties can fall between points).</p>
      ) : (
        <ol className="divide-y rounded-md border bg-background" data-testid="ops-watchlist">
          {rows.slice(0, limit).map((r, i) => {
            const place = placeOf(r);
            return (
              <li key={r.cell}>
                <button type="button" onClick={() => onSelect(r)} className="block min-h-11 w-full px-3 py-2 text-left text-sm hover:bg-muted">
                  <span className="flex items-baseline justify-between gap-2">
                    <span className="font-medium">{i + 1}. {r.county || 'California'}{place ? ` · near ${place}` : ''}</span>
                    {r.distMi != null && <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{fromStation(station!.lat, station!.lon, r.lat, r.lon)}</span>}
                  </span>
                  <span className="block text-xs tabular-nums text-muted-foreground">
                    {dangerClass(dangerScore(r.peakHdw, r.tier))?.label ?? 'Low'} fire danger at {f.times[r.peakHour]?.slice(11, 16)} (HDW {Math.round(r.peakHdw)}) · gusts {speed(r.gust, unit)} from {compass(r.gustFrom)}{r.tier ? ` · FireScope ${r.tier}` : ''}
                    {Number.isFinite(r.fireKm) && r.fireKm < 50 ? ` · ${Math.round(r.fireKm / 1.609344)} mi from an active fire` : ''}
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
      )}
      {rows.length > limit && (
        <button type="button" onClick={() => setLimit(limit + 10)} className="min-h-11 w-full rounded-md border bg-background text-sm hover:bg-muted">Show 10 more ({rows.length - limit} left)</button>
      )}
    </section>
  );
}
