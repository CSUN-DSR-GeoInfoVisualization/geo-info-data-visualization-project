import { useState } from "react";
import { ArrowCounterClockwise, CaretDown, Drop, Leaf, Lightning, Mountains, ThermometerHot, UsersThree, Wind, type Icon } from "@phosphor-icons/react";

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
  { key: "lightning", label: "Lightning", icon: Lightning },
  { key: "vegetation", label: "Vegetation", icon: Leaf },
  { key: "terrain", label: "Terrain", icon: Mountains },
  { key: "human", label: "People and infrastructure", icon: UsersThree },
];

const WHY: Record<string, string> = {
  gust_event: "Strongest gust, today and yesterday",
  rh_max_overnight: "How damp it got overnight; low means fuel never recovered",
  wet_pct: "Last October to April rain, compared with normal",
  tree_stress: "Share of the nearby forest stressed by insects, disease or drought",
  years_since_fire: "Time since a mapped fire burned here (100 = not since 1950)",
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
  lightning_risk: "NOAA storm outlook plus thunder at nearby airports in the last 3 days",
  spc_dry_thunder: "NOAA SPC fire-weather outlook: 0 none, 1 isolated, 2 scattered dry storms",
  own_dry_thunder: "Storm outlook combined with low humidity",
  night_thunder: "Share of nearby airport stations (50 km) that reported thunder overnight",
  night_thunder_150: "The same within 150 km; half or more marks an outbreak that starts many fires at once",
  grass_share: "Grass ignites and spreads fastest",
  shrub_share: "Shrub and chaparral cover",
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
    case "rh_max_overnight": case "wet_pct": return `${Math.round(v)}%`;
    case "tree_stress": case "lightning_risk": case "night_thunder": case "night_thunder_150": case "grass_share": case "shrub_share":
      return `${Math.round(v * 100)}%`;
    case "years_since_fire": return v >= 100 ? "not since 1950" : `${Math.round(v)} yr`;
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
    <span className="flex flex-col" style={{ alignItems: "flex-end", flexShrink: 0 }}>
      <span className="fs-wi-field" style={{ borderColor: err ? RED : undefined, opacity: disabled ? 0.45 : 1 }}>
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
          className="fs-wi-input"
        />
        <span className="fs-wi-unit" aria-hidden="true">{h.unit}</span>
      </span>
      {err && <span id={`${id}-err`} role="alert" style={{ fontSize: 12, color: RED, marginTop: 4, maxWidth: 200, textAlign: "right" }}>{err}</span>}
    </span>
  );
}

// Scoped slider styles (2026-11-30, owner: "the sliders look a bit weird"): a compact value field with the unit
// inside, a slim filled track, a round thumb, and a focus ring on the thumb instead of a box around the track.
const WI_CSS = `
.fs-wi-row { padding: 10px 0; border-top: 1px solid #f1f1f4; }
.fs-wi-row:first-child { border-top: 0; }
.fs-wi-field { display: inline-flex; align-items: center; height: 34px; border: 1px solid #d4d4d8; border-radius: 8px;
  background: #fff; padding: 0 8px 0 4px; gap: 4px; }
.fs-wi-field:focus-within { border-color: ${ACCENT}; box-shadow: 0 0 0 3px ${ACCENT}33; }
.fs-wi-input { width: 4.5rem; border: 0; outline: none; background: transparent; text-align: right; font-size: 14px;
  font-variant-numeric: tabular-nums; color: #18181b; padding: 0; }
.fs-wi-unit { font-size: 12px; line-height: 1; color: #71717a; white-space: nowrap; }
.fs-wi-input { line-height: 1; }
.fs-wi-range { -webkit-appearance: none; appearance: none; display: block; width: 100%; height: 28px; margin: 6px 0 2px;
  background: transparent; touch-action: manipulation; }
.fs-wi-range:focus { outline: none; }
.fs-wi-range::-webkit-slider-runnable-track { height: 6px; border-radius: 999px;
  background: linear-gradient(to right, ${ACCENT} var(--pct), #e4e4e7 var(--pct)); }
.fs-wi-range::-moz-range-track { height: 6px; border-radius: 999px; background: #e4e4e7; }
.fs-wi-range::-moz-range-progress { height: 6px; border-radius: 999px; background: ${ACCENT}; }
.fs-wi-range::-webkit-slider-thumb { -webkit-appearance: none; appearance: none; width: 20px; height: 20px; margin-top: -7px;
  border-radius: 50%; background: #fff; border: 2px solid ${ACCENT}; box-shadow: 0 1px 3px rgba(0,0,0,.25); }
.fs-wi-range::-moz-range-thumb { width: 18px; height: 18px; border-radius: 50%; background: #fff; border: 2px solid ${ACCENT};
  box-shadow: 0 1px 3px rgba(0,0,0,.25); }
.fs-wi-range:focus-visible::-webkit-slider-thumb { box-shadow: 0 0 0 4px ${ACCENT}40; }
.fs-wi-range:focus-visible::-moz-range-thumb { box-shadow: 0 0 0 4px ${ACCENT}40; }
.fs-wi-group > summary { list-style: none; }
.fs-wi-group > summary::-webkit-details-marker { display: none; }
.fs-wi-caret { color: #71717a; }
.fs-wi-group[open] .fs-wi-caret { transform: rotate(180deg); }
.fs-wi-live { flex-shrink: 0; white-space: nowrap; font-variant-numeric: tabular-nums; color: #52525b; }
.fs-wi-was { flex-shrink: 0; white-space: nowrap; font-variant-numeric: tabular-nums; color: ${RED}; background: #fef2f2;
  border-radius: 999px; padding: 1px 8px; font-weight: 500; }
@media (prefers-reduced-motion: no-preference) {
  .fs-wi-field { transition: border-color .15s, box-shadow .15s; }
  .fs-wi-caret { transition: transform .2s cubic-bezier(.25,1,.5,1); }
}
/* touch screens: 44 px targets (ui-ux-pro-max touch-target-size) without making the desktop panel bulky */
@media (pointer: coarse) {
  .fs-wi-field { height: 44px; }
  .fs-wi-range { height: 44px; margin: 0; }
}
`;

const differs = (a: number | undefined, b: number | undefined) =>
  typeof a === "number" && typeof b === "number" && Math.abs(a - b) > 1e-9;

export function WhatIfSliders({ inputs, values, live, disabled, onChange, onResetKeys }: {
  inputs: WhatIfInput[]; values: Values; live: Values; disabled: boolean;
  onChange: (key: string, v: number) => void; onResetKeys: (keys: string[]) => void;
}) {
  return (
    <div className="space-y-2">
      <style>{WI_CSS}</style>
      {/* owner 2026-11-30: every group starts closed, with a prompt, and each input always shows its live value */}
      <p className="text-muted-foreground" style={HINT}>Open a group below to see its inputs and move the sliders.</p>
      {GROUPS.map(({ key: g, label, icon: GroupIcon }) => {
        const rows = inputs.filter((i) => i.group === g);
        if (!rows.length) return null;
        const changed = rows.filter((r) => differs(values[r.key], live[r.key])).map((r) => r.key);
        return (
          <details key={g} className="fs-wi-group rounded-md border bg-background">
            <summary className="flex items-center gap-2 px-3 py-2 text-xs font-medium cursor-pointer select-none rounded-md" style={{ minHeight: 44 }}>
              <GroupIcon size={16} aria-hidden="true" />
              <span>{label}</span>
              <span className="text-muted-foreground" style={{ fontWeight: 400 }}>{rows.length} inputs</span>
              <span style={{ marginLeft: "auto", display: "inline-flex", alignItems: "center", gap: 8 }}>
                {changed.length > 0 && <span style={{ fontWeight: 600, fontSize: 12, color: RED }}>{changed.length} changed</span>}
                <CaretDown size={16} aria-hidden="true" className="fs-wi-caret" />
              </span>
            </summary>
            <div className="px-3" style={{ paddingTop: 2, paddingBottom: 10 }}>
              {rows.map((r) => {
                const v = values[r.key];
                const lv = live[r.key];
                const id = `whatif-${r.key}`;
                const has = typeof v === "number" && Number.isFinite(v);
                const pos = has ? Math.min(r.max, Math.max(r.min, v as number)) : (r.min + r.max) / 2;
                return (
                  <div key={r.key} className="fs-wi-row">
                    <div className="flex items-center justify-between gap-3">
                      <label htmlFor={id} style={{ fontSize: 13, fontWeight: 500, lineHeight: 1.3, minWidth: 0 }}>{r.label}</label>
                      <TypedValue r={r} v={v} disabled={disabled} onCommit={(x) => onChange(r.key, x)} />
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
                      className="fs-wi-range"
                      style={{ ["--pct" as string]: `${((pos - r.min) / ((r.max - r.min) || 1)) * 100}%`,
                               opacity: disabled ? 0.45 : 1, cursor: disabled ? "not-allowed" : "pointer" }}
                    />
                    <div className="flex items-start justify-between gap-2 text-muted-foreground" style={HINT}>
                      <span style={{ minWidth: 0 }}>{WHY[r.key] ?? ""}</span>
                      <span className={differs(v, lv) ? "fs-wi-was" : "fs-wi-live"}>{typeof lv === "number" && Number.isFinite(lv) ? `Live ${show(r.key, lv, r.unit)}` : "No live value"}</span>
                    </div>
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
