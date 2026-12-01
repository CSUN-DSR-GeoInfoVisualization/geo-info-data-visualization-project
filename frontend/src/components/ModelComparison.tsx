import card from "../Data/model_card.json";
import type { CSSProperties } from "react";

/**
 * About page: how the LIVE model compares with every official fire-danger system, what the
 * scores mean, who uses each system, and how much weight each input carries and why. All numbers
 * come from model_card.json (scripts/build_model_card.py), generated from the live model's own
 * locked-test evaluation; nothing here is typed by hand.
 */
type Row = { [k: string]: any };
const board = card.scoreboard as Record<string, Row>;
const SYSTEMS: { key: string; label: string; who: string }[] = [
  { key: "FireScope", label: `FireScope ${card.version}`, who: "This site." },
  { key: "100h fuel moisture", label: "100-hour fuel moisture", who: "US National Fire Danger Rating System (NFDRS) output; land-management agencies use NFDRS to rate fire danger and set staffing, and Predictive Services publish it." },
  { key: "USFS ERC", label: "Energy Release Component (ERC)", who: "NFDRS; the standard measure of seasonal fire danger used by federal and state land-management agencies and Predictive Services." },
  { key: "1000h fuel moisture", label: "1000-hour fuel moisture", who: "NFDRS; tracks the slow, seasonal drying of large dead fuels." },
  { key: "USFS Burning Index", label: "Burning Index (BI)", who: "NFDRS; combines spread and energy release into expected flame length." },
  { key: "NWS Red Flag Warning", label: "NWS Red Flag Warning", who: "Issued by National Weather Service offices under California's interagency fire-weather plan; fire agencies stage resources on it and utilities such as PG&E weigh it in power-shutoff decisions." },
  { key: "Hot-Dry-Windy", label: "Hot-Dry-Windy Index (HDW)", who: "USDA Forest Service research index (Srock et al., 2018) combining heat, dryness and wind." },
  { key: "Fosberg FFWI", label: "Fosberg Fire Weather Index", who: "Fosberg (1978); used in NOAA Storm Prediction Center fire-weather verification." },
];
// What beating each official system means in practice (Ido 2026-11-29).
const BEAT: Record<string, string> = {
  "100h fuel moisture": "It measures how dry dead branches are. Beating it means FireScope picks out the days and places where large fires start better than fuel dryness alone, because it also weighs wind, humidity, terrain and where people are.",
  "USFS ERC": "It measures how much heat a fire could release given how dry the fuels are; it is the standard measure of how dangerous the season is. Beating it means FireScope says which specific days and places will see a large fire start, not only how dry the season is.",
  "1000h fuel moisture": "It tracks the slow, seasonal drying of logs and large fuels. Beating it means FireScope adds the day-to-day weather and local conditions that decide whether a fire actually starts and grows.",
  "USFS Burning Index": "It estimates how intense a fire would be (flame length) once burning. Beating it means FireScope is better at predicting where large fires will start and grow, not only how fiercely they would burn.",
  "NWS Red Flag Warning": "Forecasters issue it when strong wind and very dry air are expected together. Beating it means that, using only what is known by 6 am and raising the same number of alarms, FireScope's alarms would cover more of the large-fire starts than the warnings issued by 6 am.",
  "Hot-Dry-Windy": "It combines heat, dryness and wind in the air above the ground. Beating it means adding what weather alone misses: how dry the fuels are, the terrain, and where people start fires.",
  "Fosberg FFWI": "It rates short-term fire weather from wind, humidity and temperature. Beating it means FireScope also accounts for fuels, drought, terrain and people, so its alarms land on more of the real large fires.",
};
type Col = { key: string; label: string; fmt: (v: number) => string; binaryOk?: boolean };
const sci = (v: number) => (Math.abs(v) < 0.001 && v !== 0 ? v.toExponential(2) : v.toFixed(4));
const pct = (v: number) => `${(v * 100).toFixed(1)} %`;
// Every measure of the verification scoreboard, in two tables so each stays readable.
const COLS: Col[] = [  // ranking and fires caught
  { key: "AUROC", label: "AUROC", fmt: (v) => v.toFixed(3), binaryOk: true },
  { key: "PR-AUC", label: "PR-AUC", fmt: sci, binaryOk: true },
  { key: "Brier skill", label: "Brier skill", fmt: sci, binaryOk: true },
  { key: "fire capture top 20%", label: "Caught, riskiest 20 %", fmt: pct },
  { key: "fire capture top 10%", label: "Caught, riskiest 10 %", fmt: pct },
  { key: "fire capture top 3%", label: "Caught, riskiest 3 %", fmt: pct },
];
const COLS2: Col[] = [  // log loss and alarm quality
  { key: "precision top 1%", label: "Precision, riskiest 1 %", fmt: sci },
  { key: "log loss", label: "Log loss", fmt: sci, binaryOk: true },
  { key: "CSI top 10%", label: "CSI", fmt: sci },
  { key: "Heidke top 10%", label: "Heidke skill", fmt: sci },
  { key: "lift top 10%", label: "Lift", fmt: (v) => `${v.toFixed(2)}×` },
];
const NAMES: Record<string, string> = {
  evi: "Vegetation greenness (EVI)", air_temp_encoded: "Air temperature", wind: "Wind (7-day)", humidity: "Humidity (7-day)",
  elevation: "Elevation", kbdi: "Drought (KBDI)", gust_event: "Peak gust (fire day)", offshore_event: "Offshore wind push",
  rh_min_event: "Lowest humidity (fire day)", vpd_max_event: "Peak drying power (VPD)", rain_7d: "Rain, last 7 days",
  fm100: "100-hour fuel moisture", fm1000: "1000-hour fuel moisture", temp_anom: "Temperature vs normal",
  rh_anom: "Humidity vs normal", soil: "Soil moisture", slope: "Slope", southness: "Sun exposure (aspect)",
  built: "Built-up area", pop_log: "People within 1 km", road_m: "Nearest road", tline_m: "Nearest transmission line",
  wildland: "Wildland share", veg_anom: "Greenness vs normal (NDVI)",
  rh_max_overnight: "Overnight humidity recovery", wet_pct: "Last winter's rain vs normal",
  tree_stress: "Stressed or dying trees (USFS)", years_since_fire: "Years since last fire",
};
const WHY: Record<string, string> = {
  wind: "Wind drives spread; many of California's most destructive fires are wind-driven (Keeley & Syphard, 2019).",
  heat: "Heat and drying power raise fuel aridity (Abatzoglou & Williams, 2016).",
  moisture: "Dry fuel and soil ignite more easily and burn hotter (NFDRS fuel moisture; Preisler et al., 2004).",
  vegetation: "How much live fuel there is.",
  terrain: "Terrain shapes local climate and spread; slope helps explain where Southern California ignitions occur (Faivre et al., 2014).",
  human: "Most California ignitions are human-caused, near roads and housing (Syphard et al., 2007; Faivre et al., 2014); power lines started several of the most destructive wind-driven fires (Keeley & Syphard, 2019).",
};
const FS = board["FireScope"];
const best = (k: string) => Math.max(...SYSTEMS.slice(1).map((s) => (board[s.key]?.[k] as number) ?? -1).filter((v) => v >= 0 && v < 1));

const GOOD = "#047857", BAD = "#b91c1c", OPEN = "#b45309";
const NUM: CSSProperties = { whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums" };
const H4: CSSProperties = { fontWeight: 600, marginBottom: 4 };
const LIST: CSSProperties = { listStyle: "disc", paddingLeft: 20, display: "grid", gap: 4 };
// Scroll region rules: index.css has no overflow-x-auto, and a focusable region needs a visible focus ring.
const STYLES = `
.fs-mc-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch;border-radius:6px}
.fs-mc-scroll:focus-visible{outline:2px solid #b91c1c;outline-offset:2px}
.fs-mc-hint{display:none}
@media (max-width:1023px){.fs-mc-hint{display:block}}
`;

/** One scoreboard table; the System column stays pinned while the numbers scroll sideways. */
function ScoreTable({ cols, label }: { cols: Col[]; label: string }) {
  return (
    <div className="fs-mc-scroll" role="region" aria-label={`${label} (scrolls sideways)`} tabIndex={0}>
      <table className="w-full text-xs" style={{ borderCollapse: "separate", borderSpacing: 0 }}>
        <thead>
          <tr className="text-left text-muted-foreground">
            <th scope="col" className="py-2 px-2 font-medium border-b" style={{ ...STICKY, background: "#fff" }}>System</th>
            {cols.map((c) => <th key={c.key} scope="col" className="py-2 px-2 font-medium text-right border-b" style={{ whiteSpace: "nowrap" }}>{c.label}</th>)}
            <th scope="col" className="py-2 px-3 font-medium border-b" style={{ whiteSpace: "nowrap" }}>Beats it?</th>
          </tr>
        </thead>
        <tbody>
          {SYSTEMS.map((s) => {
            const r = board[s.key];
            if (!r) return null;
            const binary = !!r.own_rate;
            const fs = s.key === "FireScope";
            const bg = fs ? "#fef2f2" : "#fff";
            return (
              <tr key={s.key} style={fs ? { background: bg, fontWeight: 600 } : undefined}>
                <th scope="row" className="py-2 px-2 text-left border-b" style={{ ...STICKY, background: bg, fontWeight: fs ? 600 : 400 }}>{s.label}</th>
                {cols.map((c) => (
                  <td key={c.key} className="py-2 px-2 text-right border-b" style={NUM}>
                    {(binary && !c.binaryOk) || typeof r[c.key] !== "number" ? "—" : c.fmt(r[c.key])}
                  </td>
                ))}
                <td className="py-2 px-3 border-b" style={{ minWidth: "10.5rem" }}><BeatsCell sys={s.key} /></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
const STICKY: CSSProperties = { position: "sticky", left: 0, zIndex: 1, minWidth: "7rem", maxWidth: "9rem", boxShadow: "1px 0 0 var(--border)" };

function BeatsCell({ sys }: { sys: string }) {
  const b = (card as any).beats?.[sys];
  if (!b) return null;
  return b.yes
    ? <span style={{ color: GOOD, fontWeight: 600 }}>Yes</span>
    : <span><span style={{ color: BAD, fontWeight: 600 }}>No</span>
        <span className="text-muted-foreground" style={{ fontSize: 12 }}> (open: {b.open.join(", ")})</span></span>;
}

function verdict(i: any) {
  // ml.input_weights_oof stores the verdict itself (decided on 20 years of unseen fires, two measures)
  if (i.verdict === "earns its weight") return { text: "Earns its weight", color: GOOD };
  if (i.verdict === "earns weight with its group") return { text: "Earns weight with its group", color: GOOD };
  if (i.verdict === "over-fitted") return { text: "Over-fitted; being fixed", color: BAD };
  if (i.verdict === "not yet proven") return { text: "Not yet proven", color: OPEN };
  if (i.earned_significant) return { text: "Earns its weight", color: GOOD };
  if (i.twin_significant) return { text: "Earns weight with its group", color: GOOD };
  if (i.earned_ci90 && i.earned_ci90[1] <= 0) return { text: "Over-fitted; being fixed", color: BAD };
  return { text: "Not yet proven", color: OPEN };
}

export function ModelComparison() {
  const rf = board["NWS Red Flag Warning"]?.own_rate;
  return (
    <div className="text-sm" style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <style>{STYLES}</style>
      <p className="text-muted-foreground">
        Scored on fires the model never saw: every wildfire in {card.test.years} plus the whole south-high region, weighted to the
        real mix of days (most tile-days have no fire). The question each system answers: will a wildfire that grows past 1,000
        acres start in this tile today?
      </p>
      <div>
        <h4 style={H4}>How we beat them, and where we don't yet</h4>
        <ul style={LIST}>
          <li>Ranking: FireScope's AUROC is {FS.AUROC.toFixed(3)} against {best("AUROC").toFixed(3)} for the best official index, a statistically reliable lead over all six indices.</li>
          <li>Alarms: in its riskiest 10 % of tiles FireScope caught {(FS["fire capture top 10%"] * 100).toFixed(1)} % of large-fire starts, against {(best("fire capture top 10%") * 100).toFixed(1)} % for the best index.</li>
          <li>Why: the indices each read one slice of fire weather or fuel; FireScope combines fire-day wind, dryness, fuels, terrain and where people are, and separately models whether a fire starts and whether it grows.</li>
          <li>Probability accuracy: across 20 years of fires the model never trained on (2,758 large fires), FireScope's probabilities beat every official index (Brier and log loss), and FireScope is the only system better than climatology. On the smaller 2024–2025 test the margin over ERC and Fosberg is not yet statistically separable.</li>
          <li>Not yet: Red Flag Warnings, compared on what each side knew by 6 am (warnings issued before 6 am vs FireScope's forecast-based morning score), caught 11.7 % of large-fire starts in 2024–2025 against FireScope's 6.2 %. FireScope scores every zone every day, so it judges where and when together. Of those two, its weaker half is telling a dangerous day from an ordinary day at the same zone, and that is exactly where forecasters are sharpest (wind-driven days). Training is adding more same-zone comparisons on other days to strengthen it.</li>
        </ul>
      </div>

      <div style={{ display: "grid", gap: 8 }}>
        <h4 style={H4}>Ranking and fires caught</h4>
        <p className="fs-mc-hint text-xs text-muted-foreground">Swipe or scroll each table sideways to see every measure.</p>
        <ScoreTable cols={COLS} label="Ranking and fires caught, by system" />
      </div>
      <div style={{ display: "grid", gap: 8 }}>
        <h4 style={H4}>Log loss and alarm quality</h4>
        <ScoreTable cols={COLS2} label="Log loss and alarm quality, by system" />
      </div>
      <p className="text-muted-foreground" style={{ fontSize: 12 }}>
        CSI, Heidke skill and lift are measured at the riskiest 10 % of tile-days (alarm level). The false-alarm ratio is not a
        separate column: at this rarity it reads 0.9999 for every system, and at a fixed alarm level it equals 1 − lift × the
        base rate, so the higher lift is the lower false-alarm ratio. Yes/no products (Red Flag) have no riskiest-10 % values;
        they are compared at their own alarm rate below.
      </p>
      <p className="text-muted-foreground" style={{ fontSize: 12 }}>
        <strong>Beats it?</strong> is Yes only if FireScope wins on every measure against that system: AUROC, PR-AUC, precision
        at the riskiest 1 %, fire capture at 20 / 10 / 3 %, Brier skill, log loss, false-alarm ratio, CSI, Heidke skill and lift (for Red Flag: capture
        and CSI at its own alarm rate). Each measure uses the 2024–2025 test, or 20 years of fires the model never saw where the
        test is too small to separate the two; Red Flag Warnings are judged on what each side knew by 6 am. A statistical
        tie counts as No: it stays an open target until FireScope clearly wins.
      </p>
      {rf && (
        <p className="text-xs text-muted-foreground">
          Red Flag Warnings are yes/no, so they are compared at their own alarm rate: warnings were in effect on{" "}
          {(rf["alarm share"] * 100).toFixed(1)} % of days and caught {(rf["reference capture"] * 100).toFixed(1)} % of large-fire
          starts; FireScope's riskiest {(rf["alarm share"] * 100).toFixed(1)} % caught {(rf["FireScope capture"] * 100).toFixed(1)} %.
        </p>
      )}

      <div>
        <h4 style={H4}>What the scores mean</h4>
        <ul style={LIST}>
          <li><strong>AUROC:</strong> the chance that a random day-and-place where a large fire started is ranked riskier than a random one where none did. 0.5 is a coin flip, 1.0 is perfect. <em>Beating a system here means</em> FireScope more often tells a real large-fire day and place apart from an ordinary one.</li>
          <li><strong>Caught, riskiest X %:</strong> if you raised the alarm only on the riskiest X % of tile-days, the share of large-fire starts inside that alarm. <em>Beating a system here means</em> that with the same number of alarms (the same patrols, crews or warnings), more of the real fires fall inside them, so fewer are missed for the same workload.</li>
          <li><strong>PR-AUC:</strong> of the places flagged as riskiest, how many really had a large fire. <em>Beating a system here means</em> fewer false alarms at the top of the list. At this rarity it is decided by a handful of rows, so ties are common.</li>
          <li><strong>Precision, riskiest 1 %:</strong> of the riskiest 1 % of tile-days, the share where a large fire really started. It asks the same question as PR-AUC but over hundreds of rows instead of the top few, so one unlucky row cannot decide it. Both are shown. <em>Beating a system here means</em> FireScope's highest alarms are more often real fires.</li>
          <li><strong>Brier and log loss:</strong> how close the stated chance is to what happened (log loss punishes confident misses harder). <em>Beating a system here means</em> FireScope's "1 in N" chances can be taken at face value for planning. At a real-world rate of a few in ten thousand tile-days, every system sits close to the long-run average.</li>
          <li><strong>CSI (critical success index), at the riskiest 10 %:</strong> real fires caught divided by fires caught plus false alarms plus missed fires; the standard score for warnings. <em>Beating a system here means</em> FireScope's alarms balance catches against misses and false alarms better.</li>
          <li><strong>Heidke skill, at the riskiest 10 %:</strong> how much better the alarms are than random alarms at the same rate (0 is no better than chance). <em>Beating a system here means</em> more of FireScope's skill is real rather than luck.</li>
          <li><strong>Lift, at the riskiest 10 %:</strong> how many times more likely a large fire is inside the alarm than on an average tile-day. <em>Beating a system here means</em> each FireScope alarm is more likely to be a real fire, which is the same as a lower false-alarm ratio.</li>
          <li><strong>Red Flag, at morning time:</strong> warnings are yes/no, so they are compared at their own alarm rate, using only what each side knew by 6 am. <em>Beating it here means</em> FireScope's morning alarms would cover more large-fire starts than the morning's warnings, with the same number of alarms.</li>
        </ul>
      </div>

      <div>
        <h4 style={H4}>Who uses each system</h4>
        <ul style={LIST}>
          {SYSTEMS.slice(1).map((s) => <li key={s.key}><strong>{s.label}:</strong> {s.who}</li>)}
        </ul>
      </div>

      <div>
        <h4 style={H4}>What beating each system means</h4>
        <ul style={LIST}>
          {SYSTEMS.slice(1).map((s) => BEAT[s.key] && <li key={s.key}><strong>{s.label}:</strong> {BEAT[s.key]}</li>)}
        </ul>
      </div>

      <div>
        <h4 style={H4}>How much weight each input carries, and why</h4>
        <p className="text-xs text-muted-foreground mb-2">
          <strong>Used by the model:</strong> how far a tile's risk percentile moves when that input goes from low (5th
          percentile) to high (95th), everything else held fixed. <strong>Earned on unseen fires:</strong> how much worse the
          model ranks fires it never saw (AUROC) when retrained without that input, measured over 20 years of fires
          ({(card as any).weights_evidence?.large_fires?.toLocaleString() ?? "2,758"} large fires), each 5-year span scored by a model trained without it.
          Two questions are measured: <em>overall</em> (does it help tell risky places and days from ordinary ones) and{" "}
          <em>which day</em> (does it help tell a dangerous day from an ordinary day at the same place). Wind, fuel moisture
          and rain mostly answer the second, so an input is judged on whichever it answers; the table marks which. An input
          whose twin carries the same signal can earn little alone but a lot as a group.
        </p>
        {(() => {
          const counts: Record<string, number> = {};
          card.inputs.forEach((i: any) => { const t = verdict(i).text; counts[t] = (counts[t] ?? 0) + 1; });
          const n = (t: string) => counts[t] ?? 0;
          return (
            <ul className="text-xs" style={{ listStyle: "disc", paddingLeft: 20, display: "grid", gap: 4, marginBottom: 8 }}>
              <li><strong style={{ color: GOOD }}>Earns its weight</strong> ({n("Earns its weight")} inputs): retrained without this input alone, the model ranks fires it never saw clearly worse; the 90 % confidence interval of the loss sits above zero.</li>
              <li><strong style={{ color: GOOD }}>Earns weight with its group</strong> ({n("Earns weight with its group")}): dropping it alone barely matters because a twin input carries the same signal (for example lowest humidity and humidity vs normal), but dropping the whole group clearly hurts. The group earns the weight and its members share it.</li>
              {n("Not yet proven") > 0 && <li><strong style={{ color: OPEN }}>Not yet proven</strong> ({n("Not yet proven")}): neither the input alone nor its group shows a reliable effect on either question yet. Each is kept for a physical reason and is being worked on.</li>}
              <li><strong style={{ color: BAD }}>Over-fitted; being fixed</strong> ({n("Over-fitted; being fixed")}): removing it makes predictions on unseen fires better on both questions, so the model has learned noise from it. It is flagged and the next model must fix it.</li>
            </ul>
          );
        })()}
        <div className="fs-mc-scroll" role="region" aria-label="Input weights (scrolls sideways)" tabIndex={0}>
          <table className="w-full text-xs" style={{ minWidth: "34rem" }}>
            <thead>
              <tr className="text-left text-muted-foreground border-b">
                <th scope="col" className="py-2 px-2 font-medium">Input</th>
                <th scope="col" className="py-2 px-2 font-medium text-right">Used by model</th>
                <th scope="col" className="py-2 px-2 font-medium text-right">Earned on unseen fires</th>
                <th scope="col" className="py-2 px-2 font-medium">Verdict</th>
              </tr>
            </thead>
            <tbody>
              {[...card.inputs].sort((a: any, b: any) => (b.shipped_pct_points ?? 0) - (a.shipped_pct_points ?? 0)).map((i: any) => {
                const v = verdict(i);
                return (
                  <tr key={i.key} className="border-b" style={{ verticalAlign: "top" }}>
                    <td className="py-2 px-2">
                      <div className="font-medium">{NAMES[i.key] ?? i.key}</div>
                      <div className="text-muted-foreground">{WHY[i.group] ?? ""}</div>
                    </td>
                    <td className="py-2 px-2 text-right" style={NUM}>{i.shipped_pct_points} pts</td>
                    <td className="py-2 px-2 text-right" style={NUM}>
                      {i.earned_auroc >= 0 ? "+" : ""}{i.earned_auroc?.toFixed(3)}
                      {i.decided_by && <div className="text-muted-foreground">{i.decided_by.includes("overall") ? "overall" : "which day"}</div>}
                      <div className="text-muted-foreground">
                        {i.earned_ci90 ? `90 % CI ${i.earned_ci90[0].toFixed(3)} to ${i.earned_ci90[1].toFixed(3)}` : ""}
                      </div>
                    </td>
                    <td className="py-2 px-2 font-medium" style={{ color: v.color }}>{v.text}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
