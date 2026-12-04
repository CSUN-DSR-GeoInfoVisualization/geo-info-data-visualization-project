import { useState, useRef, useEffect, useCallback, useMemo } from "react";
import { MapTrifold, ThermometerHot, Wind, Drop, Leaf, Mountains, Sun, X, WarningCircle, CaretDown } from "@phosphor-icons/react";
import { RISK_TIERS_ASC, RISK_TIERS_DESC, tierForScore } from "../lib/riskTiers";
import { Map as GoogleMap, useMap } from '@vis.gl/react-google-maps';
import { FirePerimetersOverlay } from './GoogleRiskMap';
import { apiFetch } from "../services/api";
import { CountyRiskOverlay } from "./CountyRiskOverlay";
import { ZipCodeRiskOverlay } from "./ZipCodeRiskOverlay";
import { CensusTractRiskOverlay } from "./CensusTractRiskOverlay";
import { NeighborhoodRiskOverlay } from "./NeighborhoodRiskOverlay";
import { ZoneV35Details, type V35Zone } from "./ZoneV35Details";
import { OpsPanel, useOpsForecast, usePlayback, type LayerStatus } from "./fire-ops";
import { useOpsLayers, fireCenters, spreadSources, type OpsToggles, type OpsPick, type OpsKey, type Station } from "./ops-layers";
import { OpsDetail } from "./ops-detail";
import { WatchList, useStored } from "./ops-watchlist";
import { useFeed, feedLayers, type FeedKey } from "./ops-feeds";
import { WindParticles, type SpreadSource } from "./WindParticles";
import { hotspotLayers, HotspotPulse } from "./ops-hotspots";
import { classify, describe, frpBand, type HeatCluster } from "../lib/hotspots";
import { type RiskTiles, indexTiles, tileAt, modelPixels, describeTile } from "../lib/modelHeat";
import { BitmapLayer } from "@deck.gl/layers";
import { COORDINATE_SYSTEM } from "@deck.gl/core";
import { HEAT_BOUNDS } from "./ops-layers";
import { buildField, countyAt, MASK, maskIndex, type SpeedUnit, type WatchRow } from "../lib/opsField";

type ZoneLevel = "counties" | "zip-codes" | "census-tracts" | "neighborhoods";

async function fetchCalFireIncidents(): Promise<number | null> {
  try {
    const res = await apiFetch("/calfire/incidents?inactive=false");
    if (!res.ok) return null;
    const data = await res.json();
    return (data as any[]).filter((d: any) => d.Latitude && d.Longitude && d.IsActive !== false && Number(d.PercentContained ?? 0) < 100).length;
  } catch {
    return null;
  }
}

interface SelectedZone extends V35Zone {
  name: string;
  risk_score: number;
  label: string;
  features?: { evi: number; air_temp_encoded: number; wind: number; humidity?: number; elevation: number; kbdi?: number };
  data_quality?: "live" | "default";
  level: string;
}

// Pill colors come from the canonical tier scale so they match the map and legend.
// Dark text on the light tiers (Low/Moderate/High) keeps WCAG AA contrast.
function zoneLabelColors(label: string, score: number) {
  const tier = RISK_TIERS_DESC.find(t => t.label.toLowerCase() === (label || "").toLowerCase()) ?? tierForScore(score);
  return { bg: tier.hex, fg: tier.cutoff >= 0.6 ? "#ffffff" : "#1c1917" };
}

// Owner defaults (2026-12-01, second set): fires, heat detections (24 h), lightning (1 h), spread, wind & gusts, both fire
// danger heat maps (weather and model) on; risk zones off.
const DEFAULT_SHOW: OpsToggles = { zones: false, modelheat: true, fuel: false, fires: true, spread: true, wind: true, danger: true, evac: false, shelters: false,
  hotspots: true, lightning: true, redflag: true, wxstations: false, smoke: false, psps: false, facilities: false, tlines: false, outages: false };
const reducedMotion = () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const isOpenCAShelter = (f: any) => f?.properties?.state === "CA" && String(f.properties.shelter_status_code || "").toUpperCase() === "OPEN";

export function RiskMap() {
  const map = useMap("risk-map");
  const [selectedZone, setSelectedZone] = useState<SelectedZone | null>(null);
  const [mapTypeId, setMapTypeId] = useState<'roadmap' | 'satellite' | 'hybrid' | 'terrain'>('satellite');
  const [zoneLevel, setZoneLevel] = useState<ZoneLevel>("counties");
  const [calfire, setCalfire] = useState<number | null | undefined>(undefined);
  const [storedShow, setShow] = useStored<Partial<OpsToggles>>("firescope.ops.layers.v3", {}); // v3: everyone starts once from the new defaults
  const show: OpsToggles = useMemo(() => ({ ...DEFAULT_SHOW, ...storedShow }), [storedShow]); // remembered; new layers start from their default
  // Red Flag on by default (Ido 2026-12-03); saved layer sets from before this kept it off, so switch it on once.
  const [rfMigrated, setRfMigrated] = useStored<boolean>("firescope.ops.redflagOn.v1", false);
  useEffect(() => { if (!rfMigrated) { setRfMigrated(true); if (storedShow.redflag === false) setShow({ ...storedShow, redflag: true }); } }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const [t, setTState] = useState(0);
  const tRef = useRef(0);
  const setT = useCallback((v: number) => { tRef.current = v; setTState(v); }, []);
  const [playing, setPlaying] = useState(false);
  const [motion] = useState(() => !reducedMotion());
  const [unit, setUnit] = useStored<SpeedUnit>("firescope.ops.unit", "mph");
  const [station, setStation] = useStored<Station | null>("firescope.ops.station", null);
  const [radiusMi, setRadiusMi] = useStored<number>("firescope.ops.radius", 30);
  const [perimeters, setPerimeters] = useState<any>(null);
  const [countyRisk, setCountyRisk] = useState<Record<string, any> | null>(null);
  const [evac, setEvac] = useState<any>(null);
  const [shelters, setShelters] = useState<any[] | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [zoomedIn, setZoomedIn] = useState(false); // station labels from zoom 10 (they collide below); flips only at the threshold
  const [detailZoom, setDetailZoom] = useState(false); // heat detections: clusters below zoom 9, ground footprints from 9
  useEffect(() => {
    if (!map) return;
    const l = map.addListener("zoom_changed", () => { const z = map.getZoom() ?? 7; setZoomedIn(z >= 10); setDetailZoom(z >= 9); });
    return () => l.remove();
  }, [map]);
  const [status, setStatus] = useState<Partial<Record<OpsKey, LayerStatus>>>({});
  const [opsPick, setOpsPick] = useState<OpsPick | null>(null);
  const weatherOn = show.wind || show.danger || show.spread;
  // weather heat map: Peak by default, the page is about what to prepare for (evening HDW collapse no longer reads as calm)
  const [dangerMode, setDangerMode] = useStored<'now' | 'peak'>("firescope.ops.dangerMode", "peak");
  const [desktop, setDesktop] = useState(() => typeof window !== "undefined" && window.matchMedia("(min-width: 1024px)").matches);
  useEffect(() => {
    const m = window.matchMedia("(min-width: 1024px)"), on = () => setDesktop(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  // model heat map: GET /api/research/risk-tiles, fetched only while the layer is on
  const [tiles, setTiles] = useState<RiskTiles | null>(null);
  useEffect(() => {
    if (!show.modelheat || tiles) return;
    mark("modelheat", { state: "loading" });
    apiFetch("/research/risk-tiles").then((r) => { if (r.status === 404) throw new Error("model heat map not published yet"); if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((d: RiskTiles) => {
        if (!Array.isArray(d?.tiles) || !d.tiles.length) throw new Error(d?.status === "down" ? "source down" : "no tiles");
        setTiles(d);
        mark("modelheat", { state: "ok", note: `model ${d.model}, grid ${d.date} · ${d.tiles.length.toLocaleString()} tiles` });
      })
      .catch((e) => mark("modelheat", { state: "down", note: String(e.message) }));
  }, [show.modelheat, tiles]); // eslint-disable-line react-hooks/exhaustive-deps
  const tileIdx = useMemo(() => (tiles ? indexTiles(tiles) : null), [tiles]);
  const modelLayer = useMemo(() => {
    if (!tiles) return null;
    const c = document.createElement("canvas");
    c.width = MASK.nx; c.height = MASK.ny;
    const ctx = c.getContext("2d")!, img = ctx.createImageData(MASK.nx, MASK.ny);
    img.data.set(modelPixels(tiles));
    ctx.putImageData(img, 0, 0);
    return new BitmapLayer({ id: "model-heat", image: c, bounds: HEAT_BOUNDS, visible: show.modelheat, _imageCoordinateSystem: COORDINATE_SYSTEM.LNGLAT,
      textureParameters: { minFilter: "linear", magFilter: "linear" } } as any);
  }, [tiles, show.modelheat]);
  const forecast = useOpsForecast(weatherOn);
  const fd = useMemo(() => (forecast.f ? buildField(forecast.f) : null), [forecast.f]);
  usePlayback(tRef, setT, playing, setPlaying, motion);
  const mark = (k: OpsKey, s: LayerStatus) => setStatus((p) => ({ ...p, [k]: s }));

  useEffect(() => { fetchCalFireIncidents().then(setCalfire); }, []);
  useEffect(() => {
    apiFetch("/research/risk-by-county").then((r) => r.json()).then((d) => setCountyRisk(d?.counties ?? null), () => mark("fuel", { state: "down", note: "model inputs did not load" }));
  }, []);
  useEffect(() => {
    if (!show.evac || evac) return;
    mark("evac", { state: "loading" });
    apiFetch("/evacuation-zones").then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((d) => { if (!Array.isArray(d?.features)) throw new Error("bad payload"); setEvac(d); mark("evac", { state: "ok", note: `${d.features.length} active zones` }); })
      .catch((e) => mark("evac", { state: "down", note: String(e.message) }));
  }, [show.evac, evac]);
  useEffect(() => {
    if (!show.shelters || shelters) return;
    mark("shelters", { state: "loading" });
    apiFetch("/shelters?state=CA").then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((d) => {
        const sources: any[] = Array.isArray(d?.sources) ? d.sources : [];
        if (!Array.isArray(d?.features) || d.error || d.source_status === "down" || (sources.length > 0 && sources.every((x) => x?.ok === false))) throw new Error("source down");
        const open = d.features.filter(isOpenCAShelter);
        setShelters(open);
        mark("shelters", { state: "ok", note: `${open.length} open` });
      })
      .catch((e) => mark("shelters", { state: "down", note: String(e.message) }));
  }, [show.shelters, shelters]);
  const [hifld, setHifld] = useStored<boolean>("firescope.ops.hifld", false);
  const [hotHours, setHotHours] = useStored<number>("firescope.ops.hotHours.v2", 24);
  const feeds = {
    // heat detections always load (about 5 kB): the page status line counts new heat outside known fires
    hotspots: useFeed("hotspots", true, `/ops/hotspots?hours=${hotHours}`), lightning: useFeed("lightning", show.lightning), redflag: useFeed("redflag", show.redflag),
    wxstations: useFeed("wxstations", show.wxstations), smoke: useFeed("smoke", show.smoke), psps: useFeed("psps", show.outages),
    tlines: useFeed("tlines", show.tlines), outages: useFeed("outages", show.outages), // lines load only when toggled on
    facilities: useFeed("facilities", show.facilities || !!forecast.f), // also feeds the "My station" picker
  };
  const feedKeys = Object.keys(feeds) as FeedKey[];
  const allStatus = { ...status, ...Object.fromEntries(feedKeys.filter((k) => feeds[k].st).map((k) => [k, feeds[k].st])) };
  const clusters: HeatCluster[] = useMemo(() => classify(feeds.hotspots.data?.features ?? [], perimeters), [feeds.hotspots.data, perimeters]);
  const newHeat = clusters.filter((c) => !c.known).sort((a, b) => a.latestAge - b.latestAge || b.maxFrp - a.maxFrp); // newest first
  const [heatOpen, setHeatOpen] = useState(false);
  if (feeds.hotspots.st && feeds.hotspots.data && feeds.hotspots.data.status !== 'down') {
    allStatus.hotspots = { ...feeds.hotspots.st, note: `last ${hotHours} h · ${clusters.length} heat spot${clusters.length === 1 ? '' : 's'}${newHeat.length ? `, ${newHeat.length} new outside known fires` : ''} · ${feeds.hotspots.st.note ?? ''}` };
  }
  if (!show.hotspots) delete allStatus.hotspots; // still fetched for the status line, but the row reads as off
  if (feeds.tlines.st && feeds.tlines.data?.status !== 'down' && feeds.tlines.data) { // count what is drawn, not the raw total
    const all = feeds.tlines.data.features.length, cec = feeds.tlines.data.features.filter((l: any) => l.source === 'cec').length;
    allStatus.tlines = { ...feeds.tlines.st, note: (feeds.tlines.st.note ?? '').replace(/^[\d,]+ shown/, hifld ? `${all.toLocaleString()} lines shown (CEC + HIFLD)` : `${cec.toLocaleString()} CEC lines shown`) };
  }
  if (feeds.outages.st && feeds.psps.data) { // one row for outages + SCE PSPS areas
    const n = feeds.psps.data.features.length;
    allStatus.outages = { ...feeds.outages.st, note: `${feeds.outages.st.note ?? ''} · SCE PSPS areas: ${feeds.psps.data.status === 'down' ? 'source down' : n || 'none'}` };
  }

  useEffect(() => {
    if (!selectedZone && !opsPick) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { setSelectedZone(null); setOpsPick(null); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selectedZone, opsPick]);

  const tierOf = useCallback((c: string) => countyRisk?.[c]?.label ?? "", [countyRisk]);
  const cellCounty = useMemo(() => (forecast.f ? forecast.f.cells.map((c) => countyAt(c.lon, c.lat)) : []), [forecast.f]);
  const fires = useMemo(() => fireCenters(perimeters).map((x) => x.c), [perimeters]);

  // One tap reaches every overlay and the map. A tap on a specific mark (spread, shelter, evacuation zone,
  // station) wins; with weather layers on, any other tap opens the point card with the zone beneath it.
  const tap = useRef({ at: 0, specific: false, zone: null as any, zoneAt: 0 });
  const recentZone = () => (Date.now() - tap.current.zoneAt < 400 ? tap.current.zone : undefined);
  const onDeckPick = useCallback((p: OpsPick) => {
    tap.current.at = Date.now(); tap.current.specific = true;
    setSelectedZone(null);
    setOpsPick({ ...p, zone: p.zone ?? (Date.now() - tap.current.zoneAt < 400 ? tap.current.zone : undefined) });
  }, []);
  const onMapClick = (lon: number, lat: number) => {
    const now = Date.now();
    if (tap.current.specific && now - tap.current.at < 400) return;
    tap.current.at = now; tap.current.specific = false;
    if (weatherOn || show.modelheat) setOpsPick({ lon, lat, zone: recentZone() });
  };
  const pickZone = (z: Parameters<typeof setSelectedZone>[0]) => {
    const now = Date.now();
    tap.current.zone = z; tap.current.zoneAt = now;
    if (tap.current.specific && now - tap.current.at < 400) { setOpsPick((p) => (p ? { ...p, zone: z } : p)); return; }
    if (weatherOn) { setOpsPick((p) => (p && now - tap.current.at < 400 ? { ...p, zone: z } : p)); return; }
    setSelectedZone(z);
  };

  const tq = Math.round(t * 4) / 4; // danger contours follow the timeline in 15-minute steps
  const opsLayers = useOpsLayers({ fd, t: tq, motion, perimeters, show, tierOf, countyRisk, evac, shelters, station, radiusMi, onPick: onDeckPick, dangerMode, modelLayer });
  const feedData = feedKeys.map((k) => feeds[k].data);
  const fLayers = useMemo(() => feedLayers(Object.fromEntries(feedKeys.map((k, i) => [k, feedData[i]])), { ...show, psps: show.outages }, onDeckPick, zoomedIn, hifld),
    [...feedData, ...feedKeys.map((k) => show[k]), onDeckPick, zoomedIn, hifld]); // eslint-disable-line react-hooks/exhaustive-deps
  // spread particles read their emission points through a ref, so an hour change never restarts the flow
  const spreadRef = useRef<SpreadSource[]>([]);
  const hourNow = Math.round(t);
  useEffect(() => { spreadRef.current = spreadSources(perimeters, fd, hourNow); }, [perimeters, fd, hourNow]);
  const tzShort = new Intl.DateTimeFormat("en-US", { timeZone: "America/Los_Angeles", timeZoneName: "short" }).formatToParts(new Date()).find((p) => p.type === "timeZoneName")?.value ?? "PT";
  const hotLayers = useMemo(() => hotspotLayers(clusters, show.hotspots, detailZoom, onDeckPick, tzShort), [clusters, show.hotspots, detailZoom, onDeckPick, tzShort]);
  const below = useMemo(() => [...opsLayers.below, ...fLayers.below], [opsLayers.below, fLayers.below]);
  const above = useMemo(() => [...opsLayers.above, ...fLayers.above, ...hotLayers], [opsLayers.above, fLayers.above, hotLayers]);

  // what the detail card adds for the heat maps at the picked point
  const detailExtras = useMemo(() => {
    if (!opsPick) return {};
    const tile = tileIdx && show.modelheat ? tileAt(tileIdx, opsPick.lon, opsPick.lat) : null;
    const k = opsLayers.peak ? maskIndex(opsPick.lon, opsPick.lat) : -1;
    return {
      model: tile && tiles ? describeTile(tile, tiles) : null,
      peakHour: k >= 0 && opsLayers.peak && !Number.isNaN(opsLayers.peak.grid[k]) ? { score: opsLayers.peak.grid[k], hour: opsLayers.peak.hour[k] } : null,
      dangerMode: show.danger ? dangerMode : null,
    };
  }, [opsPick, tileIdx, tiles, show.modelheat, show.danger, opsLayers.peak, dangerMode]);
  const detailEl = opsPick ? <OpsDetail pick={opsPick} fd={fd} t={t} unit={unit} countyRisk={countyRisk} onClose={() => setOpsPick(null)} {...detailExtras} /> : null;
  // after a tap outside the map (heat list, watch list): bring the map into view under the sticky header
  const showMapAndCard = () => {
    const el = document.querySelector('[data-testid="ops-map"]');
    if (el) window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - 80, behavior: motion ? "smooth" : "auto" });
  };

  const flyTo = (r: WatchRow) => {
    setPlaying(false);
    setT(r.peakHour);
    if (map) { map.panTo({ lat: r.lat, lng: r.lon }); if ((map.getZoom() ?? 7) < 9) map.setZoom(9); }
    setOpsPick({ lon: r.lon, lat: r.lat, title: `${r.county || "California"}: peak at ${forecast.f?.times[r.peakHour]?.slice(11, 16) ?? ""}` });
    setSheetOpen(false); // on phones the sheet covers the map: drop it so the move is visible
    document.querySelector('[data-testid="ops-map"]')?.scrollIntoView({ block: "start", behavior: motion ? "smooth" : "auto" });
  };

  return (
    <div className="space-y-4 pb-44 lg:pb-0">
      <div>
        <h1 className="text-3xl font-bold mb-2">Risk Map</h1>
        <p className="text-muted-foreground max-w-3xl">
          Each area's chance today that a wildfire starts and grows past 1,000 acres, with active fires, the next 12 hours of wind and fire danger, and where to get ready first.
        </p>
        <p className="mt-1 text-sm tabular-nums" role="status">
          {calfire === undefined ? "Loading CAL FIRE incidents…" : calfire === null ? "CAL FIRE incident feed did not load." : `CAL FIRE: ${calfire} active incident${calfire === 1 ? "" : "s"}`}
          {perimeters?.features ? ` · NIFC: ${perimeters.features.length} active fire outlines` : ""}
        </p>
        {newHeat.length > 0 && (
          // the most actionable fact on the page: heat no known fire explains; each spot one tap away
          <div className="mt-2 max-w-xl">
            <button type="button" aria-expanded={heatOpen} aria-controls="new-heat-list" onClick={() => setHeatOpen(!heatOpen)}
              className="inline-flex min-h-11 items-center gap-2 rounded-md border px-3 text-sm font-medium hover:bg-muted" data-testid="new-heat">
              <span aria-hidden="true" className="inline-block h-3 w-3 rounded-full" style={{ border: "3px solid rgb(34,211,238)" }} />
              {newHeat.length} new heat spot{newHeat.length === 1 ? "" : "s"} outside known fires (last {hotHours} h)
              <CaretDown size={16} aria-hidden="true" className="fs-ops-caret" style={{ transform: heatOpen ? "rotate(180deg)" : "none" }} />
            </button>
            {heatOpen && (
              <ul id="new-heat-list" className="fs-ops-legend mt-1 max-h-72 divide-y overflow-y-auto rounded-md border text-sm" style={{ overscrollBehavior: "contain" }}>
                {newHeat.map((c) => {
                  const band = frpBand(c.maxFrp);
                  return (
                    <li key={c.id}>
                      <button type="button" onClick={() => {
                        setShow({ ...show, hotspots: true });
                        setSheetOpen(false); // on phones the sheet would cover the spot we fly to
                        if (map) { map.panTo({ lat: c.lat, lng: c.lon }); if ((map.getZoom() ?? 7) < 10) map.setZoom(10); }
                        onDeckPick({ lon: c.lon, lat: c.lat, ...(() => { const d = describe(c, tzShort); return { title: d.title, text: d.text, info: d.rows }; })() });
                        showMapAndCard();
                      }} className="flex min-h-11 w-full items-center gap-3 px-3 py-1.5 text-left hover:bg-muted/60">
                        <span aria-hidden="true" className="inline-block h-3 w-3 shrink-0 rounded-sm" style={{ background: `rgb(${band.rgb.join(",")})` }} />
                        <span className="min-w-0 flex-1">
                          <span className="block font-medium">{countyAt(c.lon, c.lat) ? `${countyAt(c.lon, c.lat)} County` : "Offshore or on the state line"}</span>
                          <span className="block text-xs text-muted-foreground tabular-nums">
                            {c.count} detection{c.count === 1 ? "" : "s"} · {band.word} intensity · {Math.round(c.latestAge)} h ago
                          </span>
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}
      </div>

      <div className="fs-ops-grid">
        <div className="min-w-0">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <MapTrifold size={20} weight="duotone" aria-hidden="true" />
            <select aria-label="Area size for risk levels" value={zoneLevel} onChange={(e) => setZoneLevel(e.target.value as ZoneLevel)} className="min-h-11 rounded-md border bg-background px-2 text-sm">
              <option value="counties">Counties (58)</option>
              <option value="zip-codes">ZIP Codes (1,769)</option>
              <option value="neighborhoods">Cities &amp; neighborhoods (2,834)</option>
              <option value="census-tracts">Census Tracts (8,041)</option>
            </select>
            <select aria-label="Map type" value={mapTypeId} onChange={(e) => setMapTypeId(e.target.value as any)} className="min-h-11 rounded-md border bg-background px-2 text-sm">
              <option value="satellite">Satellite</option>
              <option value="terrain">Terrain</option>
              <option value="roadmap">Roadmap</option>
              <option value="hybrid">Hybrid</option>
            </select>
          </div>
          <div className="fs-ops-maph relative w-full overflow-hidden rounded-lg border" data-testid="ops-map"
            onKeyDown={(e) => { if (e.key === " " && (e.target as HTMLElement).tagName !== "BUTTON") { e.preventDefault(); setPlaying(!playing); } }}>
            <GoogleMap
              id="risk-map"
              style={{ width: '100%', height: '100%' }}
              defaultCenter={{ lat: 36.7, lng: -119.8 }}
              defaultZoom={7}
              mapTypeId={mapTypeId}
              gestureHandling="greedy"
              mapTypeControl={false}
              streetViewControl={false}
              onClick={(e) => { const ll = e.detail.latLng; if (ll) onMapClick(ll.lng, ll.lat); }}
            >
              {zoneLevel === "counties" && (
                <CountyRiskOverlay visible={show.zones} onCountyClick={(name, risk) => pickZone({ ...risk, name, level: "County" })} />
              )}
              {zoneLevel === "zip-codes" && (
                <ZipCodeRiskOverlay visible={show.zones} onZoneClick={(name, risk) => pickZone({ ...risk, name, level: "ZIP Code" })} />
              )}
              {zoneLevel === "census-tracts" && (
                <CensusTractRiskOverlay visible={show.zones} onZoneClick={(name, risk) => pickZone({ ...risk, name, level: "Census Tract" })} />
              )}
              {zoneLevel === "neighborhoods" && (
                <NeighborhoodRiskOverlay visible={show.zones} onZoneClick={(name, risk) => pickZone({ ...risk, name, level: "City / neighborhood" })} />
              )}
              {/* Fire outlines plus the ops layers share one overlay above the zones; wind particles ride on top. */}
              <FirePerimetersOverlay showFires={show.fires} layersBelow={below} layersAbove={above} onPerimeters={setPerimeters} />
              <WindParticles mode="spread" field={fd} tRef={tRef} sourcesRef={spreadRef} enabled={show.spread && motion} />
              <WindParticles field={fd} tRef={tRef} enabled={show.wind && motion} />
              <HotspotPulse clusters={clusters} enabled={show.hotspots && motion} />
            </GoogleMap>
                  {selectedZone && (
                    <div
                      role="dialog"
                      aria-label={`${selectedZone.name} risk details`}
                      style={{
                        position: 'absolute',
                        left: 12,
                        top: 12,
                        zIndex: 1000,
                        background: 'white',
                        border: '1px solid #e5e7eb',
                        borderRadius: 8,
                        padding: 14,
                        boxSizing: 'border-box',
                        minWidth: 'min(240px, calc(100% - 24px))',
                        maxWidth: 'min(320px, calc(100% - 24px))',
                        // The map box is h-96 with overflow-hidden: 75vh overflowed it and cut off the bottom rows.
                        maxHeight: 'calc(100% - 24px)',
                        overflowY: 'auto',
                        boxShadow: '0 10px 15px -3px rgba(0,0,0,0.1), 0 4px 6px -4px rgba(0,0,0,0.05)',
                        fontSize: 12,
                        lineHeight: 1.55,
                      }}
                    >
                      <button
                        onClick={() => setSelectedZone(null)}
                        aria-label="Close zone details"
                        style={{ position: 'absolute', top: 0, right: 0, width: 44, height: 44, background: 'none', border: 'none', cursor: 'pointer', fontSize: 20, color: '#4b5563' }}
                      ><X size={18} aria-hidden="true" /></button>
                      <div style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: 0.5, color: '#4b5563', marginBottom: 4, paddingRight: 32 }}>{selectedZone.level}</div>
                      <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 8, paddingRight: 32 }}>{selectedZone.name}</div>
                      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8, marginBottom: 10 }}>
                        <span style={{ background: zoneLabelColors(selectedZone.label, selectedZone.risk_score).bg, color: zoneLabelColors(selectedZone.label, selectedZone.risk_score).fg, padding: '2px 8px', borderRadius: 999, fontSize: 11, fontWeight: 600 }}>
                          {selectedZone.label}
                        </span>
                        <span style={{ color: '#374151', fontWeight: 600 }}>{(selectedZone.risk_score * 100).toFixed(0)}% risk score</span>
                        {selectedZone.data_quality === 'default' && (
                          <span title="Some inputs fell back to interpolated defaults while live data loads" style={{ background: '#fef3c7', color: '#92400e', padding: '2px 6px', borderRadius: 6, fontSize: 11, fontWeight: 600 }}>approximate</span>
                        )}
                      </div>
                      {selectedZone.features ? (
                        <div style={{ display: 'grid', gridTemplateColumns: '1fr', gap: 6 }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                            <span><Leaf size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> <strong>Vegetation greenness (EVI)</strong></span>
                            <span style={{ fontVariantNumeric: 'tabular-nums' }}>{selectedZone.features.evi?.toFixed(3)}</span>
                          </div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                            <span><ThermometerHot size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> <strong>Air temperature</strong></span>
                            <span style={{ fontVariantNumeric: 'tabular-nums' }}>{Number.isFinite(selectedZone.features.air_temp_encoded) ? ((((selectedZone.features.air_temp_encoded as number) * 0.02) - 273.15) * 9 / 5 + 32).toFixed(1) + '°F' : '—'}</span>
                          </div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                            <span><Wind size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> <strong>Wind speed</strong></span>
                            <span style={{ fontVariantNumeric: 'tabular-nums' }}>{selectedZone.features.wind?.toFixed(1) ?? '—'} m/s</span>
                          </div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                            <span><Drop size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> <strong>Relative humidity</strong></span>
                            <span style={{ fontVariantNumeric: 'tabular-nums' }}>{selectedZone.features.humidity?.toFixed(0) ?? '—'}%</span>
                          </div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                            <span><Mountains size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> <strong>Elevation</strong></span>
                            <span style={{ fontVariantNumeric: 'tabular-nums' }}>{Math.round(selectedZone.features.elevation ?? 0)} m</span>
                          </div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                            <span><Sun size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> <strong>Drought index (KBDI, 0 to 800)</strong></span>
                            <span style={{ fontVariantNumeric: 'tabular-nums' }}>{selectedZone.features.kbdi?.toFixed(0) ?? '—'}</span>
                          </div>
                        </div>
                      ) : (
                        <div role="status" style={{ fontSize: 12, color: '#4b5563' }}>Parameter breakdown loading…</div>
                      )}
                      {(selectedZone.model ?? 'v3.4') !== 'v3.4' && (
                        <div style={{ marginTop: 12 }}><ZoneV35Details zone={selectedZone} /></div>
                      )}
                    </div>
                  )}
          </div>
          {opsPick && !desktop && (
            <OpsDetail pick={opsPick} fd={fd} t={t} unit={unit} countyRisk={countyRisk} onClose={() => setOpsPick(null)} {...detailExtras} />
          )}
                {/* Map Legend — Risk Zones mirror the canonical NFDRS 5-tier
                    model from lib/riskTiers.ts (same scale the backend uses). */}
                <div className="mt-3 bg-gray-50 rounded-lg p-4 space-y-4">
                  <div>
                    <h4 className="font-semibold text-sm mb-1">Risk level</h4>
                    <p className="text-xs text-muted-foreground mb-2">Model estimate of the chance a fire starts and grows past 1,000 acres today. Five levels, 20 points each.</p>
                    <div className="grid grid-cols-2 md:grid-cols-3 gap-x-3 gap-y-1.5 text-sm">
                      {RISK_TIERS_ASC.map((t, i) => {
                        const upper = i === RISK_TIERS_ASC.length - 1 ? 1.0 : RISK_TIERS_ASC[i + 1].cutoff;
                        return (
                          <div key={t.label} className="flex items-center gap-2">
                            <div className="w-4 h-3 rounded border border-gray-300" style={{ backgroundColor: t.hex }} />
                            <span><strong>{t.label}</strong>{' '}
                              <span className="text-xs text-muted-foreground whitespace-nowrap">{(t.cutoff*100).toFixed(0)}–{(upper*100).toFixed(0)}%</span>
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                  <div>
                    <h4 className="font-semibold text-sm mb-1">Active fire outlines by containment</h4>
                    <p className="text-xs text-muted-foreground mb-2">Containment is how much of a fire's edge crews have under control.</p>
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
                      <div className="flex items-center gap-2">
                        <div className="w-4 h-3 rounded border border-gray-300" style={{ backgroundColor: "#dc2626" }} />
                        <span>0–24 % (red)</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <div className="w-4 h-3 rounded border border-gray-300" style={{ backgroundColor: "#f97316" }} />
                        <span>25–49 % (orange)</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <div className="w-4 h-3 rounded border border-gray-300" style={{ backgroundColor: "#facc15" }} />
                        <span>50–99 % (yellow)</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <div className="w-4 h-3 rounded border border-gray-300" style={{ backgroundColor: "#ffffff" }} />
                        <span>100 % (white, hidden)</span>
                      </div>
                    </div>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    Sources: fire outlines from NIFC WFIGS perimeters (fully contained fires are hidden); risk levels from the FireScope model. Tap or click an area for the inputs behind its score.
                  </p>
                </div>
          <p className="mt-3 flex items-start gap-2 text-sm">
            <WarningCircle size={18} weight="duotone" aria-hidden="true" className="mt-0.5 shrink-0" />
            <span>
              Planning aid, not an official forecast. Always follow NWS Red Flag Warnings and incident command.{" "}
              <a className="underline" href="https://www.weather.gov/fire" target="_blank" rel="noreferrer">NWS fire weather</a> ·{" "}
              <a className="underline" href="https://www.nifc.gov/fire-information/nfn" target="_blank" rel="noreferrer">NIFC fire news</a> ·{" "}
              <a className="underline" href="https://www.fire.ca.gov/incidents" target="_blank" rel="noreferrer">CAL FIRE incidents</a>
            </span>
          </p>
        </div>

        <OpsPanel show={show} setShow={setShow} t={t} setT={setT} playing={playing} setPlaying={setPlaying} forecast={forecast} unit={unit} setUnit={setUnit} status={allStatus} open={sheetOpen} setOpen={setSheetOpen} hifld={hifld} setHifld={setHifld} hotHours={hotHours} setHotHours={setHotHours}
          dangerMode={dangerMode} setDangerMode={setDangerMode} model={tiles ? { model: tiles.model, date: tiles.date } : null} detail={desktop ? detailEl : null}>
          {forecast.f ? (
            <WatchList f={forecast.f} cellCounty={cellCounty} tierOf={tierOf} fires={fires} unit={unit} station={station} setStation={setStation} radiusMi={radiusMi} setRadiusMi={setRadiusMi} onSelect={flyTo} facilities={feeds.facilities.data?.features ?? null} />
          ) : (
            <div className="space-y-2">
              <h3 className="text-sm font-semibold">Highest heat zones, next 12 h</h3>
              <p className="text-xs text-muted-foreground">Ranks areas by the highest Hot-Dry-Windy in the next 12 hours; FireScope risk breaks ties.</p>
              <button type="button" onClick={() => setShow({ ...show, danger: true })} className="min-h-11 w-full rounded-md border bg-background text-sm hover:bg-muted">Load the 12-hour forecast</button>
            </div>
          )}
        </OpsPanel>
      </div>
    </div>
  );
}
