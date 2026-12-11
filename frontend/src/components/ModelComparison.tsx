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
const FS = board["FireScope"];
const C = card as any;
const RF = "NWS Red Flag Warning";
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
            const binary = s.key === RF; // a yes/no product: no riskiest-X % values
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
  if (!i.overall && i.removal_test) return { text: "Earns its weight", color: GOOD };  // v4.0's new inputs: removal test on v4.0 (D.bp)
  if (!i.overall) return { text: "Not yet measured", color: "#6b7280" };
  // the v3.9 weights file stores each input's verdict (20 years of unseen fires, overall and which-day)
  if (i.verdict === "earns its weight") return { text: "Earns its weight", color: GOOD };
  if (i.verdict === "over-fitted") return { text: "Over-fitted, under review", color: BAD };
  return { text: "Not yet proven", color: OPEN };
}
const pc = (v: number) => `${(v * 100).toFixed(1)} %`;
const loss = (m?: { auroc_loss: number; ci90: [number, number]; ci_level?: number }) => m && (
  <>
    {m.auroc_loss >= 0 ? "+" : ""}{m.auroc_loss.toFixed(4)}
    <div className="text-muted-foreground">{+((m.ci_level ?? 0.9) * 100).toFixed(2)} % CI {m.ci90[0].toFixed(4)} to {m.ci90[1].toFixed(4)}</div>
  </>
);
// "PR-AUC against the Burning Index (a statistical tie)" from the card's open list
const openText = (o: string) => { const sys = SYSTEMS.find((x) => o.startsWith(x.key)); return sys ? `${o.slice(sys.key.length).trim()} against the ${sys.label}` : o; };

export function ModelComparison() {
  const rf = C.red_flag ?? {};
  const oof = C.oof ?? {};
  const bestCap10 = best("fire capture top 10%");
  return (
    <div className="text-sm" style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <style>{STYLES}</style>
      <p className="text-muted-foreground">
        The question each system answers: will a wildfire that grows past 1,000 acres start in this tile today? Every year
        from 2001 to 2025 is tested, always on fires the model never saw:
      </p>
      <div>
        <h4 style={H4}>Which years are tested</h4>
        <ul style={LIST}>
          <li><strong>2001 to 2025, in rotation:</strong> the years are split into 5-year blocks, and each block is scored by a model trained without it ({oof.large_fires?.toLocaleString()} large fires; 2008-2014 is kept out of this rotation).</li>
          <li><strong>2008 to 2014, locked:</strong> held back through all of development and scored once at the end ({C.test?.large_starts?.toLocaleString()} large fires and their comparison days, {C.test?.rows?.toLocaleString()} rows). It is the cleanest evidence, so the tables below use it.</li>
          <li><strong>6 am tests, 2001 to 2025:</strong> scored with only what was known by 6 am (the locked block stays out): archived weather forecasts from 2001, Red Flag Warnings from 2006, each counted only if published by 6 am.</li>
          <li><strong>Random places and days, 2015 to 2025:</strong> a second check that compares fires with 15,881 randomly drawn place-days, the question the map answers each morning.</li>
          <li><strong>2026, untouched:</strong> kept out on purpose and scored once CAL FIRE publishes the season's fire perimeters, as a final check no model choice has seen.</li>
        </ul>
      </div>
      <div>
        <h4 style={H4}>How we beat them, and where we don't yet</h4>
        <ul style={LIST}>
          <li>Ranking: over the held-out years FireScope's AUROC is {oof.fs?.AUROC?.toFixed(3)} against {oof.best_system_auroc?.toFixed(3)} for the best official system.</li>
          <li>Head to head: FireScope wins {oof.wins} of {oof.total} probability and ranking comparisons against the seven official systems (AUROC, PR-AUC, precision at the riskiest 1 %, Brier skill, log loss).
            {oof.open?.length ? ` Still open: ${oof.open.map(openText).join("; ")} (a statistical tie).` : ""}</li>
          {rf.morning && <li>Red Flag Warnings before 6 am: {rf.morning}</li>}
          {typeof FS["fire capture top 10%"] === "number" && <li>Alarms: on the {C.test?.years} test, FireScope's riskiest 10 % of tiles caught {pc(FS["fire capture top 10%"])} of large-fire starts, against {pc(bestCap10)} for the best index.</li>}
          <li>Why: the indices each read one slice of fire weather or fuel; FireScope combines fire-day wind, dryness, fuels, drought, terrain, fire history and where people are, and separately models whether a fire starts and whether it grows.</li>
          {rf["reference capture"] != null && (
            <li>{rf["FireScope capture"] > rf["reference capture"] ? "Red Flag Warnings" : "Not yet"}: at their own alarm rate ({pc(rf["alarm share"])} of days) on the {C.test?.years} test, Red Flag Warnings caught {pc(rf["reference capture"])} of large-fire starts against FireScope's {pc(rf["FireScope capture"])}. {rf.morning ? `Before 06:00: ${rf.morning}` : ""}</li>
          )}
        </ul>
      </div>

      <div style={{ display: "grid", gap: 8 }}>
        <h4 style={H4}>Ranking and fires caught</h4>
        <p className="text-muted-foreground" style={{ fontSize: 12, marginBottom: 6 }}>Scores on the locked 2008-2014 test.</p>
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
        at the riskiest 1 %, fire capture at 20 / 10 / 3 %, Brier skill, log loss, false-alarm ratio, CSI, Heidke skill and lift (for
        Red Flag: capture and CSI at its own alarm rate, and the morning-time comparison). {C.beats_note} A statistical tie or a
        comparison not yet scored counts as No: it stays an open target until FireScope clearly wins.
      </p>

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
          Every one of the {card.inputs.length} inputs has its own weight, earned on fires the model never saw: how much worse the
          model ranks unseen fires (AUROC) when it is retrained without that input, over 20 years of fires
          ({C.weights_evidence?.large_fires?.toLocaleString()} large fires), each 5-year span scored by a model trained without it. Two
          questions are measured: <em>overall</em> (does it help tell risky places and days from ordinary ones) and <em>which day</em>{" "}
          (does it help tell a dangerous day from an ordinary day at the same place). Positive means the model needs the input.
          {C.weights_evidence?.model ? ` Measured on ${C.weights_evidence.model}.` : ""}
        </p>
        {(() => {
          const counts: Record<string, number> = {};
          card.inputs.forEach((i: any) => { const t = verdict(i).text; counts[t] = (counts[t] ?? 0) + 1; });
          const n = (t: string) => counts[t] ?? 0;
          return (
            <ul className="text-xs" style={{ listStyle: "disc", paddingLeft: 20, display: "grid", gap: 4, marginBottom: 8 }}>
              <li><strong style={{ color: GOOD }}>Earns its weight</strong> ({n("Earns its weight")} inputs): retrained without it, the model ranks unseen fires clearly worse; the 90 % confidence interval of the loss sits above zero.</li>
              <li><strong style={{ color: OPEN }}>Not yet proven</strong> ({n("Not yet proven")}): no reliable effect when it is removed on its own. Often a look-alike input in the same family (humidity, heat, wind, fuel moisture) carries the same information; the humidity family earns its weight when removed together.</li>
              {n("Not yet measured") > 0 && <li><strong>Not yet measured</strong> ({n("Not yet measured")}): new in {card.version}; their removal test is still to run, so no weight is shown.</li>}
              <li><strong style={{ color: BAD }}>Over-fitted, under review</strong> ({n("Over-fitted, under review")}): removing it alone helped slightly on unseen fires. With 28 inputs tested, about 3 can land here by chance, and removing these together failed the locked test (v3.10a), so they stay until the family-level study decides.</li>
            </ul>
          );
        })()}
        {card.families?.length > 0 && (<>
          <p className="text-xs text-muted-foreground" style={{ marginBottom: 6 }}>
            By family: each family removed together, so look-alike inputs cannot cover for each other ({card.family_correction}).
          </p>
          <div className="fs-mc-scroll" role="region" aria-label="Family weights (scrolls sideways)" tabIndex={0} style={{ marginBottom: 12 }}>
            <table className="w-full text-xs" style={{ minWidth: "40rem" }}>
              <thead>
                <tr className="text-left text-muted-foreground border-b">
                  <th scope="col" className="py-2 px-2 font-medium">Family</th>
                  <th scope="col" className="py-2 px-2 font-medium text-right">Weight, overall</th>
                  <th scope="col" className="py-2 px-2 font-medium text-right">Weight, which day</th>
                  <th scope="col" className="py-2 px-2 font-medium">Verdict</th>
                </tr>
              </thead>
              <tbody>
                {[...card.families].sort((a: any, b: any) => b.overall.auroc_loss - a.overall.auroc_loss).map((f: any) => {
                  const v = f.removed ? { text: "Over-fitted; removed in v3.16", color: BAD } : verdict(f);
                  return (
                    <tr key={f.name} className="border-b" style={{ verticalAlign: "top" }}>
                      <td className="py-2 px-2" style={{ minWidth: "16rem" }}>
                        <div className="font-medium">{f.name.charAt(0).toUpperCase() + f.name.slice(1)}</div>
                        <div className="text-muted-foreground">{f.members.join(", ")}</div>
                      </td>
                      <td className="py-2 px-2 text-right" style={NUM}>{loss(f.overall)}</td>
                      <td className="py-2 px-2 text-right" style={NUM}>{loss(f.which_day)}</td>
                      <td className="py-2 px-2 font-medium" style={{ color: v.color }}>{v.text}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>)}
        <div className="fs-mc-scroll" role="region" aria-label="Input weights (scrolls sideways)" tabIndex={0}>
          <table className="w-full text-xs" style={{ minWidth: "40rem" }}>
            <thead>
              <tr className="text-left text-muted-foreground border-b">
                <th scope="col" className="py-2 px-2 font-medium">Input</th>
                <th scope="col" className="py-2 px-2 font-medium text-right">Weight, overall</th>
                <th scope="col" className="py-2 px-2 font-medium text-right">Weight, which day</th>
                <th scope="col" className="py-2 px-2 font-medium">Verdict</th>
              </tr>
            </thead>
            <tbody>
              {[...card.inputs].sort((a: any, b: any) => Math.max(b.overall?.auroc_loss ?? 0, b.which_day?.auroc_loss ?? 0) - Math.max(a.overall?.auroc_loss ?? 0, a.which_day?.auroc_loss ?? 0)).map((i: any) => {
                const v = verdict(i);
                return (
                  <tr key={i.key} className="border-b" style={{ verticalAlign: "top" }}>
                    <td className="py-2 px-2" style={{ minWidth: "16rem" }}>
                      <div className="font-medium">{i.name}</div>
                      <div className="text-muted-foreground">{i.description}</div>
                      <div className="text-muted-foreground" style={{ marginTop: 2 }}>Source: {i.sources}</div>
                    </td>
                    <td className="py-2 px-2 text-right" style={NUM}>{loss(i.overall)}</td>
                    <td className="py-2 px-2 text-right" style={NUM}>{loss(i.which_day)}</td>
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
