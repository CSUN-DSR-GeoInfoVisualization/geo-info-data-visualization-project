import { useState } from "react";
import { Buildings, CloudLightning, CloudRain, Compass, Drop, Fire, Grains, Leaf, Lightning, Mountains, Plant, RoadHorizon, Sun, ThermometerHot, Tree, TreeEvergreen, UsersThree, Wind, type Icon } from "@phosphor-icons/react";

/**
 * v3.5 per-zone detail: real-world chance, percentile vs ordinary days, the model's
 * fire-weather inputs and the official USFS indices for the same tile. Same visual
 * vocabulary as the map popup rows (10px uppercase section labels, label/value rows,
 * tabular numbers) so it sits inside the existing popup and research panel unchanged.
 */
export interface V35Zone {
  model?: string;
  probability?: number;
  percentile?: number;
  grid_date?: string;
  inputs?: Partial<Record<InputKey, number | null>>;
  official?: { erc?: number | null; bi?: number | null; fm100?: number | null; fm1000?: number | null };
  features?: Partial<Record<BaseKey, number | null>>; // the 6 base inputs (zone.features)
}

export type InputKey =
  | "gust_event" | "offshore_event" | "rh_min_event" | "vpd_max_event" | "rain_7d" | "fm100" | "fm1000"
  | "temp_anom" | "rh_anom" | "soil" | "slope" | "southness" | "built" | "pop_log" | "road_m" | "tline_m" | "wildland" | "veg_anom"
  | "rh_max_overnight" | "wet_pct" | "tree_stress" | "years_since_fire"
  | "lightning_risk" | "spc_dry_thunder" | "own_dry_thunder" | "night_thunder" | "night_thunder_150" | "grass_share" | "shrub_share";

// Inputs added after v3.7 (v3.9, v3.15+, v4.0): a row appears only when the zone's model supplies the value
const V39_ONLY = new Set<InputKey>(["rh_max_overnight", "wet_pct", "tree_stress", "years_since_fire", "lightning_risk",
  "spc_dry_thunder", "own_dry_thunder", "night_thunder", "night_thunder_150", "grass_share", "shrub_share"]);
const share = (v: number | null | undefined) => (typeof v === "number" && Number.isFinite(v) ? `${Math.round(v * 100)}%` : "—");

const fmt = (v: number | null | undefined, digits: number, unit = "") =>
  typeof v === "number" && Number.isFinite(v) ? `${v.toFixed(digits)}${unit}` : "—";
const signed = (v: number | null | undefined, digits: number, unit: string) =>
  typeof v === "number" && Number.isFinite(v) ? `${v > 0 ? "+" : ""}${v.toFixed(digits)}${unit}` : "—";

// [key, icon, label, hint, render]; the first four are shown by default (highest-weight inputs)
export const INPUTS: [InputKey, Icon, string, string, (v: number | null | undefined) => string][] = [
  ["gust_event", Wind, "Peak gust", "Strongest gust, today and yesterday", (v) => fmt(v, 1, " m/s")],
  ["rh_min_event", Drop, "Lowest humidity", "Driest hour, today and yesterday", (v) => fmt(v, 0, "%")],
  ["rh_max_overnight", Drop, "Overnight humidity recovery", "How damp it got overnight; low means fuel never recovered", (v) => fmt(v, 0, "%")],
  ["fm100", Drop, "100-hour fuel moisture", "Dead branches 1-3 in; lower = drier", (v) => fmt(v, 1, "%")],
  ["rain_7d", CloudRain, "Rain, last 7 days", "Recent rain wets fuels", (v) => fmt(v, 1, " mm")],
  ["wet_pct", CloudRain, "Last winter's rain", "October to April total, compared with normal", (v) => fmt(v, 0, "% of normal")],
  ["offshore_event", Wind, "Offshore wind push", "Santa Ana / Diablo direction; above 0 = offshore", (v) => fmt(v, 1, " m/s")],
  ["vpd_max_event", Sun, "Peak drying power (VPD)", "How hard the air pulls moisture from fuel", (v) => fmt(v, 2, " kPa")],
  ["fm1000", Drop, "1000-hour fuel moisture", "Logs 3-8 in; the slow, seasonal dryness", (v) => fmt(v, 1, "%")],
  ["temp_anom", ThermometerHot, "Temperature vs normal", "Compared with 1991-2020 for this month", (v) => signed(typeof v === "number" ? v * 1.8 : v, 1, "°F")],
  ["rh_anom", Drop, "Humidity vs normal", "Compared with 1991-2020 for this month", (v) => signed(v, 0, " pts")],
  ["soil", Drop, "Soil moisture", "Top soil layer, volumetric", (v) => fmt(typeof v === "number" ? v * 100 : v, 0, "%")],
  ["slope", Mountains, "Slope", "Fire runs faster uphill", (v) => fmt(v, 0, "°")],
  ["southness", Compass, "Sun exposure", "South-facing slopes dry out first",
    (v) => (typeof v === "number" ? (v > 0.33 ? "South-facing" : v < -0.33 ? "North-facing" : "East/West") : "—")],
  ["built", Buildings, "Built-up area", "Share of built-up surface (GHSL + NLCD)", (v) => (typeof v === "number" ? `${Math.round(v * 100)}%` : "—")],
  ["pop_log", UsersThree, "People within 1 km", "Most fires are started by people", (v) => (typeof v === "number" ? Math.round(Math.expm1(v)).toLocaleString() : "—")],
  ["road_m", RoadHorizon, "Nearest road", "Roadsides are common ignition points", (v) => (typeof v === "number" ? (v >= 1000 ? `${(v / 1000).toFixed(1)} km` : `${Math.round(v)} m`) : "—")],
  ["tline_m", Lightning, "Nearest power line", "Transmission lines (CEC + HIFLD)", (v) => (typeof v === "number" ? (v >= 1000 ? `${(v / 1000).toFixed(1)} km` : `${Math.round(v)} m`) : "—")],
  ["veg_anom", Leaf, "Greenness vs normal", "Vegetation (NDVI) compared with 2003-2020; below 0 = drier, cured fuel", (v) => signed(v, 2, "")],
  ["tree_stress", Tree, "Stressed or dying trees", "Forest within 1 km hit by insects, disease or drought (USFS)", (v) => (typeof v === "number" ? `${Math.round(v * 100)}%` : "—")],
  ["years_since_fire", Fire, "Years since last fire", "Time since a mapped fire burned here", (v) => (typeof v === "number" ? (v >= 100 ? "Not since 1950" : `${Math.round(v)} yr`) : "—")],
  ["lightning_risk", Lightning, "Lightning risk today", "NOAA storm outlook plus thunder at nearby airports in the last 3 days", share],
  ["spc_dry_thunder", Lightning, "Dry thunderstorms forecast", "NOAA SPC fire-weather outlook this morning",
    (v) => (typeof v === "number" ? (v >= 2 ? "Scattered" : v >= 1 ? "Isolated" : "None") : "—")],
  ["own_dry_thunder", Lightning, "Thunder on a dry day", "Storm outlook combined with low humidity", (v) => fmt(v, 1, " of 6")],
  ["night_thunder", CloudLightning, "Thunder overnight, 50 km", "Share of nearby airport stations that reported thunder overnight", share],
  ["night_thunder_150", CloudLightning, "Thunder overnight, 150 km", "How widespread overnight thunder was; half or more starts many fires at once", share],
  ["grass_share", Grains, "Grass fuel", "Share of grass cover here (NLCD + LANDFIRE); grass ignites and spreads fastest", share],
  ["shrub_share", Plant, "Shrub fuel", "Share of shrub and chaparral cover here (NLCD + LANDFIRE)", share],
  ["wildland", TreeEvergreen, "Wildland", "Burnable land cover (NLCD + MODIS)", (v) => (typeof v === "number" ? (v >= 0.75 ? "Wildland" : v <= 0.25 ? "Developed / farmland" : "Mixed") : "—")],
];

// The 6 base inputs the model has used since v3.4, read from zone.features; INPUTS holds the rest.
export type BaseKey = "evi" | "air_temp_encoded" | "wind" | "humidity" | "elevation" | "kbdi";
export const BASE_INPUTS: [BaseKey, Icon, string, string, (v: number | null | undefined) => string][] = [
  ["kbdi", Sun, "Drought (KBDI)", "0 = saturated, 800 = severe drought", (v) => fmt(v, 0, " of 800")],
  ["humidity", Drop, "Humidity (7-day)", "Moist air slows how fast dead fuel dries", (v) => fmt(v, 0, "%")],
  ["wind", Wind, "Wind (7-day)", "Steady wind dries fuel and pushes fire", (v) => fmt(v, 1, " m/s")],
  ["air_temp_encoded", ThermometerHot, "Air temperature", "Hotter air dries fuel", (v) => (typeof v === "number" && Number.isFinite(v) ? `${((v * 0.02 - 273.15) * 9 / 5 + 32).toFixed(1)}°F` : "—")],
  ["evi", Leaf, "Vegetation greenness (EVI)", "More green plants means more fuel once it cures", (v) => fmt(v, 3)],
  ["elevation", Mountains, "Elevation", "Shapes local climate and vegetation", (v) => fmt(v, 0, " m")],
];

const labelStyle = { fontSize: 10, textTransform: "uppercase" as const, letterSpacing: 0.5, color: "#6b7280", marginBottom: 6 };
const rowStyle = { display: "flex", justifyContent: "space-between", gap: 12 };
const num = { fontVariantNumeric: "tabular-nums" as const, whiteSpace: "nowrap" as const };

function ordinal(n: number) {
  const r = Math.round(n);
  const s = r % 100 >= 11 && r % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[r % 10] || "th";
  return `${r}${s}`;
}

function chance(p: number) {
  if (!(p > 0)) return "—";
  const n = 1 / p;
  if (n > 1e6) return "under 1 in a million";
  return `1 in ${Math.round(n).toLocaleString()}`;
}

// includeBase: also list the 6 base inputs (only where no base block is shown above, e.g. the Research panel)
export function ZoneV35Details({ zone, includeBase = false }: { zone: V35Zone; includeBase?: boolean }) {
  const [all, setAll] = useState(false);
  if (!zone.model || !/^v[34]\./.test(zone.model) || zone.model === "v3.4") return null;
  const rows = [
    ...INPUTS.filter(([k]) => !V39_ONLY.has(k) || typeof zone.inputs?.[k] === "number").map(([k, I, l, h, r]) => ({ k, I, l, h, r, v: zone.inputs?.[k] })),
    ...(includeBase ? BASE_INPUTS.filter(([k]) => typeof zone.features?.[k] === "number").map(([k, I, l, h, r]) => ({ k, I, l, h, r, v: zone.features?.[k] })) : []),
  ];
  const shown = all ? rows : rows.slice(0, 4);
  const o = zone.official || {};
  return (
    <div style={{ fontSize: 12, lineHeight: 1.55 }}>
      <div style={{ color: "#374151", marginBottom: 10 }}>
        {typeof zone.percentile === "number" && (
          <div>Riskier than {Math.round(zone.percentile)}% of ordinary days in this region.</div>
        )}
        {typeof zone.probability === "number" && (
          <div>
            Chance a wildfire that grows past 1,000 acres starts here today:{" "}
            <strong style={num}>{chance(zone.probability)}</strong>
          </div>
        )}
      </div>

      <div style={labelStyle}>Fire weather and fuels</div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr", gap: 6 }}>
        {shown.map(({ k, I: RowIcon, l: label, h: hint, r: render, v }) => (
          <div key={k} style={rowStyle}>
            <span><strong><RowIcon size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> {label}:</strong><br /><span style={{ color: "#6b7280", fontSize: 11 }}>{hint}</span></span>
            <span style={num}>{render(v)}</span>
          </div>
        ))}
      </div>
      <button
        type="button"
        onClick={() => setAll((v) => !v)}
        aria-expanded={all}
        style={{ marginTop: 6, padding: "6px 0", minHeight: 32, background: "none", border: "none", cursor: "pointer", color: "#2563eb", fontSize: 11, fontWeight: 600 }}
      >
        {all ? "Show fewer inputs" : `Show all ${rows.length} inputs`}
      </button>

      <div style={{ ...labelStyle, marginTop: 8 }}>Official indices, same spot (USFS NFDRS via gridMET)</div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "4px 12px" }}>
        <div style={rowStyle}><span>Energy Release Component</span><span style={num}>{fmt(o.erc, 0)}</span></div>
        <div style={rowStyle}><span>Burning Index</span><span style={num}>{fmt(o.bi, 0)}</span></div>
        <div style={rowStyle}><span>100-hour fuel</span><span style={num}>{fmt(o.fm100, 1, "%")}</span></div>
        <div style={rowStyle}><span>1000-hour fuel</span><span style={num}>{fmt(o.fm1000, 1, "%")}</span></div>
      </div>
      <div style={{ marginTop: 8, fontSize: 10, color: "#6b7280" }}>
        FireScope {zone.model}{zone.grid_date ? ` · ${zone.grid_date}` : ""} · start × growth model, each input from 2+ sources
        (RTMA, ERA5, gridMET, PRISM, SMAP, USGS 3DEP, NLCD, LANDFIRE) except overnight thunder (airport stations only).
      </div>
    </div>
  );
}
