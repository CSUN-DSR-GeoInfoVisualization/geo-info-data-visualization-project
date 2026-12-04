// Year vs year: two maps side by side (stacked on phones) with one shared camera, and one table of the
// differences. Loaded only when the Compare view opens. Uses the History page's per-year caches.
import { useEffect, useMemo, useRef, useState } from "react";
import { Map as GoogleMap, useMap } from "@vis.gl/react-google-maps";
import { GoogleMapsOverlay } from "@deck.gl/google-maps";
import { GeoJsonLayer } from "@deck.gl/layers";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";
import { loadPerims, loadDinsSummary, damageIndex, colorForAcres } from "./history";

const DINS_START = 2013;
type YearData = { state: "loading" | "ok" | "error"; fires: number; acres: number; destroyed: number | null };

function useYear(year: number): YearData {
  const [d, setD] = useState<YearData>({ state: "loading", fires: 0, acres: 0, destroyed: null });
  useEffect(() => {
    let off = false;
    setD({ state: "loading", fires: 0, acres: 0, destroyed: null });
    Promise.all([
      loadPerims(year, true),
      year >= DINS_START ? loadDinsSummary(year).catch(() => null) : Promise.resolve(null),
    ]).then(([p, sum]) => {
      if (off) return;
      const acres = p.feats.reduce((s: number, f: any) => s + (Number(f?.properties?.GIS_ACRES) || 0), 0);
      let destroyed: number | null = null;
      if (sum) { destroyed = 0; for (const v of damageIndex(sum).values()) destroyed += v.destroyed; }
      setD({ state: "ok", fires: p.feats.length, acres, destroyed });
    }, () => { if (!off) setD({ state: "error", fires: 0, acres: 0, destroyed: null }); });
    return () => { off = true; };
  }, [year]);
  return d;
}

// Burn areas for one compare map: same size colors as the main map, not clickable (the main map has the details).
function Perimeters({ year }: { year: number }) {
  const map = useMap();
  const ref = useRef<GoogleMapsOverlay | null>(null);
  const [feats, setFeats] = useState<any[] | null>(null);
  useEffect(() => {
    if (!map) return;
    const o = new GoogleMapsOverlay({ layers: [] });
    o.setMap(map); ref.current = o;
    return () => { o.setMap(null); o.finalize(); ref.current = null; };
  }, [map]);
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

// One camera for both maps: whichever map the user moves, the other follows (the equality check stops ping-pong).
function SyncCameras() {
  const a = useMap("history-cmp-a"), b = useMap("history-cmp-b");
  useEffect(() => {
    if (!a || !b) return;
    const link = (src: google.maps.Map, dst: google.maps.Map) => src.addListener("bounds_changed", () => {
      const c = src.getCenter(), z = src.getZoom();
      if (!c || z == null) return;
      if (dst.getZoom() !== z) dst.setZoom(z);
      if (!dst.getCenter()?.equals(c)) dst.setCenter(c);
    });
    const l1 = link(a, b), l2 = link(b, a);
    return () => { l1.remove(); l2.remove(); };
  }, [a, b]);
  return null;
}

const fmt = (n: number) => Math.round(n).toLocaleString();
const signed = (n: number) => (n === 0 ? "no change" : `${n > 0 ? "+" : "−"}${fmt(Math.abs(n))}`);

export default function HistoryCompare({ years, initialA, initialB, coarse }: { years: number[]; initialA: number; initialB: number; coarse: boolean }) {
  const [ya, setYa] = useState(initialA);
  const [yb, setYb] = useState(initialB);
  const A = useYear(ya), B = useYear(yb);

  const rows = useMemo(() => {
    const cell = (y: number, d: YearData, k: "fires" | "acres" | "destroyed") => {
      if (d.state === "loading") return { text: "Loading…", v: null as number | null };
      if (d.state === "error") return { text: "Couldn't load", v: null };
      if (k === "destroyed") {
        if (y < DINS_START) return { text: "No data found", note: `inspections start in ${DINS_START}`, v: null };
        return d.destroyed == null ? { text: "Couldn't load", v: null } : { text: fmt(d.destroyed), v: d.destroyed };
      }
      if (d.fires === 0) return { text: "No data found", note: "no mapped fires", v: null };
      return { text: fmt(d[k]), v: d[k] };
    };
    return ([["Fires mapped", "fires"], ["Acres burned", "acres"], ["Buildings destroyed", "destroyed"]] as const).map(([label, k]) => {
      const a = cell(ya, A, k), b = cell(yb, B, k);
      return { label, a, b, diff: a.v != null && b.v != null ? signed(b.v - a.v) : "n/a" };
    });
  }, [ya, yb, A, B]);

  const pane = (id: string, label: string, year: number, setYear: (y: number) => void) => (
    <div className="space-y-2 min-w-0">
      <div className="flex items-center gap-2">
        <span id={`${id}-label`} className="text-sm text-muted-foreground">{label}</span>
        <Select value={String(year)} onValueChange={(v) => setYear(Number(v))}>
          <SelectTrigger className="w-24" aria-labelledby={`${id}-label`} style={{ minHeight: 44 }}><SelectValue /></SelectTrigger>
          <SelectContent style={{ maxHeight: "14rem" }}>
            {years.map((y) => <SelectItem key={y} value={String(y)}>{y}</SelectItem>)}
          </SelectContent>
        </Select>
      </div>
      <div className="relative w-full h-72 rounded-lg overflow-hidden border">
        <GoogleMap id={id} style={{ width: "100%", height: "100%" }} defaultCenter={{ lat: 36.7, lng: -119.8 }} defaultZoom={5}
          mapTypeId="terrain" gestureHandling={coarse ? "cooperative" : "greedy"} disableDefaultUI>
          <Perimeters year={year} />
        </GoogleMap>
        <span className="absolute rounded-md border bg-background/95 font-semibold tabular-nums shadow-sm"
          style={{ top: 10, right: 10, padding: "2px 10px", fontSize: "1.5rem", lineHeight: 1.3 }} aria-hidden="true">{year}</span>
      </div>
    </div>
  );

  return (
    <div className="space-y-4">
      <SyncCameras />
      <div className="grid gap-4 md:grid-cols-2">
        {pane("history-cmp-a", "First year", ya, setYa)}
        {pane("history-cmp-b", "Compared with", yb, setYb)}
      </div>
      <p className="text-xs text-muted-foreground">Both maps move together. Fire outlines use the size colors in the key below the main map.</p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm" aria-label={`Fire year ${ya} compared with ${yb}`}>
          <thead>
            <tr className="border-b text-left text-muted-foreground">
              <th scope="col" className="py-2 pr-3 font-medium">Measure</th>
              <th scope="col" className="py-2 pr-3 font-medium text-right tabular-nums">{ya}</th>
              <th scope="col" className="py-2 pr-3 font-medium text-right tabular-nums">{yb}</th>
              <th scope="col" className="py-2 font-medium text-right">Change</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.label} className="border-b last:border-0">
                <th scope="row" className="py-2 pr-3 text-left font-medium">{r.label}</th>
                {[r.a, r.b].map((c, i) => (
                  <td key={i} className={`py-2 pr-3 text-right tabular-nums ${c.v == null ? "text-muted-foreground" : ""}`}>
                    {c.text}{"note" in c && c.note ? <span className="block text-xs">{c.note}</span> : null}
                  </td>
                ))}
                <td className="py-2 text-right tabular-nums">{r.diff}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
