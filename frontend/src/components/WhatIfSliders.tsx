import { useState } from "react";
import { ArrowCounterClockwise, Drop, Leaf, Mountains, ThermometerHot, UsersThree, Wind, type Icon } from "@phosphor-icons/react";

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

// Phosphor Duotone icons, as in the zone popups; aria-hidden so screen readers read the label.
const GROUPS: { key: string; label: string; icon: Icon }[] = [
  { key: "wind", label: "Wind", icon: Wind },
  { key: "heat", label: "Heat", icon: ThermometerHot },
  { key: "moisture", label: "Moisture and drought", icon: Drop },
  { key: "vegetation", label: "Vegetation", icon: Leaf },
  { key: "terrain", label: "Terrain", icon: Mountains },
  { key: "human", label: "People and infrastructure", icon: UsersThree },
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

// Typed values use the units people think in; the model's own scale is converted behind the scenes.
// Every conversion here is increasing, so the slider's min/max map straight onto the typed bounds.
type Human = { unit: string; to: (v: number) => number; from: (h: number) => number; dp: number };
const HUMAN: Record<string, Human> = {
  air_temp_encoded: { unit: "°F", to: (v) => ((v * 0.02 - 273.15) * 9) / 5 + 32, from: (f) => (((f - 32) * 5) / 9 + 273.15) / 0.02, dp: 0 },
  temp_anom: { unit: "°F", to: (v) => v * 1.8, from: (f) => f / 1.8, dp: 1 },
  pop_log: { unit: "people", to: (v) => Math.expm1(v), from: (n) => Math.log1p(Math.max(0, n)), dp: 0 },
  wildland: { unit: "%", to: (v) => v * 100, from: (p) => p / 100, dp: 0 },
  built: { unit: "%", to: (v) => v * 100, from: (p) => p / 100, dp: 0 },
  soil: { unit: "%", to: (v) => v * 100, from: (p) => p / 100, dp: 0 },
};
const human = (r: WhatIfInput): Human =>
  HUMAN[r.key] ?? { unit: r.unit, to: (v) => v, from: (x) => x, dp: Math.max(0, -Math.floor(Math.log10(r.step) + 1e-9)) };

/** Typed entry beside each slider: applies on Enter or leaving the field; Escape reverts. An
 *  out-of-range or non-numeric entry shows its error under the field and is not applied. */
function TypedValue({ r, v, disabled, onCommit }: {
  r: WhatIfInput; v: number | undefined; disabled: boolean; onCommit: (model: number) => void;
}) {
  const h = human(r);
  const [draft, setDraft] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const lo = h.to(r.min), hi = h.to(r.max);
  const fmt = (x: number) => x.toLocaleString(undefined, { maximumFractionDigits: h.dp });
  const shown = draft ?? (typeof v === "number" && Number.isFinite(v) ? h.to(v).toFixed(h.dp) : "");
  const id = `whatif-${r.key}-value`;
  const commit = () => {
    if (draft === null) return;
    const x = Number(draft.replace(/,/g, "").trim());
    if (draft.trim() === "" || !Number.isFinite(x)) { setErr(`Enter a number for ${r.label.toLowerCase()}`); return; }
    if (x < lo - 1e-9 || x > hi + 1e-9) { setErr(`Enter ${fmt(lo)} to ${fmt(hi)} ${h.unit}`); return; }
    setErr(null);
    setDraft(null);
    onCommit(Math.min(r.max, Math.max(r.min, h.from(x))));  // clamp float drift at the edges
  };
  return (
    <span className="flex flex-col" style={{ alignItems: "flex-end" }}>
      <span className="flex items-baseline gap-1">
        <input
          id={id}
          type="text"
          inputMode="decimal"
          value={shown}
          disabled={disabled}
          placeholder="no value"
          aria-label={`${r.label}, value in ${h.unit}`}
          aria-invalid={err ? true : undefined}
          aria-describedby={err ? `${id}-err` : undefined}
          onChange={(e) => { setDraft(e.target.value); setErr(null); }}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") { e.preventDefault(); commit(); }
            if (e.key === "Escape") { setDraft(null); setErr(null); }
          }}
          className="rounded border bg-background text-right"
          style={{ width: 84, height: 44, padding: "0 8px", fontSize: 14, fontVariantNumeric: "tabular-nums",
                   opacity: disabled ? 0.4 : 1, borderColor: err ? RED : undefined }}
        />
        <span className="text-muted-foreground" style={{ fontSize: 12 }}>{h.unit}</span>
      </span>
      {err && <span id={`${id}-err`} role="alert" style={{ fontSize: 12, color: RED }}>{err}</span>}
    </span>
  );
}

const differs = (a: number | undefined, b: number | undefined) =>
  typeof a === "number" && typeof b === "number" && Math.abs(a - b) > 1e-9;

export function WhatIfSliders({ inputs, values, live, disabled, onChange, onResetKeys }: {
  inputs: WhatIfInput[]; values: Values; live: Values; disabled: boolean;
  onChange: (key: string, v: number) => void; onResetKeys: (keys: string[]) => void;
}) {
  return (
    <div className="space-y-2">
      {GROUPS.map(({ key: g, label, icon: GroupIcon }) => {
        const rows = inputs.filter((i) => i.group === g);
        if (!rows.length) return null;
        const changed = rows.filter((r) => differs(values[r.key], live[r.key])).map((r) => r.key);
        return (
          <details key={g} className="rounded-md border bg-background" open={g === "wind" || g === "moisture"}>
            <summary className="flex items-center gap-2 px-3 py-2 text-xs font-medium cursor-pointer select-none rounded-md" style={{ minHeight: 44 }}>
              <GroupIcon size={16} aria-hidden="true" />
              <span>{label}</span>
              <span className="text-muted-foreground" style={{ fontWeight: 400 }}>{rows.length} inputs</span>
              {changed.length > 0 && (
                <span style={{ marginLeft: "auto", fontWeight: 600, fontSize: 12, color: RED }}>{changed.length} changed</span>
              )}
            </summary>
            <div className="px-3 space-y-3" style={{ paddingTop: 4, paddingBottom: 12 }}>
              {rows.map((r) => {
                const v = values[r.key];
                const lv = live[r.key];
                const id = `whatif-${r.key}`;
                const has = typeof v === "number" && Number.isFinite(v);
                const pos = has ? Math.min(r.max, Math.max(r.min, v as number)) : (r.min + r.max) / 2;
                return (
                  <div key={r.key}>
                    <div className="flex items-start justify-between gap-2">
                      <label htmlFor={id} className="text-xs font-medium" style={{ paddingTop: 13 }}>{r.label}</label>
                      <TypedValue r={r} v={v} disabled={disabled} onCommit={(x) => onChange(r.key, x)} />
                    </div>
                    <div className="flex items-baseline justify-between gap-2 text-muted-foreground" style={HINT}>
                      <span>{WHY[r.key] ?? ""}</span>
                      {differs(v, lv) && <span className="whitespace-nowrap" style={{ color: RED, fontVariantNumeric: "tabular-nums" }}>was {show(r.key, lv, r.unit)}</span>}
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
                      className="w-full"
                      style={{ touchAction: "manipulation", accentColor: ACCENT, height: 44, display: "block",
                               opacity: disabled ? 0.4 : 1, cursor: disabled ? "not-allowed" : "pointer" }}
                    />
                  </div>
                );
              })}
              {changed.length > 0 && (
                <button
                  type="button"
                  onClick={() => onResetKeys(changed)}
                  disabled={disabled}
                  className="inline-flex items-center gap-1 text-xs text-muted-foreground rounded"
                  style={{ minHeight: 44 }}
                >
                  <ArrowCounterClockwise size={16} aria-hidden="true" /> Reset {label.toLowerCase()} to live
                </button>
              )}
            </div>
          </details>
        );
      })}
    </div>
  );
}
