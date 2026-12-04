// Compare years: up to 10 maps, two per row (one per row on phones), one shared camera, and one table with a row
// per year (each later year shows its change against the first). Loaded only when the Compare view opens.
import { useCallback, useEffect, useRef, useState } from "react";
import { Map as GoogleMap, useMap } from "@vis.gl/react-google-maps";
import { GoogleMapsOverlay } from "@deck.gl/google-maps";
import { GeoJsonLayer } from "@deck.gl/layers";
import { Plus, X } from "@phosphor-icons/react";
import { Button } from "./ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";
import { loadPerims, loadDinsSummary, damageIndex, colorForAcres } from "./history";

const DINS_START = 2013;
const MAX_YEARS = 10;
type YearData = { state: "loading" | "ok" | "error"; fires: number; acres: number; destroyed: number | null };
const LOADING: YearData = { state: "loading", fires: 0, acres: 0, destroyed: null };

function useYear(year: number): YearData {
  const [d, setD] = useState<YearData>(LOADING);
  useEffect(() => {
    let off = false;
    setD(LOADING);
    Promise.all([
      loadPerims(year, true),
      year >= DINS_START ? loadDinsSummary(year).catch(() => null) : Promise.resolve(null),
    ]).then(([p, sum]) => {
      if (off) return;
      const acres = p.feats.reduce((s: number, f: any) => s + (Number(f?.properties?.GIS_ACRES) || 0), 0);
      let destroyed: number | null = null;
      if (sum) { destroyed = 0; for (const v of damageIndex(sum).values()) destroyed += v.destroyed; }
      setD({ state: "ok", fires: p.feats.length, acres, destroyed });
    }, () => { if (!off) setD({ ...LOADING, state: "error" }); });
    return () => { off = true; };
  }, [year]);
  return d;
}

// Burn areas for one compare map (same size colors as the main map), plus registration with the shared camera.
function MapContents({ year, onMap }: { year: number; onMap: (m: google.maps.Map | null) => void }) {
  const map = useMap();
  const ref = useRef<GoogleMapsOverlay | null>(null);
  const [feats, setFeats] = useState<any[] | null>(null);
  useEffect(() => {
    if (!map) return;
    onMap(map);
    const o = new GoogleMapsOverlay({ layers: [] });
    o.setMap(map); ref.current = o;
    return () => { onMap(null); o.setMap(null); o.finalize(); ref.current = null; };
  }, [map, onMap]);
  useEffect(() => {
    let off = false;
    setFeats(null);
    loadPerims(year, true).then((p) => { if (!off) setFeats(p.feats); }, () => { if (!off) setFeats([]); });
    return () => { off = true; };
  }, [year]);
  useEffect(() => {
    ref.current?.setProps({ layers: feats?.length ? [new GeoJsonLayer({
      id: `cmp-${year}`, data: { type: "FeatureCollection", features: feats } as any, pickable: false, stroked: true, filled: true,
      lineWidthMinPixels: 2, getLineColor: (f: any) => colorForAcres(f.properties.GIS_ACRES || 0),
      getFillColor: (f: any) => { const c = colorForAcres(f.properties.GIS_ACRES || 0); return [c[0], c[1], c[2], 150]; },
    })] : [] });
  }, [feats, year, map]);
  return null;
}

const fmt = (n: number) => Math.round(n).toLocaleString();
const signed = (n: number) => (n === 0 ? "no change" : `${n > 0 ? "+" : "−"}${fmt(Math.abs(n))}`);

function Pane({ slot, year, years, taken, canRemove, coarse, onYear, onRemove, onData, onMap }: {
  slot: number; year: number; years: number[]; taken: number[]; canRemove: boolean; coarse: boolean;
  onYear: (y: number) => void; onRemove: () => void; onData: (slot: number, d: YearData) => void; onMap: (slot: number, m: google.maps.Map | null) => void;
}) {
  const data = useYear(year);
  useEffect(() => { onData(slot, data); }, [slot, data, onData]);
  const reg = useCallback((m: google.maps.Map | null) => onMap(slot, m), [slot, onMap]);
  const id = `history-cmp-${slot}`;
  return (
    <div className="space-y-2 min-w-0">
      <div className="flex items-center gap-2">
        <span id={`${id}-label`} className="text-sm text-muted-foreground">Year {slot + 1}</span>
        <Select value={String(year)} onValueChange={(v) => onYear(Number(v))}>
          <SelectTrigger className="w-24" aria-labelledby={`${id}-label`} style={{ minHeight: 44 }}><SelectValue /></SelectTrigger>
          <SelectContent style={{ maxHeight: "14rem" }}>
            {years.map((y) => <SelectItem key={y} value={String(y)} disabled={y !== year && taken.includes(y)}>{y}</SelectItem>)}
          </SelectContent>
        </Select>
        {canRemove && (
          <Button type="button" variant="ghost" size="icon" onClick={onRemove} aria-label={`Remove ${year} from the comparison`}
            className="ml-auto" style={{ minHeight: 44, minWidth: 44 }}>
            <X className="h-4 w-4" aria-hidden="true" />
          </Button>
        )}
      </div>
      <div className="relative w-full h-72 rounded-lg overflow-hidden border">
        <GoogleMap id={id} style={{ width: "100%", height: "100%" }} defaultCenter={{ lat: 36.7, lng: -119.8 }} defaultZoom={5}
          mapTypeId="terrain" gestureHandling={coarse ? "cooperative" : "greedy"} disableDefaultUI>
          <MapContents year={year} onMap={reg} />
        </GoogleMap>
        <span className="absolute rounded-md border bg-background/95 font-semibold tabular-nums shadow-sm"
          style={{ top: 10, right: 10, padding: "2px 10px", fontSize: "1.5rem", lineHeight: 1.3 }} aria-hidden="true">{year}</span>
      </div>
    </div>
  );
}

export default function HistoryCompare({ years, initialA, initialB, coarse }: { years: number[]; initialA: number; initialB: number; coarse: boolean }) {
  const [picked, setPicked] = useState<number[]>(() => [initialA, initialB]);
  const [data, setData] = useState<Record<number, YearData>>({});
  const maps = useRef<Map<number, google.maps.Map>>(new Map());
  const [mapsVersion, setMapsVersion] = useState(0);

  const onData = useCallback((slot: number, d: YearData) => setData((p) => (p[slot] === d ? p : { ...p, [slot]: d })), []);
  const onMap = useCallback((slot: number, m: google.maps.Map | null) => {
    if (m) maps.current.set(slot, m); else maps.current.delete(slot);
    setMapsVersion((v) => v + 1);
  }, []);

  // One camera for every map: whichever map the user moves, the rest follow (the equality check stops ping-pong).
  useEffect(() => {
    const all = [...maps.current.values()];
    const ls = all.map((src) => src.addListener("bounds_changed", () => {
      const c = src.getCenter(), z = src.getZoom();
      if (!c || z == null) return;
      for (const dst of all) {
        if (dst === src) continue;
        if (dst.getZoom() !== z) dst.setZoom(z);
        if (!dst.getCenter()?.equals(c)) dst.setCenter(c);
      }
    }));
    return () => ls.forEach((l) => l.remove());
  }, [mapsVersion]);

  const addYear = () => setPicked((p) => {
    const next = years.find((y) => !p.includes(y) && y < Math.min(...p)) ?? years.find((y) => !p.includes(y));
    return next == null || p.length >= MAX_YEARS ? p : [...p, next];
  });
  const removeAt = (i: number) => {
    setPicked((p) => p.filter((_, j) => j !== i));
    setData((p) => { // slots after the removed one move up by one
      const out: Record<number, YearData> = {};
      for (const [k, v] of Object.entries(p)) { const n = Number(k); if (n < i) out[n] = v; else if (n > i) out[n - 1] = v; }
      return out;
    });
  };

  const first = picked[0];
  const cell = (y: number, d: YearData | undefined, k: "fires" | "acres" | "destroyed") => {
    if (!d || d.state === "loading") return { text: "Loading…", v: null as number | null };
    if (d.state === "error") return { text: "Couldn't load", v: null };
    if (k === "destroyed") {
      if (y < DINS_START) return { text: "No data found", note: `inspections start in ${DINS_START}`, v: null };
      return d.destroyed == null ? { text: "Couldn't load", v: null } : { text: fmt(d.destroyed), v: d.destroyed };
    }
    if (d.fires === 0) return { text: "No data found", note: "no mapped fires", v: null };
    return { text: fmt(d[k]), v: d[k] };
  };
  const base = { fires: cell(first, data[0], "fires").v, acres: cell(first, data[0], "acres").v, destroyed: cell(first, data[0], "destroyed").v };

  return (
    <div className="space-y-4">
      <div className="grid gap-4 md:grid-cols-2">
        {picked.map((y, i) => (
          <Pane key={i} slot={i} year={y} years={years} taken={picked} canRemove={picked.length > 2} coarse={coarse}
            onYear={(v) => setPicked((p) => p.map((x, j) => (j === i ? v : x)))} onRemove={() => removeAt(i)} onData={onData} onMap={onMap} />
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" variant="outline" onClick={addYear} disabled={picked.length >= MAX_YEARS} style={{ minHeight: 44 }}>
          <Plus className="h-4 w-4 mr-2" aria-hidden="true" />Add a year
        </Button>
        <span className="text-sm text-muted-foreground">{picked.length} of {MAX_YEARS} years. All maps move together; outlines use the size colors in the key below the main map.</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm" aria-label={`Fire years compared: ${picked.join(", ")}`}>
          <thead>
            <tr className="border-b text-left text-muted-foreground">
              <th scope="col" className="py-2 pr-3 font-medium">Year</th>
              <th scope="col" className="py-2 pr-3 font-medium text-right">Fires mapped</th>
              <th scope="col" className="py-2 pr-3 font-medium text-right">Acres burned</th>
              <th scope="col" className="py-2 font-medium text-right">Buildings destroyed</th>
            </tr>
          </thead>
          <tbody>
            {picked.map((y, i) => (
              <tr key={i} className="border-b last:border-0">
                <th scope="row" className="py-2 pr-3 text-left font-medium tabular-nums">{y}</th>
                {(["fires", "acres", "destroyed"] as const).map((k) => {
                  const c = cell(y, data[i], k); const b = base[k];
                  return (
                    <td key={k} className={`py-2 pr-3 text-right tabular-nums ${c.v == null ? "text-muted-foreground" : ""}`}>
                      {c.text}
                      {"note" in c && c.note ? <span className="block text-xs">{c.note}</span> : null}
                      {i > 0 && c.v != null && b != null ? <span className="block text-xs text-muted-foreground">{signed(c.v - b)} vs {first}</span> : null}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
