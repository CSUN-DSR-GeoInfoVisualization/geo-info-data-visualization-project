import { Wind, Thermometer, Droplets, Leaf, Mountain, Users, RotateCcw } from "lucide-react";
import type { LucideIcon } from "lucide-react";

/**
 * Research-page what-if sliders: every input the live model uses (served by
 * /research/what-if/inputs), grouped by factor. Plain labels and a one-line "why"
 * by default; exact units sit beside each value. A changed value is marked in text
 * ("was ..."), never by color alone (WCAG 2.2 AA).
 */
export type WhatIfInput = {
  key: string; label: string; unit: string; min: number; max: number; step: number;
  group: string; direction: number;
};
type Values = Record<string, number | undefined>;

const GROUPS: { key: string; label: string; icon: LucideIcon }[] = [
  { key: "wind", label: "Wind", icon: Wind },
  { key: "heat", label: "Heat", icon: Thermometer },
  { key: "moisture", label: "Moisture and drought", icon: Droplets },
  { key: "vegetation", label: "Vegetation", icon: Leaf },
  { key: "terrain", label: "Terrain", icon: Mountain },
  { key: "human", label: "People and infrastructure", icon: Users },
];

const WHY: Record<string, string> = {
  gust_event: "Strongest gust, today and yesterday",
  offshore_event: "Santa Ana / Diablo direction; above 0 is offshore",
  wind: "Average wind over the last week",
  air_temp_encoded: "Hotter air dries fuel",
  temp_anom: "Compared with 1991-2020 for this month",
  vpd_max_event: "How hard the air pulls moisture from fuel",
  rh_min_event: "Driest hour, today and yesterday",
  humidity: "Average humidity over the last week",
  rh_anom: "Compared with 1991-2020 for this month",
  fm100: "Dead branches 1-3 in; lower is drier",
  fm1000: "Logs 3-8 in; the slow, seasonal dryness",
  kbdi: "0 is saturated soil, 800 is severe drought",
  soil: "Top soil layer",
  rain_7d: "Recent rain wets fuels",
  evi: "How much live vegetation there is",
  veg_anom: "Below 0 means browner than normal (cured fuel)",
  elevation: "Altitude shapes local climate",
  slope: "Fire runs faster uphill",
  southness: "South-facing slopes dry out first",
  wildland: "Share of burnable land cover",
  built: "Share of built-up surface",
  pop_log: "Most fires are started by people",
  road_m: "Roadsides are common ignition points",
  tline_m: "Power lines started several major fires",
};

function show(key: string, v: number | undefined, unit: string): string {
  if (typeof v !== "number" || !Number.isFinite(v)) return "no live value";
  switch (key) {
    case "air_temp_encoded": return `${Math.round(((v * 0.02 - 273.15) * 9) / 5 + 32)}°F`;
    case "temp_anom": return `${v > 0 ? "+" : ""}${(v * 1.8).toFixed(1)}°F`;
    case "pop_log": return `${Math.round(Math.expm1(v)).toLocaleString()} people`;
    case "road_m": case "tline_m": return v >= 1000 ? `${(v / 1000).toFixed(1)} km` : `${Math.round(v)} m`;
    case "southness": return v > 0.33 ? "south-facing" : v < -0.33 ? "north-facing" : "east/west";
    case "wildland": case "built": return `${Math.round(v * 100)}%`;
    case "soil": return `${Math.round(v * 100)}%`;
    case "rh_anom": return `${v > 0 ? "+" : ""}${Math.round(v)} pts`;
    case "kbdi": case "humidity": case "rh_min_event": case "slope": case "elevation":
      return `${Math.round(v)}${unit === "%" ? "%" : unit === "°" ? "°" : unit === "m" ? " m" : ""}`;
    default: {
      const d = Math.abs(v) < 1 ? 2 : 1;
      return `${v.toFixed(d)}${["m/s", "kPa", "mm", "%"].includes(unit) ? ` ${unit}` : ""}`;
    }
  }
}

// Inline styles: this build only compiles Tailwind classes used elsewhere (arbitrary sizes and new
// accent colors silently drop), so the slider's own look is set here.
const RED = "#b91c1c";          // red-700: 6.5:1 on white, AA for small text
const ACCENT = "#dc2626";       // red-600: the site's primary red
const HINT = { fontSize: 12, lineHeight: 1.35 } as const;

const differs = (a: number | undefined, b: number | undefined) =>
  typeof a === "number" && typeof b === "number" && Math.abs(a - b) > 1e-9;

export function WhatIfSliders({ inputs, values, live, disabled, onChange, onResetKeys }: {
  inputs: WhatIfInput[]; values: Values; live: Values; disabled: boolean;
  onChange: (key: string, v: number) => void; onResetKeys: (keys: string[]) => void;
}) {
  return (
    <div className="space-y-2">
      {GROUPS.map(({ key: g, label, icon: Icon }) => {
        const rows = inputs.filter((i) => i.group === g);
        if (!rows.length) return null;
        const changed = rows.filter((r) => differs(values[r.key], live[r.key])).map((r) => r.key);
        return (
          <details key={g} className="rounded-md border bg-background" open={g === "wind" || g === "moisture"}>
            <summary className="flex items-center gap-2 px-3 py-2 text-xs font-medium cursor-pointer select-none rounded-md" style={{ minHeight: 44 }}>
              <Icon className="h-3.5 w-3.5 text-muted-foreground" aria-hidden="true" />
              <span>{label}</span>
              <span className="text-muted-foreground font-normal">{rows.length} inputs</span>
              {changed.length > 0 && (
                <span className="ml-auto font-semibold" style={{ fontSize: 12, color: RED }}>{changed.length} changed</span>
              )}
            </summary>
            <div className="px-3 pb-3 pt-1 space-y-3">
              {rows.map((r) => {
                const v = values[r.key];
                const lv = live[r.key];
                const id = `whatif-${r.key}`;
                const has = typeof v === "number" && Number.isFinite(v);
                const pos = has ? Math.min(r.max, Math.max(r.min, v as number)) : (r.min + r.max) / 2;
                return (
                  <div key={r.key}>
                    <div className="flex items-baseline justify-between gap-2">
                      <label htmlFor={id} className="text-xs font-medium">{r.label}</label>
                      <span className="text-xs tabular-nums text-foreground">{show(r.key, v, r.unit)}</span>
                    </div>
                    <div className="flex items-baseline justify-between gap-2 text-muted-foreground" style={HINT}>
                      <span>{WHY[r.key] ?? ""}</span>
                      {differs(v, lv) && <span className="tabular-nums whitespace-nowrap" style={{ color: RED }}>was {show(r.key, lv, r.unit)}</span>}
                    </div>
                    <input
                      id={id}
                      type="range"
                      min={r.min}
                      max={r.max}
                      step={r.step}
                      value={pos}
                      disabled={disabled}
                      aria-valuetext={show(r.key, v, r.unit)}
                      onChange={(e) => onChange(r.key, Number(e.target.value))}
                      className="w-full cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
                      style={{ touchAction: "manipulation", accentColor: ACCENT, height: 32 }}
                    />
                  </div>
                );
              })}
              {changed.length > 0 && (
                <button
                  type="button"
                  onClick={() => onResetKeys(changed)}
                  disabled={disabled}
                  className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground rounded"
                  style={{ minHeight: 44 }}
                >
                  <RotateCcw className="h-3 w-3" aria-hidden="true" /> Reset {label.toLowerCase()} to live
                </button>
              )}
            </div>
          </details>
        );
      })}
    </div>
  );
}
