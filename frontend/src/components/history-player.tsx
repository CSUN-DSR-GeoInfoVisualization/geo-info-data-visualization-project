// History "Play years": day by day across whole years, x1 to x5 speed, with the same layer tabs as the Risk Map.
// Fires grow from NASA FIRMS detections (clipped to their real perimeter), burn, then turn into burn scars at
// containment. Every layer says "No data found for <date>" with the reason when its record does not cover that day.
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useMap } from "@vis.gl/react-google-maps";
import { GoogleMapsOverlay } from "@deck.gl/google-maps";
import { GeoJsonLayer, PolygonLayer, ScatterplotLayer } from "@deck.gl/layers";
import { Fire, Planet, House, Warning, Lightning, Thermometer, Drop, Wind, CloudRain, Sun, Flame, Siren, Plugs, Cloud, Broadcast, Play, Pause } from "@phosphor-icons/react";
import { Button } from "./ui/button";
import { Switch } from "./ui/switch";

export type Growth = { year: number; fires: { id: string; name: string; acres: number; start: string; end: string; growth: boolean; steps: { d: string; area?: any; active: [number, number][] }[] }[] };
// Static History data (frontend/public/history-data, Netlify CDN): tiles.json, growth/<y>.json, redflag/<y>.json,
// weather/<var>_<y>.png (row = day of year, column = tile, 0 = no data, 1..levels) + weather/meta.json.
type Layer = { tiles: string[]; days?: Record<string, number[]>; px?: Uint8ClampedArray; width?: number; height?: number; levels?: number };
type Got<T> = { state: "loading" | "ok" | "none"; data?: T; reason?: string };

const GROWTH = new Map<number, Promise<Got<Growth>>>();
const LAYERS = new Map<string, Promise<Got<Layer>>>();
// A missing static file comes back as the site's index.html (SPA fallback), so anything that is not JSON/PNG means "none".
const getStatic = (path: string) => fetch(`/history-data/${path}`).then((r) => {
  const ct = r.headers.get("content-type") || "";
  if (!r.ok || ct.includes("text/html")) throw new Error("missing");
  return r;
});
const none = (reason: string) => ({ state: "none" as const, reason });
let TILES: Promise<string[]> | null = null;
const tilesList = () => (TILES ??= getStatic("tiles.json").then((r) => r.json()));
export const loadGrowth = (y: number) => {
  if (!GROWTH.has(y)) GROWTH.set(y, y < 2000 ? Promise.resolve(none("satellite fire detections start in November 2000"))
    : getStatic(`growth/${y}.json`).then(async (r) => ({ state: "ok" as const, data: (await r.json()) as Growth }), () => none("no daily growth record for this year")));
  return GROWTH.get(y)!;
};
const loadLayer = (name: string, y: number) => {
  const k = `${name}:${y}`;
  if (!LAYERS.has(k)) LAYERS.set(k, (async (): Promise<Got<Layer>> => {
    const from = name === "redflag" ? 2006 : 2000;
    if (y < from) return none(`this record starts in ${from}`);
    try {
      const tiles = await tilesList();
      if (name === "redflag") return { state: "ok", data: { tiles, days: (await (await getStatic(`redflag/${y}.json`)).json()).days } };
      const [meta, blob] = await Promise.all([getStatic("weather/meta.json").then((r) => r.json()), getStatic(`weather/${name}_${y}.png`).then((r) => r.blob())]);
      const bmp = await createImageBitmap(blob, { colorSpaceConversion: "none", premultiplyAlpha: "none" });
      const c = document.createElement("canvas"); c.width = bmp.width; c.height = bmp.height;
      const g = c.getContext("2d", { willReadFrequently: true })!; g.drawImage(bmp, 0, 0);
      const rgba = g.getImageData(0, 0, bmp.width, bmp.height).data, px = new Uint8ClampedArray(bmp.width * bmp.height);
      for (let i = 0; i < px.length; i++) px[i] = rgba[i * 4]; // grayscale: the red channel is the level
      return { state: "ok", data: { tiles, px, width: bmp.width, height: bmp.height, levels: meta.levels } };
    } catch { return none(`no record for ${y}`); }
  })());
  return LAYERS.get(k)!;
};

function useGot<T>(fn: () => Promise<Got<T>>, deps: any[]): Got<T> {
  const [g, setG] = useState<Got<T>>({ state: "loading" });
  useEffect(() => { let off = false; setG({ state: "loading" }); fn().then((v) => { if (!off) setG(v); }); return () => { off = true; }; }, deps); // eslint-disable-line react-hooks/exhaustive-deps
  return g;
}

// Layers, grouped like the Risk Map's tabs. kind: what draws it; from: first year with data; live: no archive exists.
type Def = { key: string; label: string; Icon: any; source: string; from?: number; kind: "growth" | "active" | "dins" | "redflag" | "grid" | "none"; reason?: string };
export const TABS: { tab: string; rows: Def[]; one?: boolean }[] = [
  { tab: "Fire", rows: [
    { key: "growth", label: "Fire growth & burn scars", Icon: Fire, source: "NASA FIRMS + CAL FIRE perimeters", kind: "growth" },
    { key: "active", label: "Active fire detections (that day)", Icon: Planet, source: "NASA FIRMS, Nov 2000 on", from: 2000, kind: "active" },
    { key: "dins", label: "Damaged buildings", Icon: House, source: "CAL FIRE damage inspections, 2013 on", from: 2013, kind: "dins" },
    { key: "redflag", label: "Red Flag Warnings", Icon: Warning, source: "NWS via Iowa Mesonet archive, 2006 on", from: 2006, kind: "redflag" },
    { key: "lightning", label: "Lightning", Icon: Lightning, source: "NOAA GLM / NEXRAD", kind: "none", reason: "lightning history is not on this map yet" },
  ] },
  { tab: "Weather", one: true, rows: [
    { key: "tmmx", label: "Max temperature", Icon: Thermometer, source: "gridMET daily, 2000 on", from: 2000, kind: "grid" },
    { key: "rmin", label: "Min humidity", Icon: Drop, source: "gridMET daily, 2000 on", from: 2000, kind: "grid" },
    { key: "vs", label: "Wind speed", Icon: Wind, source: "gridMET daily, 2000 on", from: 2000, kind: "grid" },
    { key: "pr", label: "Rain", Icon: CloudRain, source: "gridMET daily, 2000 on", from: 2000, kind: "grid" },
    { key: "vpd", label: "Drying power (VPD)", Icon: Sun, source: "gridMET daily, 2000 on", from: 2000, kind: "grid" },
  ] },
  { tab: "Fuel & danger", one: true, rows: [
    { key: "fm100", label: "100-hour fuel moisture", Icon: Drop, source: "gridMET daily, 2000 on", from: 2000, kind: "grid" },
    { key: "fm1000", label: "1000-hour fuel moisture", Icon: Drop, source: "gridMET daily, 2000 on", from: 2000, kind: "grid" },
    { key: "erc", label: "Energy Release Component", Icon: Flame, source: "USFS NFDRS via gridMET, 2000 on", from: 2000, kind: "grid" },
    { key: "bi", label: "Burning Index", Icon: Flame, source: "USFS NFDRS via gridMET, 2000 on", from: 2000, kind: "grid" },
  ] },
  { tab: "People & base", rows: [
    { key: "evac", label: "Evacuation zones", Icon: Siren, source: "Cal OES / Genasys", kind: "none", reason: "live feed only; past orders are not archived" },
    { key: "outages", label: "Power outages & shutoffs", Icon: Plugs, source: "Cal OES, PG&E, SCE", kind: "none", reason: "live feed only; no public archive" },
    { key: "smoke", label: "Smoke", Icon: Cloud, source: "NOAA HMS", kind: "none", reason: "not on this map yet" },
    { key: "stations", label: "Weather stations", Icon: Broadcast, source: "RAWS / ASOS", kind: "none", reason: "station history is not on this map yet" },
  ] },
];
const GRID_COLORS: Record<string, [[number, number, number], [number, number, number]]> = {
  tmmx: [[254, 240, 138], [185, 28, 28]], rmin: [[180, 83, 9], [191, 219, 254]], vs: [[224, 231, 255], [76, 29, 149]], pr: [[239, 246, 255], [30, 64, 175]],
  vpd: [[254, 249, 195], [194, 65, 12]], fm100: [[185, 28, 28], [187, 247, 208]], fm1000: [[185, 28, 28], [187, 247, 208]], erc: [[254, 249, 195], [127, 29, 29]], bi: [[254, 249, 195], [127, 29, 29]],
};
const mix = (a: number[], b: number[], t: number) => a.map((v, i) => Math.round(v + (b[i] - v) * t));
export const DEFAULT_ON: Record<string, boolean> = { growth: true, active: true };

const iso = (d: Date) => d.toISOString().slice(0, 10);
export const addDays = (s: string, n: number) => { const d = new Date(s + "T12:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return iso(d); };
export const prettyDay = (s: string) => new Date(s + "T12:00:00Z").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
const ms2day = (v: any) => (v ? iso(new Date(Number(v))) : null);
const dnum = (s: string) => Math.round(Date.parse(s + "T00:00:00Z") / 864e5); // days since 1970: the GPU filter's unit
const FOREVER = 1e6;
const NO_POINTS: [number, number][] = [];

// Built once per year: per fire its area steps, final shape, start and end; detections bucketed by day. Each tick then
// picks only what shows that day and reuses unchanged lists, so deck.gl redraws only what changed. Works without a GPU
// too (2026-12-03: a GPU day filter still pushed 2020's ~300k points through software rendering every frame).
type FireIdx = { id: string; start: number; end: number; steps: [number, any][]; final: any; grown: boolean };
function yearShapes(growth: Growth | undefined, perims: any[]) {
  const fires: FireIdx[] = []; const pointsByDay = new Map<number, [number, number][]>();
  const byId = new Map(perims.map((p) => [String(p.properties?.OBJECTID), p.geometry]));
  if (growth) {
    for (const fi of growth.fires) {
      const steps = fi.steps.filter((x) => x.area).map((x) => [dnum(x.d), x.area] as [number, any]);
      for (const x of fi.steps) { const k = dnum(x.d); const a = pointsByDay.get(k) ?? []; a.push(...x.active); pointsByDay.set(k, a); }
      const final = steps.length ? steps[steps.length - 1][1] : byId.get(fi.id);
      if (final) fires.push({ id: fi.id, start: dnum(fi.start), end: dnum(fi.end), steps, final, grown: steps.length > 0 });
    }
  } else {
    for (const p of perims) {
      const a = ms2day(p.properties?.ALARM_DATE), c = ms2day(p.properties?.CONT_DATE) || a;
      if (a && p.geometry) fires.push({ id: String(p.properties?.OBJECTID), start: dnum(a), end: dnum(c as string), steps: [], final: p.geometry, grown: false });
    }
  }
  return { fires, pointsByDay };
}
// Reuse the previous list while its key is unchanged, so deck.gl sees the same data and skips re-triangulating.
function useStable<T>(key: string, make: () => T): T {
  const ref = useRef<{ key: string; v: T } | null>(null);
  if (!ref.current || ref.current.key !== key) ref.current = { key, v: make() };
  return ref.current.v;
}
const BURN_FILL = (grown: boolean): [number, number, number, number] => (grown ? [249, 115, 22, 150] : [249, 115, 22, 70]);

// What each fire looks like on `day`: hidden, burning (area so far + today's detections), or a burn scar.
function fireState(day: string, growth: Growth | undefined, perims: any[]) {
  const burning: any[] = [], scars: any[] = [], active: [number, number][] = [];
  let acres = 0, newToday = 0, contained = 0;
  const seen = new Set<string>();
  for (const f of growth?.fires ?? []) {
    seen.add(f.id);
    if (day < f.start) continue;
    let area: any = null;
    for (const s of f.steps) { if (s.d > day) break; if (s.area) area = s.area; if (s.d === day) active.push(...s.active); }
    const perim = !area ? perims.find((p) => String(p.properties?.OBJECTID) === f.id)?.geometry : null;
    const geom = area || perim;
    if (f.start === day) newToday++;
    if (day > f.end) { acres += f.acres; contained++; }
    if (!geom) continue;
    (day <= f.end ? burning : scars).push({ type: "Feature", geometry: geom, properties: { name: f.name, growth: f.growth } });
  }
  if (!growth) { // no daily record (before Nov 2000): each fire's final outline from its start to containment
    for (const p of perims) {
      const a = ms2day(p.properties?.ALARM_DATE), c = ms2day(p.properties?.CONT_DATE) || a;
      if (!a || day < a) continue;
      if (day > (c as string)) { acres += Number(p.properties?.GIS_ACRES) || 0; contained++; }
      if (a === day) newToday++;
      (day <= (c as string) ? burning : scars).push({ ...p, properties: { ...p.properties, growth: false } });
    }
  }
  return { burning, scars, active, acres, newToday, contained };
}

// The day on screen lives outside React state, so a tick re-renders only the components that read it (useDay).
function dayStore(init: string) {
  let v = init; const subs = new Set<() => void>();
  return { get: () => v, set: (n: string) => { if (n !== v) { v = n; subs.forEach((f) => f()); } }, sub: (f: () => void) => { subs.add(f); return () => { subs.delete(f); }; } };
}
export const useDay = (p: { days: ReturnType<typeof dayStore> }) => useSyncExternalStore(p.days.sub, p.days.get);

export function usePlayer() {
  const thisYear = new Date().getFullYear();
  const [from, setFrom] = useState(thisYear - 6), [to, setTo] = useState(thisYear - 1);
  const lo = Math.min(from, to), hi = Math.max(from, to);
  const days = useRef(dayStore(`${lo}-01-01`)).current;
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [on, setOn] = useState<Record<string, boolean>>(DEFAULT_ON);
  const last = hi >= thisYear ? iso(new Date()) : `${hi}-12-31`;
  return { lo, hi, from, to, setFrom, setTo, days, playing, setPlaying, speed, setSpeed, on, setOn, last, first: `${lo}-01-01` };
}
export type Player = ReturnType<typeof usePlayer>;

// Advances one day per (1 s / speed). A new year waits until its growth record has answered, so a slow load never skips days.
function usePlayback(p: Player) {
  const { playing, speed, last, setPlaying } = p;
  const day = useDay(p); const setDay = p.days.set;
  useEffect(() => {
    if (!playing) return;
    let off = false; let t: ReturnType<typeof setTimeout> | undefined;
    const next = addDays(day, 1);
    if (day >= last) { setPlaying(false); return; }
    const y = Number(next.slice(0, 4));
    const ready = y >= 2000 ? loadGrowth(y).then(() => undefined) : Promise.resolve();
    if (y + 1 <= p.hi && y + 1 >= 2000) loadGrowth(y + 1); // warm next year
    ready.then(() => { if (!off) t = setTimeout(() => setDay(next), 1000 / speed); });
    return () => { off = true; clearTimeout(t); };
  }, [playing, day, speed, last]); // eslint-disable-line react-hooks/exhaustive-deps
}

export function PlayerOverlay({ p, perims, dins }: { p: Player; perims: any[]; dins: any[] }) {
  const map = useMap();
  const ref = useRef<GoogleMapsOverlay | null>(null);
  const day = useDay(p);
  const year = Number(day.slice(0, 4));
  const growth = useGot(() => (year >= 2000 ? loadGrowth(year) : Promise.resolve({ state: "none" as const, reason: "satellite fire detections start in November 2000" })), [year]);
  const grid = Object.keys(GRID_COLORS).find((k) => p.on[k]);
  const gridLayer = useGot(() => (grid ? loadLayer(grid, year) : Promise.resolve({ state: "none" as const })), [grid, year]);
  const red = useGot(() => (p.on.redflag ? loadLayer("redflag", year) : Promise.resolve({ state: "none" as const })), [p.on.redflag, year]);
  useEffect(() => {
    if (!map) return;
    // Own canvas above the map (not interleaved): a daily update redraws only these layers, not Google's whole basemap.
    const o = new GoogleMapsOverlay({ interleaved: false, layers: [] }); o.setMap(map); ref.current = o;
    return () => { o.setMap(null); o.finalize(); ref.current = null; };
  }, [map]);
  const shapes = useMemo(() => yearShapes(growth.data, perims), [growth.data, perims]);
  const dinsSorted = useMemo(() => dins.map((b: any) => { const q = b.properties ?? b; const s = ms2day(q.INCIDENTSTARTDATE);
    return { p: [q.LONGITUDE, q.LATITUDE], d: s ? dnum(s) : FOREVER, dmg: String(q.DAMAGE) }; }).sort((a, b) => a.d - b.d), [dins]);
  const today = dnum(day);
  // what shows today, each list keyed so an unchanged day reuses the same array
  const burnKey: string[] = [], scarKey: string[] = [];
  for (const f of shapes.fires) {
    if (today < f.start) continue;
    if (today <= f.end) { let k = -1; for (let i = 0; i < f.steps.length && f.steps[i][0] <= today; i++) k = i; burnKey.push(`${f.id}:${k}`); }
    else scarKey.push(f.id);
  }
  const byId = useMemo(() => new Map(shapes.fires.map((f) => [f.id, f])), [shapes]);
  const burning = useStable(`${growth.data ? year : "p" + year}|${burnKey.join(",")}`, () => ({ type: "FeatureCollection", features: burnKey.map((k) => {
    const [id, i] = k.split(":"); const f = byId.get(id)!; const step = Number(i);
    return { type: "Feature", geometry: step >= 0 ? f.steps[step][1] : f.final, properties: { grown: step >= 0 } }; }) }));
  const scars = useStable(`${year}|${scarKey.join(",")}`, () => ({ type: "FeatureCollection", features: scarKey.map((id) => ({ type: "Feature", geometry: byId.get(id)!.final, properties: {} })) }));
  const active = shapes.pointsByDay.get(today) ?? NO_POINTS;
  let nDins = 0; while (nDins < dinsSorted.length && dinsSorted[nDins].d <= today) nDins++;
  const dinsNow = useStable(`${year}|${nDins}`, () => dinsSorted.slice(0, nDins));
  const tileList = gridLayer.data?.tiles ?? red.data?.tiles;
  const cells = useMemo(() => (tileList ?? []).map((t, i) => {
    const [la, lo] = t.split(",").map(Number);
    return { i, poly: [[lo - 0.05, la - 0.05], [lo + 0.05, la - 0.05], [lo + 0.05, la + 0.05], [lo - 0.05, la + 0.05]] };
  }), [tileList]);
  useEffect(() => {
    const layers: any[] = [];
    // Squares are built once (cells); a new day only recolours them via updateTriggers, so nothing is re-triangulated.
    if (grid && gridLayer.data?.px) {
      const [a, b] = GRID_COLORS[grid]; const L = gridLayer.data; const row = dnum(day) - dnum(`${year}-01-01`);
      const ok = row >= 0 && row < (L.height ?? 0);
      layers.push(new PolygonLayer({ id: "hp-grid", data: cells, getPolygon: (d: any) => d.poly, stroked: false, pickable: false,
        getFillColor: (d: any) => { const code = ok ? L.px![row * L.width! + d.i] : 0; return code ? [...mix(a, b, (code - 1) / ((L.levels ?? 32) - 1)), 150] as any : [0, 0, 0, 0]; },
        updateTriggers: { getFillColor: [grid, day] } }));
    }
    if (p.on.redflag && red.data?.days) {
      const set = new Set<number>(red.data.days[day] ?? []);
      layers.push(new PolygonLayer({ id: "hp-redflag", data: cells, getPolygon: (d: any) => d.poly, stroked: false, pickable: false,
        getFillColor: (d: any) => (set.has(d.i) ? [255, 20, 147, 70] : [0, 0, 0, 0]), updateTriggers: { getFillColor: day } }));
    }
    if (p.on.growth) {
      layers.push(new GeoJsonLayer({ id: "hp-scars", data: scars as any, filled: true, stroked: true, pickable: false, lineWidthMinPixels: 1,
        getFillColor: [87, 83, 78, 110], getLineColor: [120, 113, 108, 200] }));
      layers.push(new GeoJsonLayer({ id: "hp-burning", data: burning as any, filled: true, stroked: true, pickable: false, lineWidthMinPixels: 1.5,
        getFillColor: (f: any) => BURN_FILL(f.properties.grown), getLineColor: [220, 38, 38, 230], updateTriggers: { getFillColor: burning } }));
    }
    if (p.on.active && active.length) {
      layers.push(new ScatterplotLayer({ id: "hp-active-halo", data: active, getPosition: (d: any) => d, radiusUnits: "pixels", getRadius: 6, getFillColor: [253, 224, 71, 70], pickable: false }));
      layers.push(new ScatterplotLayer({ id: "hp-active", data: active, getPosition: (d: any) => d, radiusUnits: "pixels", getRadius: 2.5, getFillColor: [254, 249, 195, 255], pickable: false }));
    }
    if (p.on.dins && year >= 2013 && dinsNow.length) {
      const col = (dmg: string) => (/destroyed/i.test(dmg) ? [220, 38, 38] : /major/i.test(dmg) ? [249, 115, 22] : /minor/i.test(dmg) ? [234, 179, 8] : /affected/i.test(dmg) ? [34, 197, 94] : [59, 130, 246]);
      layers.push(new ScatterplotLayer({ id: "hp-dins", data: dinsNow, pickable: false, radiusUnits: "meters", getRadius: 30, radiusMinPixels: 2,
        getPosition: (b: any) => b.p, getFillColor: (b: any) => [...col(b.dmg), 220] as [number, number, number, number] }));
    }
    ref.current?.setProps({ layers });
  }, [burning, scars, active, dinsNow, cells, p.on, day, grid, gridLayer.data, red.data, year, map]);
  return null;
}

// The day on screen, what is burning, and every layer's honest coverage line.
export function PlayerStatus({ p, perims }: { p: Player; perims: any[] }) {
  const day = useDay(p);
  const year = Number(day.slice(0, 4));
  const growth = useGot(() => (year >= 2000 ? loadGrowth(year) : Promise.resolve({ state: "none" as const, reason: "satellite fire detections start in November 2000" })), [year]);
  const st = useMemo(() => fireState(day, growth.data, perims), [day, growth.data, perims]);
  return (
    <div className="text-sm space-y-1" aria-live="polite">
      <p><strong className="tabular-nums">{prettyDay(day)}</strong>: {st.burning.length.toLocaleString()} fire{st.burning.length === 1 ? "" : "s"} burning
        {st.newToday ? `, ${st.newToday} new today` : ""} · {st.contained.toLocaleString()} contained so far in {year} ({Math.round(st.acres).toLocaleString()} acres)</p>
      {growth.state === "none" && <p className="text-muted-foreground">Daily growth: No data found for {year} ({growth.reason}). Each fire shows its final outline from its start to its containment date.</p>}
    </div>
  );
}

export function PlayerBar({ p, years }: { p: Player; years: number[] }) {
  usePlayback(p);
  const day = useDay(p);
  const total = Math.round((Date.parse(p.last) - Date.parse(p.first)) / 864e5);
  const at = Math.max(0, Math.min(total, Math.round((Date.parse(day) - Date.parse(p.first)) / 864e5)));
  const sel = (label: string, v: number, set: (y: number) => void) => (
    <label className="flex items-center gap-2 text-sm"><span className="text-muted-foreground">{label}</span>
      <select value={v} onChange={(e) => { p.setPlaying(false); set(Number(e.target.value)); }} className="rounded-md border bg-background px-2" style={{ minHeight: 44 }}>
        {years.map((y) => <option key={y} value={y}>{y}</option>)}
      </select></label>
  );
  useEffect(() => { if (day < p.first || day > p.last) p.days.set(p.first); }, [p.first, p.last]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        {sel("From", p.from, p.setFrom)}{sel("To", p.to, p.setTo)}
        <Button type="button" onClick={() => { if (!p.playing && day >= p.last) p.days.set(p.first); p.setPlaying(!p.playing); }} style={{ minHeight: 44 }}
          aria-label={p.playing ? "Pause" : `Play ${p.lo} to ${p.hi} day by day`}>
          {p.playing ? <Pause className="h-4 w-4 mr-2" aria-hidden="true" /> : <Play className="h-4 w-4 mr-2" aria-hidden="true" />}{p.playing ? "Pause" : "Play"}
        </Button>
        <div role="group" aria-label="Playback speed" className="inline-flex rounded-md border p-0.5 gap-0.5">
          {[1, 2, 3, 4, 5].map((s) => (
            <Button key={s} type="button" size="sm" variant={p.speed === s ? "default" : "ghost"} aria-pressed={p.speed === s} onClick={() => p.setSpeed(s)}
              className="px-2.5 tabular-nums" style={{ minHeight: 40 }}>x{s}</Button>
          ))}
        </div>
        <span className="text-xs text-muted-foreground">x1 = 1 day per second · {Math.round((total + 1) / p.speed / 60)} min at this speed</span>
      </div>
      <input type="range" min={0} max={total} value={at} aria-label="Day" aria-valuetext={prettyDay(day)} className="w-full cursor-pointer"
        onChange={(e) => { p.setPlaying(false); p.days.set(addDays(p.first, Number(e.target.value))); }} style={{ minHeight: 44, accentColor: "rgb(220, 38, 38)" }} />
      <div className="flex justify-between text-xs text-muted-foreground tabular-nums"><span>{prettyDay(p.first)}</span><span>{prettyDay(p.last)}</span></div>
    </div>
  );
}

// Same tabs as the Risk Map's layer panel. Each row: switch, source, and either its legend or why there is no data for the day.
export function PlayerLayers({ p }: { p: Player }) {
  const [tab, setTab] = useState(0);
  const day = useDay(p);
  const year = Number(day.slice(0, 4));
  const T = TABS[tab];
  const toggle = (d: Def, v: boolean) => p.setOn((o) => {
    const n = { ...o, [d.key]: v };
    if (v && T.one) for (const r of T.rows) if (r.key !== d.key) n[r.key] = false; // one heat layer at a time
    if (v && d.kind === "grid") for (const t of TABS) if (t.one && t !== T) for (const r of t.rows) n[r.key] = false;
    return n;
  });
  return (
    <div className="rounded-lg border">
      <div role="tablist" aria-label="History layers" className="grid grid-cols-2 gap-1 border-b p-1">
        {TABS.map((t, i) => (
          <button key={t.tab} role="tab" aria-selected={tab === i} onClick={() => setTab(i)}
            className={`rounded-md px-3 text-sm ${tab === i ? "bg-foreground text-background" : "text-muted-foreground hover:bg-muted"}`} style={{ minHeight: 44 }}>{t.tab}</button>
        ))}
      </div>
      <ul className="divide-y">
        {T.rows.map((d) => {
          const none = d.kind === "none" ? d.reason : d.from && year < d.from ? `this record starts in ${d.from}` : null;
          return (
            <li key={d.key} className="flex items-start gap-3 p-3">
              <d.Icon className="h-5 w-5 shrink-0 text-muted-foreground" style={{ marginTop: 2 }} aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <label htmlFor={`hl-${d.key}`} className="text-sm font-medium">{d.label}</label>
                <p className="text-xs text-muted-foreground">{d.source}</p>
                {none ? <p className="text-xs text-muted-foreground mt-1">No data found for {prettyDay(day)}: {none}.</p>
                  : p.on[d.key] && d.kind === "grid" ? (
                    <div className="mt-1 h-2 rounded" style={{ background: `linear-gradient(90deg, rgb(${GRID_COLORS[d.key][0]}), rgb(${GRID_COLORS[d.key][1]}))` }} aria-hidden="true" />
                  ) : null}
              </div>
              <Switch id={`hl-${d.key}`} checked={!!p.on[d.key] && !none} disabled={!!none} onCheckedChange={(v) => toggle(d, v)} aria-label={d.label} />
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// Large date label on the map (reads the store, so the page around it does not re-render per day).
export function PlayerDate({ p, style }: { p: Player; style: React.CSSProperties }) {
  const day = useDay(p);
  return <span className="absolute rounded-md border bg-background/95 font-semibold tabular-nums shadow-sm" style={style} aria-hidden="true">{prettyDay(day)}</span>;
}

// Keeps the History page's year in step with the day on screen (a re-render only when the year changes).
export function useYearFollow(p: Player, active: boolean, setYear: (y: number) => void) {
  useEffect(() => {
    if (!active) return;
    let y = Number(p.days.get().slice(0, 4)); setYear(y);
    return p.days.sub(() => { const n = Number(p.days.get().slice(0, 4)); if (n !== y) { y = n; setYear(n); } });
  }, [active, p.days]); // eslint-disable-line react-hooks/exhaustive-deps
}
