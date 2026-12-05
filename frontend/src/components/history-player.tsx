// History "Play years": day by day across whole years, x1 to x5 speed, with the same layer tabs as the Risk Map.
// Fires grow from NASA FIRMS detections (clipped to their real perimeter), burn, then turn into burn scars at
// containment. Every layer says "No data found for <date>" with the reason when its record does not cover that day.
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useMap } from "@vis.gl/react-google-maps";
import { GoogleMapsOverlay } from "@deck.gl/google-maps";
import { GeoJsonLayer, PolygonLayer, ScatterplotLayer } from "@deck.gl/layers";
import { Fire, Planet, House, Warning, Lightning, Thermometer, Drop, Wind, CloudRain, Sun, Flame, Cloud, Broadcast, Play, Pause, Mountains, Tree, Leaf, Plant, Users, Buildings, RoadHorizon, Path, Compass, Clock } from "@phosphor-icons/react";
import { Button } from "./ui/button";
import { stationClass } from "../lib/opsField";
import { Switch } from "./ui/switch";

export type Growth = { year: number; fires: { id: string; name: string; acres: number; start: string; end: string; growth: boolean; outline?: any; steps: { d: string; area?: any; active: [number, number][] }[] }[] };
// Static History data (frontend/public/history-data, Netlify CDN): tiles.json, growth/<y>.json, redflag/<y>.json,
// weather/<var>_<y>.png (row = day of year, column = tile, 0 = no data, 1..levels) + weather/meta.json.
type Layer = { tiles: string[]; days?: Record<string, any>; px?: Uint8ClampedArray; width?: number; height?: number; levels?: number; values?: (number | null)[]; range?: [number, number]; unit?: string; source?: string };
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
// Grayscale PNG -> drawable. createImageBitmap with options first; browsers that reject those options (older Safari)
// fall back to a plain <img>, so a layer never silently draws nothing (owner report 2026-12-04).
async function decodePng(blob: Blob): Promise<ImageBitmap | HTMLImageElement> {
  try { return await createImageBitmap(blob, { colorSpaceConversion: "none", premultiplyAlpha: "none" }); } catch { /* fall back */ }
  try { return await createImageBitmap(blob); } catch { /* fall back */ }
  const url = URL.createObjectURL(blob);
  try {
    const img = new Image(); img.decoding = "async"; img.src = url; await img.decode(); return img;
  } finally { URL.revokeObjectURL(url); }
}

export const loadGrowth = (y: number) => {
  if (!GROWTH.has(y)) GROWTH.set(y, y < 2000 ? Promise.resolve(none("satellite fire detections start in November 2000"))
    : getStatic(`growth/${y}.json`).then(async (r) => ({ state: "ok" as const, data: (await r.json()) as Growth }), () => none("no daily growth record for this year")));
  return GROWTH.get(y)!;
};
const loadLayer = (name: string, y: number) => {
  const k = `${name}:${y}`;
  if (!LAYERS.has(k)) LAYERS.set(k, (async (): Promise<Got<Layer>> => {
    const from = name === "redflag" ? 2006 : name.startsWith("static:") ? 0 : 2000;
    if (y < from) return none(`this record starts in ${from}`);
    try {
      const tiles = await tilesList();
      if (name === "redflag") return { state: "ok", data: { tiles, days: (await (await getStatic(`redflag/${y}.json`)).json()).days } };
      if (name.startsWith("static:")) { const v = (await (await getStatic("static.json")).json()).vars[name.slice(7)]; return v ? { state: "ok", data: { tiles, values: v.values, range: v.range, unit: v.unit } } : none("not built yet"); }
      if (name === "ysf") { const j = await (await getStatic("years_since_fire.json")).json(); return j.years[y] ? { state: "ok", data: { tiles, values: j.years[y], range: j.range, unit: j.unit } } : none(`no record for ${y}`); }
      if (name === "stations") { const j = await (await getStatic(`stations/${y}.json`)).json(); return { state: "ok", data: { tiles, days: j.days, source: j.source, stations: j.stations } as any }; }
      if (name === "lightning") { const j = await (await getStatic(`lightning/${y}.json`)).json(); return { state: "ok", data: { tiles, days: j.days, source: j.source } }; }
      const [meta, blob] = await Promise.all([getStatic("weather/meta.json").then((r) => r.json()), getStatic(`weather/${name}_${y}.png`).then((r) => r.blob())]);
      const bmp = await decodePng(blob);
      const c = document.createElement("canvas"); c.width = bmp.width; c.height = bmp.height;
      const g = c.getContext("2d", { willReadFrequently: true })!; g.drawImage(bmp, 0, 0);
      const rgba = g.getImageData(0, 0, bmp.width, bmp.height).data, px = new Uint8ClampedArray(bmp.width * bmp.height);
      for (let i = 0; i < px.length; i++) px[i] = rgba[i * 4]; // grayscale: the red channel is the level
      return { state: "ok", data: { tiles, px, width: bmp.width, height: bmp.height, levels: meta.vars?.[name]?.levels ?? meta.levels } }; // smoke: 3 levels
    } catch { return none(`no file for ${y} yet (being added)`); }
  })());
  return LAYERS.get(k)!;
};

function useGot<T>(fn: () => Promise<Got<T>>, deps: any[]): Got<T> {
  const [g, setG] = useState<Got<T>>({ state: "loading" });
  useEffect(() => { let off = false; setG({ state: "loading" }); fn().then((v) => { if (!off) setG(v); }); return () => { off = true; }; }, deps); // eslint-disable-line react-hooks/exhaustive-deps
  return g;
}

// Layers, grouped like the Risk Map's tabs (owner 2026-12-04: every model input drawn when switched on).
// kind: grid = daily per-tile PNG (file = its name), static = one value per tile, ysf = per tile per year,
// lightning = daily points; none = no archive exists. One heat layer (grid / static / ysf) shows at a time.
type Def = { key: string; label: string; Icon: any; source: string; from?: number; kind: "growth" | "active" | "dins" | "redflag" | "lightning" | "stations" | "grid" | "static" | "ysf"; since?: string; ramp?: string };
const G = (key: string, label: string, Icon: any, source: string, ramp: string, from = 2000, since = String(from)): Def => ({ key, label, Icon, source, from, since, kind: "grid", ramp });
const S = (key: string, label: string, Icon: any, source: string, ramp: string): Def => ({ key, label, Icon, source, kind: "static", ramp });
export const TABS: { tab: string; rows: Def[] }[] = [
  { tab: "Fire", rows: [
    { key: "growth", label: "Fire growth & burn scars", Icon: Fire, source: "NASA FIRMS + CAL FIRE / federal perimeters", from: 2000, since: "Nov 2000", kind: "growth" },
    { key: "active", label: "Active fire detections (that day)", Icon: Planet, source: "NASA FIRMS satellites", from: 2000, since: "Nov 2000", kind: "active" },
    { key: "dins", label: "Damaged buildings", Icon: House, source: "CAL FIRE damage inspections", from: 2013, since: "2013", kind: "dins" },
    { key: "redflag", label: "Red Flag Warnings", Icon: Warning, source: "NWS via Iowa Mesonet archive", from: 2006, since: "Apr 2006", kind: "redflag" },
    { key: "lightning", label: "Lightning", Icon: Lightning, source: "NOAA radar thunderstorms to 2017, GLM flashes from 2018", from: 2000, since: "2000", kind: "lightning" },
    G("smoke", "Smoke", Cloud, "NOAA HMS analysts", "smoke", 2005, "Aug 2005"),
    { key: "ysf", label: "Years since last fire", Icon: Clock, source: "CAL FIRE perimeters (fire history back to 1950)", from: 2000, since: "2000", kind: "ysf", ramp: "ysf" },
  ] },
  { tab: "Weather", rows: [
    G("tmmx", "Max temperature", Thermometer, "gridMET daily", "heat"), G("tanom", "Temperature vs normal", Thermometer, "gridMET vs 2000-2025", "diverge"),
    G("rmin", "Lowest humidity", Drop, "gridMET daily", "dryWet"), G("rhanom", "Humidity vs normal", Drop, "gridMET vs 2000-2025", "divergeWet"),
    G("rmax", "Overnight humidity recovery", Drop, "gridMET daily max humidity", "dryWet"),
    G("vs", "Wind speed", Wind, "gridMET daily", "wind"), G("wind7", "Wind, 7-day mean", Wind, "gridMET daily", "wind"),
    G("offshore", "Offshore wind push", Compass, "gridMET wind from the north-east", "wind"),
    G("pr", "Rain", CloudRain, "gridMET daily", "rain"), G("rain7", "Rain, last 7 days", CloudRain, "gridMET daily", "rain"),
    G("vpd", "Drying power (VPD)", Sun, "gridMET daily", "heat"),
    G("gust", "Peak gust", Wind, "NOAA RTMA hourly", "wind", 2014, "Feb 2014"),
  ] },
  { tab: "Fuel & land", rows: [
    G("fm100", "100-hour fuel moisture", Drop, "gridMET daily", "fuel"), G("fm1000", "1000-hour fuel moisture", Drop, "gridMET daily", "fuel"),
    G("kbdi", "Drought (KBDI)", Sun, "computed from gridMET", "heat"), G("wetpct", "Last winter's rain vs normal", CloudRain, "gridMET, 2000-2025 normal", "rain"),
    G("soil", "Soil moisture", Drop, "ERA5-Land daily", "dryWet"), G("evi", "Vegetation greenness (EVI)", Leaf, "NASA MODIS 16-day", "green", 2000, "Feb 2000"),
    G("erc", "Energy Release Component", Flame, "USFS NFDRS via gridMET", "heat"), G("bi", "Burning Index", Flame, "USFS NFDRS via gridMET", "heat"),
    S("grass_share", "Grass share", Plant, "NLCD + LANDFIRE", "green"), S("shrub_share", "Shrub share", Plant, "NLCD + LANDFIRE", "green"),
    S("tree_stress", "Stressed or dying trees", Tree, "USFS", "heat"),
    S("elevation", "Elevation", Mountains, "USGS", "terrain"), S("slope", "Slope", Mountains, "USGS", "terrain"),
    S("southness", "Sun exposure (aspect)", Sun, "USGS", "diverge"), S("wildland", "Wildland share", Tree, "NLCD", "green"),
  ] },
  { tab: "People & places", rows: [
    S("pop_log", "People within 1 km", Users, "US Census", "people"), S("built", "Built-up area", Buildings, "NLCD", "people"),
    S("road_m", "Nearest road", RoadHorizon, "OSM / TIGER", "distance"), S("tline_m", "Nearest transmission line", Path, "CEC / HIFLD", "distance"),
    { key: "stations", label: "Weather stations", Icon: Broadcast, source: "California ASOS daily summaries (IEM)", from: 2000, since: "2000", kind: "stations" },
  ] },
];
const HEAT = new Set(["grid", "static", "ysf"]);
const DEFS = new Map(TABS.flatMap((t) => t.rows).map((d) => [d.key, d]));
type RGB = [number, number, number];
const RAMPS: Record<string, RGB[]> = {
  heat: [[254, 249, 195], [249, 115, 22], [127, 29, 29]], diverge: [[37, 99, 235], [248, 250, 252], [220, 38, 38]], divergeWet: [[180, 83, 9], [248, 250, 252], [37, 99, 235]],
  dryWet: [[180, 83, 9], [254, 243, 199], [37, 99, 235]], wind: [[238, 242, 255], [129, 140, 248], [76, 29, 149]], rain: [[239, 246, 255], [96, 165, 250], [30, 64, 175]],
  fuel: [[185, 28, 28], [253, 224, 71], [22, 163, 74]], green: [[254, 252, 232], [134, 239, 172], [21, 128, 61]], terrain: [[240, 253, 244], [180, 150, 110], [87, 83, 78]],
  people: [[248, 250, 252], [167, 139, 250], [91, 33, 182]], distance: [[219, 39, 119], [251, 207, 232], [248, 250, 252]], smoke: [[214, 211, 209], [120, 113, 108], [41, 37, 36]],
  ysf: [[220, 38, 38], [253, 224, 71], [22, 163, 74]],
};
const rampAt = (r: RGB[], t: number): number[] => { const x = Math.max(0, Math.min(1, t)) * (r.length - 1); const i = Math.min(r.length - 2, Math.floor(x)); return mix(r[i], r[i + 1], x - i); };
function mix(a: number[], b: number[], t: number) { return a.map((v, i) => Math.round(v + (b[i] - v) * t)); }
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
      const final = steps.length ? steps[steps.length - 1][1] : byId.get(fi.id) ?? fi.outline; // outline: current year, before CAL FIRE publishes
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
    const perim = !area ? perims.find((p) => String(p.properties?.OBJECTID) === f.id)?.geometry ?? f.outline : null;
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
  const grid = [...DEFS.values()].find((d) => HEAT.has(d.kind) && p.on[d.key]); // the one heat layer on
  const heatName = grid ? (grid.kind === "static" ? `static:${grid.key}` : grid.kind === "ysf" ? "ysf" : grid.key) : "";
  const gridLayer = useGot(() => (grid ? loadLayer(heatName, year) : Promise.resolve({ state: "none" as const })), [heatName, year]);
  const ltg = useGot(() => (p.on.lightning ? loadLayer("lightning", year) : Promise.resolve({ state: "none" as const })), [p.on.lightning, year]);
  const red = useGot(() => (p.on.redflag ? loadLayer("redflag", year) : Promise.resolve({ state: "none" as const })), [p.on.redflag, year]);
  const sta = useGot(() => (p.on.stations ? loadLayer("stations", year) : Promise.resolve({ state: "none" as const })), [p.on.stations, year]);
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
  const tileList = gridLayer.data?.tiles ?? red.data?.tiles ?? ltg.data?.tiles;
  const cells = useMemo(() => (tileList ?? []).map((t, i) => {
    const [la, lo] = t.split(",").map(Number);
    return { i, poly: [[lo - 0.05, la - 0.05], [lo + 0.05, la - 0.05], [lo + 0.05, la + 0.05], [lo - 0.05, la + 0.05]] };
  }), [tileList]);
  useEffect(() => {
    const layers: any[] = [];
    // Squares are built once (cells); a new day only recolours them via updateTriggers, so nothing is re-triangulated.
    if (grid && gridLayer.data) {
      const ramp = RAMPS[grid.ramp ?? "heat"]; const L = gridLayer.data;
      if (L.px) { // daily: row = day of year
        const row = dnum(day) - dnum(`${year}-01-01`); const ok = row >= 0 && row < (L.height ?? 0);
        layers.push(new PolygonLayer({ id: "hp-grid", data: cells, getPolygon: (d: any) => d.poly, stroked: false, pickable: false,
          getFillColor: (d: any) => { const code = ok ? L.px![row * L.width! + d.i] : 0; return code ? [...rampAt(ramp, (code - 1) / ((L.levels ?? 32) - 1)), 150] as any : [0, 0, 0, 0]; },
          updateTriggers: { getFillColor: [heatName, day] } }));
      } else if (L.values) { // one value per tile (static, or per year)
        const [lo, hi] = L.range ?? [0, 1];
        layers.push(new PolygonLayer({ id: "hp-grid", data: cells, getPolygon: (d: any) => d.poly, stroked: false, pickable: false,
          getFillColor: (d: any) => { const v = L.values![d.i]; return v == null ? [0, 0, 0, 0] : [...rampAt(ramp, (v - lo) / (hi - lo)), 150] as any; },
          updateTriggers: { getFillColor: [heatName, year] } }));
      }
    }
    if (p.on.stations && sta.data?.days) { // same fire-weather classes as the Risk Map's live stations
      const at = (sta.data as any).stations as [number, number, string][]; const today = (sta.data.days[day] ?? []) as any[];
      layers.push(new ScatterplotLayer({ id: "hp-stations", data: today, pickable: false, radiusUnits: "pixels", getRadius: 6, stroked: true, lineWidthMinPixels: 1.5,
        getPosition: (r: any) => [at[r[0]][0], at[r[0]][1]], getLineColor: [17, 24, 39, 255],
        getFillColor: (r: any) => [...(stationClass(r[2], r[3])?.rgb ?? [148, 163, 184]), 255] as any }));
    }
    if (p.on.lightning && ltg.data?.days) {
      const pts = ltg.data.days[day] ?? NO_POINTS;
      layers.push(new ScatterplotLayer({ id: "hp-lightning", data: pts, getPosition: (d: any) => d, radiusUnits: "pixels", getRadius: 3,
        getFillColor: [168, 85, 247, 230], getLineColor: [255, 255, 255, 230], stroked: true, lineWidthMinPixels: 1, pickable: false }));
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
  }, [burning, scars, active, dinsNow, cells, p.on, day, grid, heatName, gridLayer.data, ltg.data, sta.data, red.data, year, map]);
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
// What an event layer has on the day shown, so a quiet day reads "None on <date>" instead of a switch that seems broken.
function useDayCounts(p: Player, day: string, year: number) {
  const growth = useGot(() => (p.on.active ? loadGrowth(year) : Promise.resolve({ state: "none" as const })), [p.on.active, year]);
  const red = useGot(() => (p.on.redflag ? loadLayer("redflag", year) : Promise.resolve({ state: "none" as const })), [p.on.redflag, year]);
  const ltg = useGot(() => (p.on.lightning ? loadLayer("lightning", year) : Promise.resolve({ state: "none" as const })), [p.on.lightning, year]);
  const sta = useGot(() => (p.on.stations ? loadLayer("stations", year) : Promise.resolve({ state: "none" as const })), [p.on.stations, year]);
  const active = growth.data ? growth.data.fires.reduce((n, f) => n + (f.steps.find((x) => x.d === day)?.active.length ?? 0), 0) : null;
  return {
    active: active == null ? null : active ? `${active.toLocaleString()} detections on ${prettyDay(day)}` : `None on ${prettyDay(day)}`,
    redflag: red.data?.days ? ((red.data.days[day] ?? []).length ? `${(red.data.days[day] as number[]).length.toLocaleString()} map tiles under a warning on ${prettyDay(day)}` : `No Red Flag Warnings on ${prettyDay(day)}`) : null,
    stations: sta.data?.days ? ((sta.data.days[day] ?? []).length ? `${(sta.data.days[day] as any[]).length} stations reporting on ${prettyDay(day)}; colour = fire weather (humidity + gust)` : `No station reports on ${prettyDay(day)}`) : null,
    lightning: ltg.data?.days ? ((ltg.data.days[day] ?? []).length ? `${(ltg.data.days[day] as any[]).length.toLocaleString()} strike areas on ${prettyDay(day)}` : `No lightning on ${prettyDay(day)}`) : null,
  } as Record<string, string | null>;
}

// True when a daily layer has no value for any tile on the day shown (a gap in the source record).
function emptyDay(L: Layer | undefined, day: string, year: number) {
  if (!L?.px) return false;
  const row = dnum(day) - dnum(`${year}-01-01`);
  if (row < 0 || row >= (L.height ?? 0)) return true;
  for (let i = row * L.width!, e = i + L.width!; i < e; i++) if (L.px[i]) return false;
  return true;
}

export function PlayerLayers({ p }: { p: Player }) {
  const [tab, setTab] = useState(0);
  const day = useDay(p);
  const year = Number(day.slice(0, 4));
  const T = TABS[tab];
  const toggle = (d: Def, v: boolean) => p.setOn((o) => {
    const n = { ...o, [d.key]: v };
    if (v && HEAT.has(d.kind)) for (const r of DEFS.values()) if (r.key !== d.key && HEAT.has(r.kind)) n[r.key] = false; // one heat layer at a time
    return n;
  });
  const counts = useDayCounts(p, day, year);
  const heat = [...DEFS.values()].find((d) => HEAT.has(d.kind) && p.on[d.key]);
  const heatName = heat ? (heat.kind === "static" ? `static:${heat.key}` : heat.kind === "ysf" ? "ysf" : heat.key) : "";
  const heatState = useGot(() => (heat ? loadLayer(heatName, year) : Promise.resolve({ state: "none" as const })), [heatName, year]);
  const ltgState = useGot(() => (p.on.lightning ? loadLayer("lightning", year) : Promise.resolve({ state: "none" as const })), [p.on.lightning, year]);
  const meta = useGot(() => getStatic("weather/meta.json").then(async (r) => ({ state: "ok" as const, data: await r.json() }), () => none("")), []);
  const rangeOf = (d: Def): string | null => {
    const m = d.kind === "grid" ? meta.data?.vars?.[d.key] : null;
    const r = m?.range ?? (heatState.data?.range && heat?.key === d.key ? heatState.data.range : null);
    const unit = m?.unit ?? (heat?.key === d.key ? heatState.data?.unit : "");
    return r ? `${r[0]} to ${r[1]}${unit ? " " + unit : ""}` : null;
  };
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
          const none = d.from && year < d.from ? `this record starts in ${d.since ?? d.from}` : null;
          return (
            <li key={d.key} className="flex items-start gap-3 p-3">
              <d.Icon className="h-5 w-5 shrink-0 text-muted-foreground" style={{ marginTop: 2 }} aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <label htmlFor={`hl-${d.key}`} className="text-sm font-medium">{d.label}</label>
                <p className="text-xs text-muted-foreground">{d.source} · {d.since ? `data from ${d.since}` : "current snapshot, same every year"}</p>
                {none ? <p className="text-xs text-muted-foreground mt-1">No data found for {prettyDay(day)}: {none}.</p>
                  : p.on[d.key] && heat?.key === d.key && heatState.state === "none" ? <p className="text-xs text-muted-foreground mt-1">No data found for {prettyDay(day)}: {heatState.reason}.</p>
                  : p.on[d.key] && heat?.key === d.key && emptyDay(heatState.data, day, year) ? <p className="text-xs text-muted-foreground mt-1">{d.key === "smoke" ? `No smoke mapped on ${prettyDay(day)}.` /* smoke level 0 = clear sky, not a gap */ : `No data found for ${prettyDay(day)}: this record has a gap on this day.`}</p>
                  : p.on[d.key] && d.kind === "lightning" && ltgState.state === "none" ? <p className="text-xs text-muted-foreground mt-1">No data found for {prettyDay(day)}: {ltgState.reason}.</p>
                  : p.on[d.key] && counts[d.key] ? <p className="text-xs text-muted-foreground mt-1 tabular-nums">{counts[d.key]}{d.kind === "lightning" && ltgState.data?.source ? ` · ${ltgState.data.source}` : ""}</p>
                  : p.on[d.key] && HEAT.has(d.kind) ? (
                    <div className="mt-1">
                      <div className="h-2 rounded" style={{ background: `linear-gradient(90deg, ${RAMPS[d.ramp ?? "heat"].map((c) => `rgb(${c})`).join(", ")})` }} aria-hidden="true" />
                      {rangeOf(d) && <p className="text-xs text-muted-foreground mt-0.5 tabular-nums">{rangeOf(d)}</p>}
                    </div>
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
