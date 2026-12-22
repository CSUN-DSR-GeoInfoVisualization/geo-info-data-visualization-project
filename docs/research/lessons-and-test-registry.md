# FireScope research: lessons and test registry

Companion to [`v3.6-v3.7-findings.md`](v3.6-v3.7-findings.md), which holds every test in full. This
file has three parts:
- **A.** Mistakes we made and the rule that now prevents each one.
- **B.** A registry of every test, with its question, result and decision.
- **C.** Where every comparison stands.

Section numbers (§) point to the findings file. Results are in [`results/`](results/). Every number is
measured on held-out data; nothing here is estimated.

**Status (2026-11-29):**
- **v3.7 is live.** The latest grid build, at 19:24 PST, was scored by v3.7.
- **v3.8 was never promoted.** Its one-model form was retired.
- **The v3.9 candidate is the case-crossover model** (D30–D34). It has not passed promotion yet.

---

## A. Mistakes and the rules that prevent them

| # | What went wrong | How it was caught | Rule now |
|---|---|---|---|
| 1 | Compared a candidate with the **shipped** v3.7 file. The shipped file is refit on every row, including the locked test (`ml/v35.py` `train`), so it had already seen those fires. | The live file scored AUROC 0.689 on its own locked test; its recorded locked score was 0.6425 (§13l correction). | "Beats the live model" always compares **recipes**: both trained on development years only, scored on the same held-out rows. Never compare against the shipped file. |
| 2 | Tuned calibration by looking at the locked tests repeatedly. Two variants were scored there (D17, D19). | Noticed after the second look. | Calibration and every other design choice are made on **20-year out-of-fold** data only. Each candidate gets **one** final locked-test look (§13o). |
| 3 | Treated a PR-AUC gap as a skill gap. **Owner decision 2026-11-30: keep raw PR-AUC and add 'precision, riskiest 1 %' alongside it (judged on 20 years, event-clustered).** 91.5 % of the Burning Index's PR-AUC comes from its **3 top rows** (D20). FireScope's tie comes down to **one** no-fire row at its #2 (D21). | Broke PR-AUC down by threshold and listed the top rows. | At a base rate near 1 in 20,000, raw PR-AUC is decided by the top handful of rows. Report precision and catch at the 0.1 / 0.5 / 1 % alarm levels next to it. Whether to keep raw PR-AUC as the benchmark is **the owner's decision**; until then it stays the target. |
| 4 | Calibrated the case-crossover score with the region × month base rate as an offset. That re-added place information the score already holds, and AUROC fell from 0.770 to 0.701 (D30). | Ranking measures changed after a step that should only rescale. | After any calibration step, check that AUROC and the capture rates are **unchanged** where the step is meant to be monotone. If they move, the step is reordering rows. |
| 5 | Compared probability accuracy (Brier) on control mixes that are not the real world. About 60 % of the no-fire rows are same-place day controls at fire spots, and the population weights scale all controls equally. | Brier flipped sign between the two test designs for the same model (D32). | Brier is only final on a **random sample of all California tile-days** (D33 step 2, tile-log labels). Until then, Brier results are labelled provisional. Use fires vs random-spot controls as the closest available population. |
| 6 | The merge kept **43 of 28,467** new day-control rows. A "one random spot per fire" rule keyed on `pair_of` also dropped day controls, which share their fire's `pair_of` by design. | Row counts by source after the merge (fixed in bb2fcc7). | After every merge, check row counts **by source and control type** against the inputs before training. Never train on a merge without that check. |
| 7 | Training code was left on a held candidate's inputs (v3.8 drop of wind and power-line distance) while v3.7 was live. Any retrain would have built an unpromoted recipe. | Review after the hold decision (fixed in 2314c56). | `main` always trains the **live** recipe. Candidate recipes live in experiment scripts or switched-off flags until promotion. |
| 8 | The morning-time Red Flag test would have scored "wind near people" from the **observed** gust while every other input used the forecast. | Read the scorer before launching (fixed in d4f1bef). | In morning-time tests, **every** derived input is recomputed from day-ahead information. |
| 9 | Three hypotheses were wrong. Day controls were not what over-predicted the probability level (D17, D25). Day controls do not hurt Brier; fewer cost both ranking and Brier (D25). A plain blend or a place-normal day term could not separate place from day (D28, D29). | Each was tested before it was built into a model. | State the hypothesis, test it on out-of-fold data, and record a rejection as fully as a win. |
| 10 | Inputs that help on one row design hurt on another. Wind near people lifted PR-AUC 7× on v3.7's rows but cost every measure once the day controls were in (D18b vs D26). | Re-tested on the final row design. | An input is judged on the **exact row design and recipe** it will ship with. |
| 11 | Every experiment was judged on one test design only. "All rows" and "established design" measure different skills: which day vs which place (D27). | The day-control candidate won one and lost the other. | Every candidate is judged on **both** designs, plus fires vs random spots. FireScope must judge which zones on which days. |
| 12 | Wrong timestamps in the runbook and plan. Times were estimated from job durations instead of read from the clock. | The clock read 18:05 while entries said 18:55–19:30. | Every timestamp comes from `TZ=America/Los_Angeles date` in the same step. |
| 14 | Bootstrap intervals treated each fire as independent. 11 of the 19 2021–23 fires Red Flag caught came from one dry-lightning day (2023-08-15), so one weather event counted as 11 draws (D35). | Listed the missed fires by date. | Resample by **fire-day event** (fires on the same date within one weather system count once) for every comparison. Re-check earlier verdicts that hinge on clustered fires. |
| 15 | An input leaked the calendar year. D38 set never-burned places to "row year − 1949", which for 82 % of rows is just the year, so the models learned the trend of more large fires in recent years and the day model exploited its two-years-back controls. | D38b lost even on the design D38 had won, so the earlier win had to come from somewhere else. | The trial harness refuses any input whose correlation with the calendar year exceeds 0.3. Missing or "never" values are constants, never derived from the row's date. |
| 16 | The input-trial harness calibrated with uncapped isotonic regression, the D32 failure again, so its Brier skills were impossible (−2.8). | A baseline Brier of −2.8. | Every calibration in the codebase is capped (0.3 %); trial scores are saved so calibration can be redone without retraining. |
| 17 | A deprecated Earth Engine collection (PRISM `AN81m`, ends 2020-12) summed 3 of 7 months for the 2020–21 wet season with no error: the drought read 13 % of normal instead of ~42 %. | The two sources disagreed 3× on one season. | Every period extractor checks it has all its days/months and leaves the period blank otherwise; compare two sources on a known dry and a known wet year before any backfill. |
| 18 | Step-function (isotonic) calibration tied the top-ranked rows, so ranking measures scored a flattened FireScope ranking against the systems' raw rankings: the Burning Index PR-AUC "loss" was this artifact (0.00042 calibrated vs 0.00162 raw). | A ranking measure that disagrees with the same model's raw score. | Calibrations must keep the model's order (`iso_keep_order` or a strictly monotone map); compute ranking measures for FireScope and the systems on the same footing. |
| 13 | Test-harness bugs. A wrapper missed `_fit`'s fifth argument (D18). A patched `_fit` produced NaN predictions (D18b, D26). Functions were appended below `__main__` (D17). | Crashes, or empty and NaN predictions. | Switch input lists per variant (as D16 does) rather than patching `_fit`. Launch long jobs only after a one-fold smoke test. |

---
| 19 | D36 lightning (GOES GLM flashes within 25 km, 2018+ only, blank before) helped the established comparison (AUROC +0.003 to +0.011) but lost on all rows including same-place-other-day controls (AUROC −0.013 to −0.007) and on Brier skill: the blank-before-2018 pattern lets the model learn "row is 2018+", which the day comparison punishes. Its year correlation (0.079) passed the lesson-15 check. | An input filled for under half the years (23.8 % here). | Gate: an input available for only part of the years is trialled on the years it covers (train and score on that span), or enters only a part whose controls share its years; never as a blank-before column across all years. |
| 20 | v3.10a dropped the 5 inputs that the v3.9 weight study (20-y OOF) called over-fitted; on the same OOF data it beat v3.9 (AUROC 0.819 vs 0.812), but on the locked test it lost AUROC on the established comparison (0.680 vs 0.694): the inputs were selected and then scored on the same folds, so the OOF gain was partly selection. | A candidate built from a study on the very data it is then judged on. | Gate: a feature-selection candidate is chosen on development folds and judged on folds it did not inform (nested: choose on 3 of the 4 development blocks, score on the 4th), then the locked test; one locked loss to the shipped model rejects it. |
| 21 | Every lightning trial (D36 GLM, LTG2 radar, LTG3 radar + station thunder, v3.11b) used lightning observed on the row's own UTC day. FireScope scores in the morning, before that day's lightning exists: the input leaks the future, so the KEEP decisions of LTG2, LTG3 and v3.11b (5 to 7 wins, 0 losses) are void. Found 2026-12-02 while checking the live-feed gate. | The live-feed gate asked "can this be computed at scoring time?" and the answer was no for the day's own lightning. | Gate: every input must be known at morning scoring time. Observations only from days before the scored day; same-day weather only as a forecast issued before scoring (as the live Open-Meteo inputs already are). Checked before any trial. |
| 22 | The live radar path (AWS Level-3 NST + NCR + DVL) is not the same measurement as the archive (SWDI nx3structure = storm-structure product): live VIL ran 2.8x higher (1 km digital vs the archive's cell VIL), cell counts 0.8x to 2.1x by radar; point-level lightning likelihood Spearman 0.60, mean +0.18 over 8 radar-days. | Parity gate (Spearman >= 0.90, mean diff <= 0.02) failed. | Gate: a live path must reproduce the training archive's numbers (parity on >= 8 overlapping days) before training; different products for the same idea do not count as the same input. |
| 23 | The locked test was used to judge 7 candidates in one day (v3.10a, b1, b2, v3.12, v3.12b, v3.12c, v3.13), and probability accuracy was judged on control mixes that are not the real population: the live v3.10 reads 0.31x, 0.86x or 2.38x of the observed rate depending on the mix. v3.12's "losses" were only on the day-control mix; on fires vs random spots it won Brier and log loss. | Repeated locked looks; candidates that improve ranking failing on calibration artifacts. | Probability gates use the real tile-day population (fires vs random spots until the tile log has labelled fires); day controls judge ranking only. A fresh locked window (2026 season) is looked at once per final candidate. |
| 24 | v3.14's shared Platt calibration was fitted on fires + random spots. Fires are a large share of that subset, so it learned a base rate far above the real map's and inflated every probability ~10x (slope 0.78). The development-year Brier "wins" were judged on the same subset; the 2026 locked test showed 4.26x the observed rate. | 2026 locked Brier + log loss loss. | Calibration (and probability judging) must use a sample whose base rate is the real tile-day rate: the labelled tile log. Until it has enough fires, no extra calibration layer is added on top of the live model's. |
| 25 | The About tab crashed for every visitor from the v3.15 docs (11:10 PST) until 12:25 PST: rewriting the live-model card replaced everything up to its closing tag and dropped its required `badge` and `tone` props; `TONES[undefined].bg` threw and the whole tab went blank. "Verified live" had only searched the bundle for the new text, and the build's type gate ignores missing props. | A blank page and a console TypeError, found only when the page was rendered in a browser. | UI changes are verified by rendering the changed page (desktop + phone) and reading console errors, never by searching the bundle. AboutItem now falls back to a neutral tone instead of crashing. |
| 26 | Independent audit (Codex, 2026-12-02): the FWD1 probability rule (Brier and log loss on fires + random-spot controls) rewards over-prediction. The rejected v3.14, which over-predicted 2026 fires 4.3x, scores better Brier and log loss than v3.15 on those development rows. So the probability "wins" of v3.15-v3.17 are weaker evidence than reported; the ranking results (v3.15 AUROC 0.825 vs 0.815, lightning part +0.010) do not depend on the rule. The 2026 window was also used for 4 candidates in a day, so its results are exploratory. | Audit finding, confirmed by the v3.14 numbers. | Probability accuracy is judged only against real tile-day fire rates (the labelled daily tile log, D13c) before any further promotion; promotions are paused until that check exists. Locked results used more than once are labelled exploratory in all docs. |
| 27 | The AUDIT-1 probability rule reweighted every period to ONE average large-start rate (7.4e-5 per tile-day), but the real rate varies 23x by year (2010 1.7e-5, 2020 3.9e-4). It made models look like they over-predict in busy eras (dev.1 "1.58x" in 2018-24) and drove two wrong calibration experiments. Under a per-year rate, today's promotions all pass over 20 years (v3.15, v3.16, v3.17 over their predecessors; v3.18 over v3.10, AUROC + Brier + log loss win) and v4.0 dev.2 is a keep. | Per-fold predicted/observed trended with fire activity, not with the model. | Probability is judged with each year at its own real rate (ml/models/large_start_rate_by_year.json; unlabelled years fall back to the average, stated). |
| 28 | The "fresh 2026 locked window" (FWD2) contained NO 2026 rows: model rows need fires labelled wildfire_confirmed (inside a mapped perimeter), and 2026 perimeters were never joined (2025: 60 confirmed). Every "2026" locked result today was in fact the south-high region across all years, which was already part of the old locked test. | combined_rows had 0 rows dated 2026; the locked set was 100 % south-high. | Before any window is called fresh, count its rows by year and region. 2026 is still unlooked: label it (perimeter join for 2025-2026) and it becomes the genuine fresh test; the same labelling feeds the shadow comparison. |

## B. Test registry

All judged on 20 years out of fold (2,758 large fires) unless marked "locked" (2024–25 plus the
south-high region). "Live recipe" means v3.7's recipe trained the same way. Ties are open gaps, never wins.

### Inputs and earlier ties (v3.6–v3.7)

| ID | Question | Result | Decision | § / file |
|---|---|---|---|---|
| Heat | Do raw heat inputs over-fit? | Dropping them raises AUROC but cuts top-3 % capture | Keep | §3, `exp_heat.json` |
| Regime | Separate wind-regime model? | Base model out-ranks regime models within the regime | Rejected | §5, `regime*.json` |
| Audit | Which losses are real? | Paired bootstrap per measure; PR-AUC gaps decided by one row | Ties = open gaps | §6, `measure_audit.json` |
| Calib v1 | Probability fix | Temperature scaling keeps ranking; full refit cost AUROC | Shipped in v3.7 | §7, `calib_exp.json` |
| RAWS gust | Measured station gusts as input | Rank fires worse; needs accounts | Stopped | §9, `station_gust.json` |
| RF criteria | Red Flag criteria as input | Trades away top-end capture | Rejected | §10, `rf_criteria.json` |
| Timing | Is Red Flag's credit fair on timing? | 12 of 14 catches warned before discovery | Benchmark kept | §11, `rfw_timing.json` |
| D6 | Issued warning as input | Capture 6.3 → 6.7 % only | Not adopted | §12, `rfw_input.json` |
| D7 | Out-of-fold evidence for locked ties | 3 of 5 ties resolve to wins | OOF resolves ties; locked test promotes | §13, `oof_scoreboard.json` |
| D8 | Synoptic pressure gradients | Gradient alone AUROC 0.50 | Rejected | §13b, `synoptic_test.json` |
| D9 | Control design | Place skill strong; day skill within a zone weak | Led to D10–D12 | §13c, `control_design.json` |
| D10 | Separate day model | Day AUROC 0.645 → 0.672; overall falls | Not adopted as is | §13d, `day_model.json` |
| D11 | Morning-time Red Flag | 6.2 vs 11.7 %, CI excludes 0 | Owner's definition of "beat Red Flag" | §13f, `morning_eval.json` |
| D12 | More same-place day contrast | Which-day 0.645 → 0.665 | Backfill day controls | §13g, `day_contrast.json` |
| Truth | Does every input earn its weight? | 8 alone, 14 with group, 2 over-fitted (7-day wind, power-line distance) | Two flagged | §13h, `earned_weights_oof.json` |
| D14 | Fix the two over-fitted inputs | Dropping both improves both 20-year measures | Tested in v3.8 | §13i, `d14.json` |
| D15 | Why Burning Index and Fosberg tie on PR-AUC | They win only at the top 0.1 %: cool, windy fires near people | Led to D18 | §13j, `d15_top.json` |
| D15b | Own Fosberg-style input | Adds nothing | Rejected | §13k, `d15_fix.json` |

### v3.8 (one model with same-place day controls)

| ID | Question | Result | Decision | § / file |
|---|---|---|---|---|
| V38 | Candidate vs live | First comparison invalid (mistake 1). Fair: ties ranking on established test, loses Brier on both tests | Held | §13l, `train_v38.json`, `v38_fair.json` |
| D16 | Why does it over-predict? | Day-control rows, not the dropped inputs | — | §13l, `d16_cal.json` |
| D17 | Period-balanced calibration; quantile map | No effect; map wins Brier on the day-control test only | Held; gate on both tests | §13m, `d17_*.json` |
| D18 | Why wind fires near people rank low | Growth model penalises nearby people (P_A 95th pct, P_B 88th) | — | §13n, `d18_parts.json` |
| D18 fix | Growth model without human inputs | 20-year PR-AUC 5.9×, top 0.1 % past both indices; costs ranking | Rejected | §13n, `d18_fix.json` |
| D18b | Add "wind near people" | PR-AUC 7× (equal to Burning Index); ties locked | Kept for D19, later dropped (D26) | §13n, `d18b.json` |
| D19 | Combined candidate | Wins all 5 on day-control locked test; narrow Brier loss on established | Held | §13o, `d19*.json` |
| D19 sys | D19 vs all 7 systems | Beats ERC, 100 h, 1000 h, HDW, Fosberg; Burning Index PR-AUC and morning Red Flag tie | — | §13o, `oof_scoreboard_d19.json`, `morning_eval_d19.json` |
| D20 | Why the two ties are ties | Burning Index PR-AUC = its top 3 rows; morning Red Flag = 179 fires (power) | — | §13p, `d20_*.json` |
| D21 | What sits at each ranking's top | FireScope top 20 = 17 fires; its #2 is an extreme Santa Ana no-fire day | PR-AUC tie is a top-row lottery | §13p, `d21.json` |
| D22 | Extreme-wind input | No change (AUROC 0.8004 vs 0.8000) | Rejected | §13p, `oof_scoreboard_d22.json` |
| V39 cal | Calibration chosen on OOF | Brier trails live in 4 of 5 periods | Keep own probabilities | §13p, `v39_calibration.json` |
| D25 | Fewer day controls | Costs ranking **and** Brier | Rejected | §13p, `d25.json` |
| D26 | Wind near people with day controls | Costs AUROC, PR-AUC, Brier | Dropped | §13p, `d26.json` |
| D27 | Candidate vs live on the same 20-year rows | All rows: wins all 5. Established: loses AUROC (0.703 vs 0.720) and Brier | One model trades place for day | §13q, `d27.json` |
| D25b | Day-control share × both designs | Any share costs place AUROC (0 % = live 0.7204 exactly) | — | §13q, `d25b.json` |
| D28 | Blend live + candidate | Every weight loses established AUROC | Rejected | §13q, `d28.json` |
| D29 | Place-normal day term | Double-counts weather; worse on both | Rejected | §13q, `d29.json` |

### v3.9 candidate (case-crossover)

| ID | Question | Result | Decision | § / file |
|---|---|---|---|---|
| D30 | Place model + 3 × day model + growth | Raw ranking beats live on AUROC on **both** designs (0.770 vs 0.764; 0.728 vs 0.720) and both captures | v3.9 candidate | §13r, `d30*.json` |
| D30 cal | Calibration | Base-rate offset breaks ranking; isotonic: no losses vs live on either design, captures win | Isotonic | §13r, `d30_cal.json`, `d30_iso.json` |
| D31 | vs all 7 systems | Ranking wins on all; flatter probabilities → Brier ties (ERC, BI, HDW, RFW), PR-AUC ties (BI, Fosberg) | Probabilities to fix | §13r, `d31.json` |
| D32 | Sharper probabilities | Capped per-region isotonic: all rows wins AUROC 0.790 / captures / Brier; established loses Brier | Root cause = mistake 5 | §13r, `d32*.json` |
| D33 (1) | Fires vs random spots only | Case-crossover wins AUROC 0.745 vs 0.726, ties rest; one-model v3.8 loses 4 of 5 | Case-crossover = v3.9; v3.8 retired | §13r, `d33_spatial.json` |
| D23 | Morning Red Flag on 2021–23 (JMA day-ahead) | Red Flag 7.7 % vs case-crossover 2.8 % (loss); live 0.35 %; end of day 4.9 % | Not the forecasts | §13r, `morning_eval_cc_2021_23.json` |
| D35 | Which fires Red Flag catches and FireScope misses | 11 of 19 = one dry-lightning day (2023-08-15); FireScope has no lightning input | D36 lightning input, D37 event bootstrap | §13r, `d35.json` |
| D38c | Years since the point last burned (FRAP + NIFC 1950+), place + growth models | AUROC wins on all 3 designs (+0.002 to +0.004), no losses | **Kept** in v3.9 recipe | §13s, `d38c_pg.json` |
| D41 | ENSO / PDO as an input | Which-place win, which-day loss | Rejected as input; re-test as calibration | §13s, `d41.json` |
| D41c | ENSO / PDO as a calibration term | Brier and AUROC worse; 2015–16 level 9× | Rejected (its effect runs through drought, already measured) | §13s, `d41c.json` |
| D45 | Dew point (3-source blend) | Which-place win, which-day loss | Rejected | §13s, `d45.json` |
| D46 | Overnight humidity recovery (gridMET max RH) | AUROC wins on all 3 designs (+0.005 to +0.0075), no losses | **Passes; needs a 2nd source** before shipping | §13s, `d46.json` |
| D39 | Prior wet-season precip % of normal (gridMET + PRISM) | AUROC +0.019 established, Brier positive, no losses | **Kept** | `d39.json` |
| D40 | April 1 snowpack % of normal (ERA5-Land, 1 source) | Ranking wins, Brier losses (18 % coverage) | Rejected | `d40.json` |
| D43 | Tree stress, LCMS class 12, 5 prior years (1 source) | AUROC +0.018/+0.025/+0.043, wins nearly all | **Kept (candidate; needs 2nd source)** | `d43.json` |
| V39b | CC + years since fire + overnight RH (2 src) + wet-season precip (2 src) | No losses; 33/35 vs systems (BI PR-AUC loss, Fosberg PR-AUC tie) | Candidate | `v39b_*.json` |
| V39d | V39b + tree stress (LCMS + USFS IDS) | 34/35 vs systems, BI PR-AUC tie; AUROC .795/.764/.755 | **v3.9 release candidate** | `v39d_*.json` |
| V39c | V39b + tree stress (1 src) | Order-kept calibration: 34/35 vs systems (BI PR-AUC tie) | Candidate (needs tree 2nd source) | `v39c_*.json` |
| D44 | Coastal SST anomaly (detrended) | Ranking wins, Brier losses | Rejected | §13s, `d44.json` |
| D42 | Weekends, holidays, July 4 | No effect | Rejected | §13s, `d42.json` |
| D34 | Morning-time Red Flag | 10.1 % vs 11.7 % (tie, CI [−6.7, +3.9]); v3.7 6.2 %, D19 8.4 % | Needs more fires (D23) | §13r, `morning_eval_cc.json` |

### Data and evaluation infrastructure

| ID | What | State |
|---|---|---|
| D12b | 28,405 same-place day controls (backfill + merge) | Merged as `merged_v38` (81,715 rows); merge bug fixed (mistake 6) |
| D13a | Tile log: 24 inputs × 4,142 tiles per grid build | Live since 2026-11-29 (`tiles-YYYY-MM` releases) |
| D13b | Daily station archive (~4,700 stations, QC) | Live since 2026-11-15 (`stations-YYYY-MM` releases) |
| D13c | Weekly Sunday retrain from labelled tile log | Designed; first labels possible 2026-12-13 |
| D23 | Morning Red Flag on more years: JMA day-ahead forecasts 2018–23 (GFS before 2024 has only temperature; JMA has no gusts, so wind speed stands in) | 2021–23 download running; 2018–20 next |
| D33 (2) | Random sample of California tile-days as the real-world population | After the Earth Engine quota resets (2026-12-01) or from tile-log labels |

---

## C. Where every comparison stands (best candidate per row, 20 years out of fold)

| Against | AUROC | PR-AUC | Brier skill | Log loss | Catch at alarm rate | Beats it? |
|---|---|---|---|---|---|---|
| 100 h, 1000 h fuel moisture | win | win | win | win | win | **Yes** (D19 and D31) |
| ERC, Hot-Dry-Windy | win | win | win (D19) / tie (D31) | win | win | **Yes** (D19) |
| Fosberg | win | **tie** (D19 and D31, event-clustered) | win | win | win | **Tie** (was Yes before D37) |
| Burning Index | win | **tie** (D19) / **loss** (D31), event-clustered; top-row lottery (D20–D21) | win (D19) / tie (D31) | win | win | **Tie** |
| Red Flag (20 years) | win | win | win (D19) / tie (D31) | win | — | |
| Red Flag at morning time | — | — | — | — | 2024–25 **tie** (10.1 vs 11.7 %); 2021–23 **loss** (2.8 vs 7.7 %, one dry-lightning day) | **No** |
| Live v3.7 recipe, which place | win, raw case-crossover / tie after calibration | tie | tie | — | win at 10 % and 3 % | Not yet |
| Live v3.7 recipe, which day | win, raw / tie after calibration | tie | tie | — | win | Not yet |

**Open, in order:**
1. Probability accuracy on the real tile-day population (D33 step 2), so the Brier rows can be final.
2. Morning Red Flag on more fires (D23).
3. A sharper calibration that keeps the case-crossover's ranking (D32 follow-up).
4. One locked-test look for the final candidate.
5. Gates 1–9 and the ratchet.
6. Owner's call on PR-AUC as a benchmark (mistake 3).

## D. v4.0 development record (one final version; every attempt since v3.7, pass or fail)

v4.0 is the single final release (owner, 2026-12-02): it ships once, when it beats all seven official systems on
every measure under the corrected rules and is confirmed on fresh data. Until then v3.18 stays live and every
candidate is an internal iteration. Earlier attempts, kept here as one record:

| Attempt | What it tried | Outcome | Why (lesson) |
|---|---|---|---|
| v3.8 | v3.7 minus wind-7d + power lines, day controls | held | locked Brier loss; day-control mix over-predicted (D16) |
| v3.9 | case-crossover (place, day, growth) + 4 inputs | promoted | gate ratchet vs v3.7 |
| v3.10 | v3.9 minus nearest road | promoted | road_m over-fitted (reporting bias) |
| v3.10a | minus the 5 over-fitted inputs | rejected | selection on the scoring folds (lesson 20) |
| v3.10b2 | minus humidity twins | rejected | locked AUROC loss; humidity earns as a family |
| v3.10c | + 10-hour fuel moisture | rejected | 95 % redundant with humidity + temperature (R2 0.949) |
| v3.11 / b | same-day lightning (radar + stations) | void | leaked the future at 06:00 (lesson 21); live radar not the archive's measurement (lesson 22) |
| v3.11c / d | morning lightning risk; dry lightning as one input | rejected | lightning ~8 % of fires; a shared input disturbs human-fire ranking |
| v3.12 / b / c | separate lightning part | rejected | locked probability loss on day controls |
| v3.13 | case-crossover lightning part | rejected | part ~8x too large (fire-enriched day sample) |
| v3.14 | v3.12 design + Platt on fires vs random spots | rejected | calibration fitted on a subset with 9.2x the real fire rate (lesson 24) |
| v3.15 | v3.10 + lightning part | promoted, later found it would have FAILED | probability judged on fires vs random spots rewarded over-prediction (lesson 26) |
| v3.16 | minus the heat family | promoted, later found it would have FAILED | same rule flaw; 2026 log loss loss under the real rate |
| v3.17 | + dry-thunder inputs | promoted; passes vs v3.16 | dry pair not yet proven on ranking |
| v3.18 (LIVE) | v3.17 x 0.882 (dev-only level constant) | promoted under the corrected rule | beats v3.10: AUROC, Brier, log loss; no 2026 loss |
| F1 (v4.0-dev.1) | + fuel type (NLCD + LANDFIRE EVC) | passes vs v3.18 out of fold; shadow-scored | awaiting fresh confirmation (2026 window spent) |
| v4.0-dev.1 | baseline: v3.18 + fuel type in the autoresearch harness | baseline | search folds AUROC 0.8297 |
| v4.0-dev.2 | level constant at the real rate on training rows | keep (after lesson 27) | PR-AUC, top-1 %, Brier, log loss win vs dev.1 |
| v4.0-dev.3 | level constant from a held-out training block | discard | the constant swung by fold (one block per estimate), ranking fell to 0.784 |
| v4.0-dev.4 | BLEND_W 0.5 -> 0.75: more weight on the case-crossover half, for top-rank precision (Burning Index PR-AUC tie) | discard (AUROC 0.82285) | {"AUROC": "loss", "PR-AUC": "tie", "precision top 1%": "tie", "Brier skill": "tie", "log loss": "tie"} |
| v4.0-dev.5 | simplification: drop the people & infrastructure family (built, pop_log, tline_m, wildland; F2 family weight ~0, not proven) | discard (AUROC 0.82323) | {"AUROC": "loss", "PR-AUC": "tie", "precision top 1%": "tie", "Brier skill": "tie", "log loss": "loss"} |
| v4.0-dev.6 | fuel type also in the day part (grass cures by season: Burning Index-only catches are September grass fires) | discard (AUROC 0.82508) | {"AUROC": "loss", "PR-AUC": "tie", "precision top 1%": "loss", "Brier skill": "tie", "log loss": "loss"} |
| v4.0-dev.7 | ISOLATION: dev.2 + ONLY the per-year real-rate level constant (dev.4-6 each mixed this in with their own change: confounded) | discard (AUROC 0.82374) | {"AUROC": "loss", "PR-AUC": "loss", "precision top 1%": "loss", "Brier skill": "tie", "log loss": "loss"} |
| v4.0-dev.8 | clean re-run of dev.6: fuel type also in the day part, on the exact dev.2 code | keep (AUROC 0.83105) | {"AUROC": "win", "PR-AUC": "tie", "precision top 1%": "tie", "Brier skill": "win", "log loss": "win"} |
| v4.0-dev.9 | clean re-run of dev.4: BLEND_W 0.5 -> 0.75 on the dev.8 best | keep (AUROC 0.82985) | {"AUROC": "tie", "PR-AUC": "tie", "precision top 1%": "tie", "Brier skill": "win", "log loss": "win"} |
| v4.0-dev.10 | clean re-run of dev.5: drop the people & infrastructure family on the dev.9 best (simplification) | discard (AUROC 0.83021) | {"AUROC": "tie", "PR-AUC": "tie", "precision top 1%": "tie", "Brier skill": "loss", "log loss": "loss"} |
| v4.0-dev.11 | growth part weight 1 -> 1.5 in the case-crossover score: top-rank precision for the PR-AUC ties (BI, Fosberg) | keep (AUROC 0.83756) | {"AUROC": "win", "PR-AUC": "tie", "precision top 1%": "tie", "Brier skill": "tie", "log loss": "tie"} |
| v4.0-dev.12 | growth weight 1.5 -> 2.0 (dev.11 gained AUROC; Burning Index PR-AUC still a 1.05x tie) | discard (AUROC 0.84154) | {"AUROC": "win", "PR-AUC": "win", "precision top 1%": "tie", "Brier skill": "loss", "log loss": "loss"} |
| v4.0-dev.13 | growth weight 1.5 -> 1.75 (2.0 gained ranking but drifted the level) | discard (AUROC 0.83986) | {"AUROC": "win", "PR-AUC": "tie", "precision top 1%": "tie", "Brier skill": "loss", "log loss": "loss"} |
| v4.0-dev.14 | F5 herbaceous curing (MODIS Terra+Aqua) in the day + growth parts | tie (AUROC 0.83787) | {"AUROC": "tie", "PR-AUC": "tie", "precision top 1%": "tie", "Brier skill": "tie", "log loss": "tie"} |
| v4.0-dev.15 | season-aware blend: Jun-Sep case-crossover weight 0.5 (else 0.75); ordinary summer days are where BI/Fosberg win | discard (AUROC 0.83487) | {"AUROC": "loss", "PR-AUC": "tie", "precision top 1%": "tie", "Brier skill": "loss", "log loss": "loss"} |
| v4.0-dev.16 | season-aware blend, opposite direction: Jun-Sep case-crossover weight 0.9 (0.5 lost in dev.15) | discard (AUROC 0.8363) | {"AUROC": "loss", "PR-AUC": "tie", "precision top 1%": "tie", "Brier skill": "win", "log loss": "win"} |
| v4.0-dev.17 | lightning part x3 (P_L -> 1-(1-P_L)^3): dry-thunder outbreaks are Red Flag-only catches at 06:00 | discard (AUROC 0.83633) | {"AUROC": "tie", "PR-AUC": "tie", "precision top 1%": "win", "Brier skill": "loss", "log loss": "loss"} |
| v4.0-dev.18 | lightning part x3 only on dry-thunder days (spc_dry_thunder or own_dry_thunder>=0.5) | discard (AUROC 0.83517) | {"AUROC": "loss", "PR-AUC": "tie", "precision top 1%": "tie", "Brier skill": "loss", "log loss": "loss"} |
| v4.0-dev.19 | lightning part x1.5 only on dry-thunder days | discard (AUROC 0.83798) | {"AUROC": "tie", "PR-AUC": "tie", "precision top 1%": "tie", "Brier skill": "loss", "log loss": "loss"} |
| v4.0-dev.20 | separate fitted level constant for dry-thunder days (no hand-set boost) | tie (AUROC 0.83743) | {"AUROC": "tie", "PR-AUC": "tie", "precision top 1%": "tie", "Brier skill": "tie", "log loss": "tie"} |
| v4.0-dev.21 | lightning part: weighted logistic on the same lightning + dryness inputs (was HistGB), from the 2021-23 06:00 diagnosis | discard (AUROC 0.82737) | a linear lightning part lost ranking elsewhere; 4th failed lightning-part reweight (dev.18-21): lever closed |
| v4.0-dev.22 | lightning part + overnight station thunder (24 h ending 12:00 UTC, known before 06:00) | keep (AUROC 0.83854) | night thunder is known before 06:00 (lesson 21 had moved all lightning to earlier UTC days) |
| v4.0-dev.23 | day part weight BETA 3.0 -> 4.5 (06:00 top-alarm diagnosis) | discard (AUROC 0.83752) | the day part already carries the weather signal; more weight hurt ranking |
| v4.0-dev.24 | lightning part + regional overnight thunder within 150 km (outbreak extent) | keep (AUROC 0.83965) | outbreak extent: 29 % of lightning large starts fall on 16 outbreak days; 150 km share separates them (AUROC 0.776, screened with 2023 excluded) |
| v4.0-dev.25 | regional overnight thunder (150 km) also in the case-crossover day + growth parts | keep (AUROC 0.84241) | the outbreak signal reaches the whole score, not only the small lightning part; first top-1 % precision win |
| v4.0-dev.26 | regional overnight thunder in the day part only (dev.25 day+growth cut PR-AUC below Burning Index) | tie (AUROC 0.84222) | day part only; 06:00 pooled 12.11 % (tie); BI PR-AUC still below |
| v4.0-dev.27 | main model gets dry outbreak (150 km night thunder x KBDI/800) instead of raw night_thunder_150 (dev.25 cut PR-AUC below BI) | tie (AUROC 0.84196) | dry outbreak (night thunder x KBDI/800) in the case-crossover; 06:00 pooled WIN 13.14 % vs 9.27 % but BI PR-AUC 0.00105 < 0.00130 |
| v4.0-dev.28 | dev.24 + own fitted level constant on outbreak nights (regional night thunder >= 0.5); main model untouched | discard (AUROC 0.84144) | own fitted level constant on outbreak nights (1.5-1.9x global per fold); 06:00 9.52 % vs 9.27 % tie; ALL six official systems won (BI PR-AUC 0.00140 > 0.00130) |
| v4.0-dev.29 | dev.24 + fitted level constants for moderate (0.25-0.5) and strong (>=0.5) regional night thunder | discard (AUROC 0.84137) | moderate band fitted ~1.0-1.1x global: nothing to correct; results = dev.28 |
| v4.0-dev.30 | dev.28 + regional night thunder in the case-crossover GROWTH part only (crew strain on outbreak days) | discard (AUROC 0.84228) | + regional night thunder in the growth part only; 06:00 9.81 % tie; six systems won |
| v4.0-dev.31 | dev.30 + growth part weight 1.5 -> 2.0 | discard (AUROC 0.84625) | + growth weight 2.0; AUROC 0.8462; 06:00 10.02 % vs 9.27 % tie; six systems won (BI PR-AUC 0.00142): best finish-line candidate |
| v4.0-dev.32 | dev.31 + growth weight 2.0 -> 2.5 (06:00 windows NOT looked at unless dev eval + systems beat dev.31) | discard (AUROC 0.84839) | growth weight 2.5: log-loss loss; 06:00 windows not looked at (10 looks already, lesson 23) |
| v4.0-west.1 | dev.31 + OR/NV training rows (Option A, CA scored) | discard (AUROC 0.83564) | OR/NV FPA rows in training: level constant fitted on West too -> CA pred/obs 0.734; ranking also fell |
| v4.0-west.2 | dev.31 + OR/NV training rows; rank references + level constants on CA training rows only (west.1 pred/obs 0.734) | discard (AUROC 0.84451) | rank references + level constants on CA rows only: ranking mostly back, pred/obs 0.888 |
| v4.0-west.3 | west.2 + keep 30% of West fire events | discard (AUROC 0.84343) | keep 30 % of West fire events: no gain. West pilot conclusion: OR/NV rows do not help California |

### D.w Shipped, 2026-12-06 07:26 PST (owner: "ship v4 to live prod")
v4.0 = dev.31 serves the map from 2026-12-06 (ml/models/v4_shadow.json live_from; commit 8277426). This is the owner's
call over the 2026-12-02 finish line, which asked for a Red Flag win at 06:00: at shipping, Red Flag at 06:00 is a TIE
(10.02 % vs 9.27 % at the equal alarm budget, pooled 2021-25), the other six systems are won on the search folds, and the
one-time audit is 35 of 35. Open at shipping: the 2008-2014 level runs 25 % high (predicted/observed 1.248). The tile log
keeps v4's per-tile columns next to the Red Flag record, so the prospective 06:00 test keeps running; v3.18's values stay
on every tile (`prev`) and serve again if v4 scoring fails or live_from is removed.

Ship-day failures (2026-12-06), both caught before v4.0 served a tile:
1. The 07:21 grid (first with v4 values) never reached the database: dev.31's climatology had no south-high region
   (no development controls there), those tiles got a NaN percentile, and the grid JSON was invalid for Postgres. The
   save fails with a log warning only, so the grid lived in memory until the next restart. Fix: pooled "all"
   climatology for regions without controls; a tile never stores a NaN v4 value; regression test over every region.
2. The 07:49 build failed the swap ("'module' object is not callable"): build_grid's `from ml import v4_live` shadowed
   the new date check of the same name, and the map stayed on v3.18 as designed. Fix: v35.v4_serves + v35.serve_v4,
   unit-tested. Lesson: a new module-level helper must not share a name with a module imported inside the function
   that calls it; the swap had no test until the failure.

### D.t Red Flag Warning as an input (dev.33), PRE-REGISTERED 2026-12-06 09:26 PST (before any dev.33 number)
Owner 2026-12-06: "yes run the red flag input test". Why: on the fresh 2018-20 years even FireScope's end-of-day score
(22.6 %) stays below Red Flag's 06:00 warnings (23.9 %), so the ranking of the very top days is the gap.
Candidate ml/v4_dev33.py = dev.31 + rfw_prior (warning covering the tile issued before 06:00 Pacific on the scored day,
ml.rfw_gap.rfw_prior, blank before 2006), case-crossover DAY part only, rising. Nothing else changes; no tuning after.
Judged, in order: (1) search folds vs best (dev.31) with ml/v4_eval head_to_head, KEEP = no loss + one win; (2) the seven
systems on the search folds (ml/v4_systems); (3) 06:00 Red Flag at Red Flag's own alarm budget, pooled 2018-20 + 2021-23
+ 2024-25 HRRR (ml/v4_morning_pooled), win only if the lower 90 % bound is above 0. The audit block 402 is not used.
Read (3) as "FireScope with the warning vs the warning alone". 2018-20 has been looked at once (D.v).
Shipping is the owner's call even if it wins (it uses the system FireScope is judged against).

RESULT D.t 2026-12-06 09:52 PST: dev.33 DISCARD. Search folds vs dev.31: AUROC 0.8429 tie, PR-AUC/Brier/log loss tie,
precision at the riskiest 1 % LOSS. Systems 33 of 35 (Burning Index and Fosberg PR-AUC ties, as dev.31). 06:00 Red Flag
pooled (1,183 large fires): FireScope 16.8 % vs Red Flag 17.4 %, CI -3.5 to +2.9, TIE (dev.31: 15.9 %). 2018-20 alone
21.5 % vs 23.8 %. Knowing the morning's warnings narrows the gap by about one point but does not beat the warnings,
and costs top-1 % precision. Not adopted. (The leakage gate's "rfw*" ban was lifted for rfw_prior only, inside
ml/v4_dev33.py, the ml/rfw_gap.py pattern.)

RESULT D.u West re-run 2026-12-06 09:30 PST: west.1s (dev.31 + OR/NV training rows, each row on its own state's
stations; 271 border rows' daytime thunder changed) DISCARD: AUROC 0.8360 (west.1 0.8356), losses on AUROC, Brier, log
loss, California level 0.731 of observed (west.1 0.734). The West pilot's conclusion stands on clean data.

### D.y Does FireScope lose at 06:00 because it ignores the night? (2026-12-06 13:50-13:55 PST, DIAGNOSTIC)
Diagnostics only (they swap in after-06:00 values to locate the gap; never a result). dev.31, windows 2018-20, 2021-23,
2024-25 (Open-Meteo), 1,183 fires, Red Flag's own alarm budget; scripts v4/which_inputs.py, v4/night_swap.py.
1. Ceiling: FireScope knowing the measured fire day catches 18.9 % vs Red Flag 18.7 % and FireScope at 06:00 16.7 %
   (with the HRRR 2024-25 window: 19.0 vs 17.4 vs 15.9). Correction to the release note: better 06:00 information CAN
   close the gap pooled; only 2018-20 alone stays below Red Flag even at the ceiling (22.5 vs 23.8).
2. Which input carries it: one measured input swapped into the 06:00 rows: peak gust 16.7 -> 18.5 %; lowest RH 17.2;
   overnight RH max 17.4; offshore push 16.8. The gap is the fire-day peak gust.
3. The night: fire-day hours 00-05 Pacific from the most recent run instead of the day-ahead run: 16.5 % (no gain). Where
   the 48 h peak gust falls for 2024-25 fires: day before 64, fire day 00-06 7, fire day 06-24 67. The night adds nothing
   the model misses; overnight thunder is already in (dev.22+). The decisive part is the fire-day afternoon gust, known
   at 06:00 only as a forecast.
4. Forecast source: 2018-23 windows use JMA, which archives no gusts (wind speed stands in); in 2024-25 the HRRR
   day-ahead (real gusts) already scores 13.0 % vs 11.6 % for Open-Meteo. NOAA's public HRRR archive (AWS,
   noaa-hrrr-bdp-pds) has GUST forecasts for 2018-2023; the 00Z run (16-17 h Pacific the day before) covers the fire day.
Next (to be pre-registered before scoring): HRRR day-ahead backfill for 2018-23 as the morning forecast source; the
windows have been viewed before, so the verdict is a search result unless a fresh window is held out.

### D.z PRE-REGISTERED 2026-12-06 14:00 PST (before any cache file exists): HRRR as the 06:00 forecast source
Question: does a real gust forecast (NOAA HRRR, AWS open data `hrrrzarr`) close the 06:00 Red Flag gap found in D.y?
Source and timing (known before 06:00 Pacific): the 06Z HRRR run, issued 22-23 h Pacific the evening before and
published about 1 h later. Day-before hours from the day before's 06Z run, fire-day hours from the fire day's 06Z run
(leads 1-25 h). Winds rotated from grid to earth axes. Cache in the morning_eval file shape (ml/hrrr_morning.py),
`$B/morning_cache_h06`; forecast correction fitted once on all 2018-2025 cache rows (inputs only, no labels).
Coverage: the archive starts 2018-07-13, so rows before 2018-07-14 (29 of 1,051 large fires in 2018-23) are not
scored; Red Flag is scored on exactly the same rows.
Model and rule: frozen dev.31, ml/v4_morning unchanged, windows "2018-20 H06", "2021-23 H06", "2024-25 H06".
Primary verdict: ml/v4_morning_pooled over the three windows; win only if the 90 % CI of FireScope minus Red Flag is
above 0. These years were viewed before (D.y and earlier), so even a win is a search result, not a fresh test;
a fresh confirmation needs held-out years. Reported whatever the outcome, with each window separately.

**D.z result (2026-12-06 14:41 PST, scored once as pre-registered): TIE, not a win.** Frozen dev.31, HRRR 06Z forecasts
(cache 21,474 cell-days; 261 had no archived run and are unscored on both sides).
| Window | Large fires | Red Flag before 06:00 | FireScope 06:00 (HRRR) | FireScope end-of-day | 90 % CI FS minus RF | Verdict |
|---|---|---|---|---|---|---|
| 2018-20 H06 | 714 | 24.2 % | 20.9 % | 22.8 % | -7.8 .. +2.4 | tie |
| 2021-23 H06 | 282 | 7.8 % | 12.8 % | 11.3 % | +0.8 .. +9.6 | win |
| 2024-25 H06 | 138 | 13.0 % | 11.6 % | 15.2 % | -7.8 .. +5.1 | tie |
| **Pooled (primary)** | 1,134 | **17.4 %** | **17.0 %** | | -3.3 .. +3.1 | **tie** |
What it shows: HRRR lifts pooled 06:00 catches from 15.9 % (JMA/Open-Meteo, D.v) to 17.0 %, close to Red Flag's 17.4 %. In
2021-23 the 06:00 HRRR score beats FireScope's own end-of-day score (12.8 vs 11.3 %): the model's training gust (ERA5)
is a weaker signal than HRRR's gust. 2018-20 stays below Red Flag even at end of day (22.8 vs 24.2 %), as D.y found;
that window's gap is not a forecast problem. Next lever (to be pre-registered): HRRR gusts as a training input
(2018-07 on), and the 2018-20 fires Red Flag catches that FireScope misses.

### D.aa PRE-REGISTERED 2026-12-06 14:48 PST (before scoring): dev.34 = dev.31 + HRRR lightning threat
Input: hrrr_ltng = the fire day's maximum HRRR LTNG (lightning threat, entire atmosphere) from the fire day's 06Z run
(same run as D.z, known before 06:00 Pacific; ml/hrrr_morning ltng). Lightning part only, rising (+1). Blank before
2018-07-14 and where the archive has no run (the lightning part's gradient boosting handles blanks). One source only
(HRRR); a second source is required before any release (rule: >= 2 sources).
Scoring, in this order, nothing changed after a number is seen: ml.v4_eval --tag dev.34 (search folds, verdicts vs
dev.31), ml.v4_systems --tag dev.34 (seven official systems), ml.v4_morning on the three H06 windows, then
ml.v4_morning_pooled over them. KEEP only if: no new loss vs dev.31 in v4_eval, no new loss vs any official system,
AND the pooled 06:00 CI vs Red Flag is above 0. Search result either way (windows viewed before).

**D.aa result (2026-12-06 14:58 PST): DISCARD.** v4_eval vs dev.31: AUROC win (0.8442), PR-AUC tie, precision at the top
1 % LOSS, Brier tie, log loss LOSS. Official systems 33 of 35 (unchanged). 06:00 pooled over the H06 windows: Red Flag
17.4 % vs FireScope 17.2 % (CI -3.1 .. +3.5), tie; 2021-23 H06 win (13.5 vs 7.8 %); 2018-20 H06 unchanged (20.9 vs 24.2 %).
Why it could not help 2018-20: the input exists only from 2018-07, and the block holding 2018-2020 is held out when that
window is scored, so the model never trains on an outbreak with HRRR lightning in it (Aug 2020 is THE outbreak).
A learned HRRR input cannot fix that window. What can: an outbreak signal that borrows 25 years of experience, e.g.
dev.28's outbreak level constant (fitted on station-thunder outbreak nights 2001-2025) applied when HRRR forecasts an
outbreak, with the forecast-outbreak rule fixed before scoring.

### D.ab PRE-REGISTERED 2026-12-06 15:43 PST (before any grid file exists): dev.35 = dev.31 + forecast outbreaks
Nothing new is learned from HRRR (D.aa: 2018+ only, so it cannot learn an outbreak in a held-out block). dev.31 is fitted
unchanged; only its outbreak band changes at prediction: band 2 (outbreak, dev.28's level constant k_out, fitted on
station-thunder outbreak nights 2001-2025) when EITHER the station rule holds (night_thunder_150 >= 0.5, as dev.31) OR
the forecast rule holds: share of land cells within 150 km with HRRR lightning threat > 0 on the fire day >= 0.5.
Forecast rule mirrors the station rule (same 150 km, same 0.5), nothing tuned. Land cells: the 744 0.25-degree cells
that hold any merged_v38 row. HRRR: fire day's 06Z run (known before 06:00), fire-day hours, max LTNG per cell.
Before 2018-07-14 or without a run: station rule only (= dev.31).
Scoring order and KEEP rule as D.aa (v4_eval vs dev.31, v4_systems, v4_morning H06 windows, pooled; KEEP only if no new
loss in either and pooled 06:00 CI above 0). Search result either way.

**D.ab result (2026-12-06 15:55 PST): DISCARD.** v4_eval vs dev.31: precision at the top 1 % LOSS (AUROC win 0.8462, rest
tie); systems 33 of 35; 06:00 pooled H06 16.9 % vs Red Flag 17.4 %, tie (dev.31: 17.0 %). The forecast rule fired on 129
scored rows, mostly wet winter and spring storms (2018-12, 2019-03 to 05), never on Aug 15-24 2020: HRRR's lightning
threat covered at most ~15-25 % of the land within 150 km of the Bay Area on Aug 16-17 2020.
Diagnostic (same rows): the 39 Aug 15-24 2020 large-fire rows Red Flag caught and FireScope missed fall mostly on
Aug 19-24 (holdover fires days after the Aug 16-17 lightning; Red Flag stayed up), and 62 % had no airport thunder
within 150 km on the night itself.

### D.ac PRE-REGISTERED 2026-12-06 16:14 PST (before scoring): dev.36 = dev.31, outbreak band includes the 7 nights after
Holdover ignitions smoulder for days after an outbreak. dev.36 = dev.31 with one change: a row is in the outbreak band
(own level constant k_out, refitted the dev.28 way on the TRAINING rows with this definition) when night_thunder_150 >=
0.5 on the scored night OR on any of the 7 nights before (same stations, same 150 km, known before 06:00). Learnable from
2001-2025 airport data, so every block trains on past outbreaks. 7 days fixed before scoring (holdover literature
commonly cites up to about a week; not tuned). Scoring order and KEEP rule as D.aa. Search result either way.

**D.ac result (2026-12-06 16:24 PST): DISCARD.** v4_eval vs dev.31: precision at the top 1 % LOSS (AUROC win 0.8464, rest
tie); systems 33 of 35; 06:00 pooled H06 16.4 % vs Red Flag 17.4 %, tie. It moved the gap between windows instead of
closing it: 2018-20 H06 20.9 -> 22.0 %, 2021-23 H06 12.8 -> 9.2 %, 2024-25 11.6 -> 10.9 %. Three lightning designs
(D.aa-D.ac) each lost top-1 % precision vs dev.31; the lightning route is closed for this window set.

### D.ad PRE-REGISTERED 2026-12-06 16:43 PST (before scoring): dev.37 = dev.31 trained on the gust it will see at 06:00
D.z: in 2021-23 FireScope at 06:00 with HRRR beat its own end-of-day score (12.8 vs 11.3 %): HRRR's gust carries more
signal than the ERA5 gust the model trains on. dev.37 = dev.31 with gust_event, for every row that has an HRRR 06Z cache
file (2018-07-14 on), replaced by the HRRR fire-day peak gust mapped onto the ERA5 scale with the D.z correction
(forecast_correction_h06.json, inputs only), in training and in scoring; ERA5 elsewhere (as dev.31). Then the 06:00
test sees the same gust it trained on. Known before 06:00 (06Z run). Scoring order and KEEP rule as D.aa.
Search result either way.

**D.ad result (2026-12-06 16:50 PST): best candidate so far; finish line still a tie.** v4_eval vs dev.31: AUROC WIN
(0.8488), PR-AUC WIN, precision top 1 % / Brier / log loss tie = loop status KEEP. Official systems 33 of 35 (unchanged:
PR-AUC ties vs Burning Index and Fosberg). 06:00 vs Red Flag:
| Window | Red Flag | FireScope 06:00 | FireScope end-of-day | 90 % CI | Verdict |
|---|---|---|---|---|---|
| 2018-20 H06 | 24.2 % | 23.1 % | 23.8 % | -7.2 .. +4.7 | tie |
| 2021-23 H06 | 7.8 % | 12.4 % | 9.2 % | +0.4 .. +9.9 | win |
| 2024-25 H06 | 13.0 % | 11.6 % | 15.9 % | -7.2 .. +5.1 | tie |
| Pooled | 17.4 % | **18.1 %** | | -3.1 .. +4.2 | tie |
First pooled 06:00 lead over Red Flag on the point estimate, but the pre-registered KEEP rule (pooled CI above 0) is not
met. dev.37 becomes the base for the next search step; the finish line needs a CI above 0, then fresh held-out years.

### D.ae PRE-REGISTERED 2026-12-06 16:52 PST (before scoring): dev.38 = dev.37 + HRRR lowest RH and offshore push
Same principle as D.ad for the two other fire-day event inputs the model uses and the 06:00 test replaces:
rh_min_event and offshore_event := HRRR 06Z fire-day values mapped onto the ERA5 scale with the D.z correction, in
training and scoring, wherever a cache file exists (2018-07-14 on); ERA5 elsewhere. gust_event as dev.37.
vpd_max_event is not a model input (dev.31 DROP); rh_max_overnight unchanged. Scoring order as D.aa; KEEP for the loop
= no new loss vs dev.37 in v4_eval (compared on the stored dev.37 run) and none vs the official systems; finish line =
pooled 06:00 CI above 0. Search result either way.

### D.af FOUND + PRE-REGISTERED 2026-12-06 16:53 PST (before dev.38 is scored): forecast scale vs the model's columns
Found while checking dev.38's inputs: the model's gust_event, offshore_event and rh_min_event are BLENDS (RTMA + ERA5 +
MERRA-2 (+ ASOS)), not ERA5. Every 06:00 test so far mapped forecasts onto the ERA5 scale (morning_eval.fit_correction
targets era5_* columns) and wrote them into the blended columns. On dev rows: offshore ERA5 mean -0.66 vs blend 0.59 m/s,
gust 11.16 vs 10.30, RH min 21.95 vs 22.75. So every earlier 06:00 number (all windows, all candidates) carries a level
shift; dev.37 also trained on ERA5-scale HRRR gust beside blend-scale gust before 2018.
Fix (no labels used): a second HRRR correction fitted the same way onto the model's own blended columns
(forecast_correction_h06_blend.json, all 2018-07-14+ dev rows), new windows "2018-20 H06b", "2021-23 H06b",
"2024-25 H06b" (the H06 windows stay as they were). Amends D.ae before scoring: dev.38 uses the blend correction.
Re-scored on the H06b windows + pooled, in this order: dev.31, dev.37 (gust swap re-done with the blend correction as
dev.37b), dev.38. Same KEEP rules. All search results.

**D.ae/D.af result (2026-12-06 17:10 PST): dev.37 WITHDRAWN (confounded); dev.38 DISCARD; the 06:00 gap stays a tie.**
Full test vs dev.31 (head_to_head on the stored runs): dev.37 4 wins (AUROC, top 1 %, Brier, log loss), dev.37b all 5
tie, dev.38 all 5 tie. The only difference between dev.37 and dev.37b is the gust scale: ERA5-scale HRRR gust (mean
11.5) beside blend-scale gust before 2018 (10.3) marks 2018+ rows, and the model used it as a recent-years flag (mean
predicted risk on 2018+ controls / pre-2018: dev.31 1.40, dev.37 1.53, dev.37b 1.36). The loop's best.npz is reset to
dev.31 (dev.37's kept as best_was_dev37_confounded.npz).
06:00 pooled on H06b (blend scale), Red Flag 17.4 %: dev.31 16.8 % (CI -3.6 .. +2.4), dev.37b 18.0 % (-3.3 .. +3.6),
dev.38 17.8 % (-3.1 .. +3.5): all ties. 2021-23 H06b: dev.38 win (13.5 vs 7.8 %). Honest net effect of HRRR at 06:00:
about +1 point pooled (16.8 -> 17.8-18.0), no change on the full test.
Lesson (add to part A): a source that covers only part of the years must be on the same scale as the column it fills,
or the model learns the era; check per-era means before any mixed-source swap.

### D.ag How Red Flag beats FireScope at 06:00 (2026-12-06 17:13-17:45 PST, DIAGNOSTICS, dev.31 on the H06b windows)
1. Where: 2018-20 holds 714 of 1,134 pooled fires and the whole deficit; on H06b dev.31 is ahead in 2021-23 (12.8 vs 7.8 %)
   and 2024-25 (15.2 vs 13.0 %).
2. Not near-misses: fires only Red Flag caught sit at FireScope's ~87th percentile (alarm cutoff 97.5th); 3 of 112 within
   twice the budget. Red Flag concentrates alarms (2.8 rows per alarmed region-day vs 1.9 in 2018-20).
3. Not allocation: pooling FireScope's own scores by region-day lowers catches (17.4 -> 15.3 % pooled at a=0.5, even with
   a label leak in its favour). Not the place part: dropping it lowers catches (14.7 %); weather (day part) alone 11.0 %.
4. Red Flag's decision is ~89 % predictable from FireScope's 06:00 inputs (leave-one-window-out AUROC 0.888 / 0.899 /
   0.864). The unexplained quarter of Red Flag rows in 2018-20 carries 29 of its 173 caught fires (~4 points = the gap):
   moderate wind and RH (gust 10.3 vs 13.7 m/s), mostly Aug 16-24 2020, no station thunder: warnings for FORECAST dry
   lightning and its holdovers. SPC's dry-thunder outlook was 0 on Aug 19-22 2020.
5. Mechanism: FireScope's lightning part never exceeds 0.0001 on any fire in any window, below the alarm cutoff
   (0.0003-0.0004): it can never put a row on the alarm list. This also explains dev.17-21 (x1.5 / x3 weights stay below
   the cutoff). Scripts: v4/diag/parts.py, v4/diag/rf_predictable.py.

### D.ah PRE-REGISTERED 2026-12-06 17:45 PST (before scoring): dev.39 = dev.31 with a calibrated lightning part
The lightning part's output is mapped through isotonic regression onto the observed rate of large lightning-caused
starts, fitted on CROSS-FITTED predictions inside the training rows (one fold per training _grp block; population
weights; labels from training rows only), then the lightning part is refit on all training rows and passed through that
map. Nothing else changes (level constants k and k_out are refitted as dev.31 does, on the new combined score).
Scoring order and KEEP rule as D.aa, comparing against dev.31 (best.npz); 06:00 on the H06b windows. Search result.

**D.ah result (2026-12-06 17:55 PST): DISCARD.** Full test vs dev.31: AUROC, top-1 % precision, Brier and log loss LOSS,
PR-AUC win; systems 33 of 35. 06:00 (H06b): pooled 17.3 % vs Red Flag 17.4 % (dev.31 16.8 %), 2018-20 21.4 % (dev.31
19.6 %), 2021-23 11.7 %, 2024-25 13.8 %. The first 06:00 run crashed (a cross-fit fold whose training rows had an
all-blank input); fixed by skipping such folds (no cross-fit value) and re-run; the full-test verdict predates the fix
and does not depend on it. Reading: letting lightning reach the alarm list recovers 2018-20 catches (the D.ag
mechanism), but lifting the lightning probability everywhere costs every probability measure.

### D.ai PRE-REGISTERED 2026-12-06 17:56 PST (before scoring): dev.40 = dev.31 + a second, lightning trigger
Red Flag has two triggers (wind + low RH, or dry lightning); FireScope ranks everything by one probability in which the
lightning part is invisible at the top. dev.40 = dev.31 with p' = max(p, c * p_light): c is fitted on the TRAINING
population rows so that the weighted 99th percentile of c * p_light equals that of p (top-1 % quantile matching, no
labels). Rows whose lightning risk is top-tier for lightning rank as top-tier overall; nothing else changes. Scoring as
D.aa (v4_eval vs dev.31, systems, 06:00 H06b, pooled); KEEP rule as D.aa. Search result.

**D.ai result (2026-12-06 18:03 PST): DISCARD.** Full test vs dev.31: all five LOSS (AUROC 0.8249, pred/obs 1.33);
systems 33 of 35; 06:00 pooled H06b 16.5 % vs Red Flag 17.4 % (dev.31 16.8 %); 2018-20 unchanged (19.6 %). The
lightning part's own top 1 % does not contain the fires Red Flag caught on Aug 16-24 2020: its RANKING of those days is
weak, not only its level (D.ah lifted them because isotonic reshaped the level near the cutoff, at a cost everywhere).
Conclusion of D.ag-D.ai: the missing information is a dry-lightning FORECAST for the days themselves. FireScope's
sources (SPC convective + fire-weather outlooks, HRRR lightning threat, airport thunder) do not carry it for Aug 19-22
2020. Candidate source: the NWS Fire Weather Planning Forecast (FWF) Lightning Activity Level (LAL 1-6, 6 = dry
lightning), issued per fire-weather zone before 06:00 each morning, text archive on IEM (AFOS). IEM is gated until
2026-12-07 09:00; fetch through the gate only. It is an NWS forecast, not the warning; whether a product from the same
offices may be used is flagged to the owner before any release.

### D.aj PRE-REGISTERED 2026-12-06 18:06 PST (before any FWF file exists): dev.41 = dev.31 + NWS forecast lightning (LAL)
Owner 2026-12-06: "yes go ahead with the LAL test tomorrow" (an NWS forecast from the offices FireScope is judged against;
release remains the owner's call). Source: NWS Fire Weather Planning Forecasts (FWF) for the 10 WFOs covering
California, May-Nov 2001-2025, IEM AFOS archive (scripts_local/fwf_afos_fetch.py: Python through the IEM gate, one
office-year per request, 30 s apart, first file checked for LAL lines). Input lal_max = the highest Lightning Activity
Level (1-6; 6 = dry lightning) forecast for the scored day in the row's fire-weather zone, from the latest FWF issued
before 06:00 Pacific that day (the previous afternoon's issuance if no morning one); zone from the tile's Red Flag UGC
records. Blank where no product or no LAL line (never 0). Day part only, rising (as dev.33's rfw_prior), plus the
lightning part, rising. Parsing rules are fixed after reading the first raw files and BEFORE any row is scored; any
change after that is a new entry. Scoring order and KEEP rule as D.aa (vs dev.31; 06:00 on H06b windows, pooled).
Search result either way (2018-2025 viewed many times); a win then goes to the 2026 held-out season, once.

**D.aj parsing rules fixed 2026-12-07 10:34 PST (after reading the first raw files, BEFORE any row is scored).**
The 2018 FWFs carry LAL in every zone block ("* LAL....2." or "LAL..2 increasing to 4 in the afternoon"); 2026's do not
(thunder chance only). lal_max for (zone, date) = the highest level 1-6 on any LAL line for any period naming that date,
from the latest product issued before 06:00 local that date (ml/fwf_lightning.py: _lal, parse, morning; clock times and
rain amounts on the line are not levels; self-check in the module). Row -> zones from the tile's Red Flag UGC records;
row value = max over the tile's zones; blank if no zone has a value. Thunder chance and the "dry thunder/lightning"
wording are parsed but NOT model inputs in dev.41 (diagnostics only). 2018 check: 6 offices, 2,376-4,047 zone-days each,
every zone-day with a level, 9-19 zones per office of which all but 2 (HNX) are on tiles; max level 5 (SGX).

**D.aj source check 2026-12-07 11:14 PST (raw forecasts only, no model scored; rules already fixed).** Partial table
(65 files, 2018-2024): the products issued before 06:00 on 2020-08-17 forecast LAL 6 (dry lightning) for the LNU, SCU,
CZU and North Complex tiles; 2020-08-16 was 1-4 (the first outbreak morning was NOT forecast as dry lightning) and
08-18..08-22 back to 1-2 (holdovers are not in the forecast). LAL 6 zone-days: 2018 13, 2019 11, 2020 97, 2021 64, 2024 9.
Expectation written before scoring: if dev.41 gains, it gains on 08-17 rows; the 08-16 and holdover days stay missed.

**D.aj result (2026-12-07 13:44 PST): DISCARD.** Full test vs dev.31: PR-AUC LOSS, AUROC / top-1 % / Brier / log loss
tie (AUROC 0.8462, pred/obs 0.97); systems 33 of 35, and Burning Index PR-AUC is back to a tie on the finish line. 06:00
(H06b): pooled 18.0 % vs Red Flag 17.4 %, CI -3.1..+3.3, tie (best pooled point estimate so far; dev.31 16.8 %);
2018-20 20.6 % vs 24.2 % (dev.31 19.6 %), 2021-23 14.9 % vs 7.8 % WIN (first window win on H06b), 2024-25 15.2 % vs 13.0 %.
Data: 249 of 250 office-years (REV 2016 skipped on a connection error); 2001 archive nearly empty (STO, MTR 0 KB);
table 545,348 zone-days. Reading: the forecast level adds 06:00 catches in every window but costs ranking of the rarest
fires (PR-AUC), and only +1 point in 2018-20 where the 2020-08-16 first-morning and holdover fires remain unforecast
(D.aj source check). Next: per-fire diagnosis of which 2018-20 Red Flag catches dev.41 still misses.

**D.aj follow-up diagnostic (2026-12-07 14:15 PST; v4/diag/fires_2018_20.py, 2018-20 H06b, alarm share = Red Flag's).**
Of 173 large fires Red Flag caught before 06:00, dev.31 catches 85 and dev.41 94. dev.41 gains exactly where the source
check said: 2020-08-17 14 -> 20 of 21. Still missed (Red Flag caught / dev.41 caught): 08-20 14/2, 09-28 13/6,
08-16 9/1, 09-27 7/1, 08-19 7/1, 08-24 5/0. Two mechanisms remain: (1) lightning holdovers and the unforecast first
outbreak morning (08-16, 08-19..24); (2) NEW: the 2020-09-27/28 north-wind event (Glass, Zogg), where FireScope catches
7 of 20 -- a wind day, which the weather inputs should see. Next: compare the 06:00 forecast gust / RH / offshore
inputs on those rows with the measured values and with other wind days (is the forecast input or the model at fault).

**Sep 27-28 2020 wind-event diagnostic (2026-12-07 14:44 PST; v4/diag/wind_0927.py, parts_0927.py).** The 20 large
fires Red Flag caught: the 06:00 FORECAST inputs already rank them high among all 2018-20 large fires (gust 86th pctl,
offshore 89th, min RH 38th; measured 88 / 91 / 27), so the forecast is not the gap. dev.31 parts, weighted pctl among
all window rows (alarm list ~ top 2.5 %): day 96.5, growth 93.6, v3.7 blend 91.6, place 61.8, lightning 57.4, full 96.0
(min 71.5); other Red Flag-caught fires: full 97.8. A NEAR MISS just under the cutoff, not one broken part: the place
part and the v3.7 blend hold these rows back slightly. Not acted on: a wind-day-only reweighting fitted to one event
would be fitted to the answer (lesson: no test shaped by its own outcome).

### D.ak PRE-REGISTERED 2026-12-07 15:13 PST (before scoring): dev.42 and dev.43 = dev.41 split by model part
dev.41 (lal_max in the day AND lightning parts) gained 06:00 catches but lost PR-AUC. Which part does which is unknown.
dev.42 = dev.31 + lal_max in the LIGHTNING part only; dev.43 = dev.31 + lal_max in the DAY part only. Same table, same
rules as D.aj; scoring and KEEP rule as D.aa (vs dev.31). Both are scored whatever the first shows. Search results.

**D.ak result (2026-12-07 15:27 PST).** dev.42 (lightning part only): full test all five tie, 06:00 pooled 16.6 % (= no
change; the lightning part cannot reach the alarm cutoff, D.ag). dev.43 (day part only): PR-AUC LOSS (DISCARD), 06:00
pooled 18.0 %, 2021-23 WIN, 2018-20 20.6 % -- identical to dev.41. The day part carries both the 06:00 gain and the
PR-AUC cost.

### D.al PRE-REGISTERED 2026-12-07 15:29 PST (before scoring): dev.44 = dev.31 + lal6 in the day part
lal6 = 1 if lal_max == 6 (dry lightning, the Lightning Activity Level that defines a dry-lightning Red Flag day), 0 if
lal_max is 1-5, blank where no product. Day part only, rising. Why: levels 2-5 are common (2018: 88-96 % of zone-days
are 1, levels 2-5 most of the rest) and may add ranking noise that costs PR-AUC, while the gain sits on LAL-6 mornings
(2020-08-17). Chosen from the D.ak split and the meaning of LAL 6, not from scores of lal6 itself. Scoring and KEEP
rule as D.aa.

**D.al result (2026-12-07 15:36 PST): TIE (not kept by the evaluator: equal, with one more input).** Full test vs dev.31:
all five tie (AUROC 0.8461, pred/obs 0.97); systems 33 of 35 with no finish-line regression (dev.41/43 had one). 06:00
(H06b): pooled 17.7 % vs Red Flag 17.4 % (CI -3.3..+3.3 -> tie); 2018-20 20.9 % (best of any candidate; dev.31 19.6 %),
2021-23 13.5 % vs 7.8 % WIN, 2024-25 15.2 % vs 13.0 %. Reading: the binary dry-lightning forecast keeps most of the 06:00
gain of the graded level without its PR-AUC cost (levels 2-5 were ranking noise). First lightning candidate that does
not lose anything. Still a tie with Red Flag overall; the 2018-20 gap remains the lightning holdovers (2020-08-18..24)
and the unforecast first outbreak morning (08-16).

### D.am PRE-REGISTERED 2026-12-07 15:37 PST (before scoring): dev.45 = dev.44 + lal6_7d (holdovers)
lal6_7d = 1 if any of the 7 days BEFORE the scored day had lal6 = 1 in the tile's zones (forecasts issued before 06:00
those days, so known), 0 if all 7 days have a value and none is 6, blank otherwise. Day part only, rising; dev.44's
lal6 kept. Why: the remaining 2018-20 Red Flag-only fires are holdovers (2020-08-18..24) after the 08-17 LAL-6 morning.
Precedent: D.ac (dev.36) gave the 7 nights after an OBSERVED outbreak their own level constant and lost top-1 %
precision; dev.45 differs (forecast, learned day-part input, not a multiplier) but may fail the same way. 7 days as
D.ac (not tuned). Scoring vs dev.31 and KEEP rule as D.aa.

**D.am result (2026-12-07 15:45 PST): KEEP (search result).** v4_eval vs dev.31: AUROC WIN (0.8479), Brier WIN, log loss
WIN, PR-AUC tie, top-1 % tie; best.npz is now dev.45 (copy best_dev45_1207.npz; dev.31 kept as best_dev31_1206.npz).
Systems 33 of 35, but the finish line shows Burning Index PR-AUC as a tie again (dev.31 and dev.44 had none). 06:00 (H06b):
pooled 18.0 % vs Red Flag 17.4 %, CI -2.5..+4.0, tie (narrowest gap yet); 2018-20 22.4 % vs 24.2 % (dev.31 19.6 %, dev.44
20.9 %), 2021-23 12.1 % vs 7.8 % (tie; dev.44 won it), 2024-25 14.5 % vs 13.0 %. Reading: the forecast dry-lightning
history lifts the holdover days (the D.ac failure mode did not recur), but the finish line is not crossed: Red Flag
pooled is a tie and Burning Index PR-AUC is a tie. Per the tie rule: next, the BI PR-AUC tie cause.

**dev.45 Burning Index PR-AUC tie: cause found (2026-12-07 16:05 PST).** Weighted PR-AUC on the search folds: dev.31
0.001445, dev.45 0.001071 (BI 0.001297). Per-fire decomposition: one fire carries the whole change -- the Tubbs Fire row
(2017-10-08, 38.609 -122.629) moved from rank 2 to rank 3 of 38,142 (-0.000384 of AP; all other fires net ~0). The row that
moved above it is a fire-free control spot (2019-10-31, 34.186 -117.284) whose population weight is 0.0538, 51x a fire
row's 0.00105; neither row has lal6_7d = 1 (a refit side effect, not the new input). Top 1 %: 208 vs 210 large fires.
LESSON: with real-rate weights, this PR-AUC point estimate is decided by the order of the top ~3 rows; a one-rank swap
moves it 26 %. A model change aimed at that row would be fitted to the answer -- not done. The finish-line rule (owner
2026-12-04: PR-AUC tie counts as won if top-1 % wins and the point estimate is higher) depends on this point estimate;
whether to keep it is the owner's decision, asked 2026-12-07.

**Hypothesis check (owner 2026-12-07: is non-continuous / overnight data the limit at 06:00?).** No. dev.45's
end-of-day reference (the fire day's MEASURED inputs, all 24 h -- more than anything known at 06:00) vs 06:00: 2018-20
24.8 % vs 22.4 % (Red Flag 24.2 %), 2021-23 11.4 % vs 12.1 % (RF 7.8 %), 2024-25 15.9 % vs 14.5 % (RF 13.0 %). Perfect
same-day data is worth at most ~1.4-2.4 points and only reaches a tie in 2018-20; D.y's night-hours swap moved 06:00 by
0.2 points. The limit is the model and what no data feed carries (holdover ignitions), not data staleness.

**Finish-line rule change (owner 2026-12-07 16:08 PST, answered question).** A PR-AUC tie with an official system counts
as won when top-1 % precision wins AND the bootstrap MEDIAN of (FireScope - system) PR-AUC is > 0 (was: the point
estimate is higher). ml/measure_audit.paired now also returns diff_median; ml/v4_systems uses it. Point-rule outputs kept
as systems_<tag>_pointrule.json. Re-scored 16:10: dev.31 BI median +0.000162 (finish line clean), dev.44 +0.000126
(clean), dev.45 -0.0000524 (BI still a tie). So dev.45's PR-AUC deficit vs BI is not only the single point estimate: it
is small but holds across bootstrap draws. dev.44 is the strongest candidate that clears the finish line.

### D.an PRE-REGISTERED 2026-12-07 16:13 PST (before scoring): dev.46 = dev.44 + lal6_7d in the LIGHTNING part
dev.45 put lal6_7d (forecast LAL 6 in the 7 days before) in the day part: 06:00 2018-20 up to 22.4 % but PR-AUC slightly
below Burning Index across bootstrap draws. dev.46 keeps dev.44's lal6 in the day part and puts lal6_7d in the lightning
part only (trained on lightning-caused large starts -- what holdovers are), leaving the day-part ranking as dev.44's.
Expected risk (D.ag/D.ak): the lightning part may not reach the 06:00 alarm list, so the holdover gain may vanish.
Scored by v4_eval against best.npz = dev.45 (the current best; not dev.31), then systems (median rule), 06:00 H06b,
pooled. A candidate that clears the finish line AND matches dev.45 at 06:00 is the target.

**D.an result (2026-12-07 16:21 PST): DISCARD vs dev.45** (AUROC, Brier, log loss loss; PR-AUC and top-1 % tie). Finish
line clean (BI median +0.000126). 06:00 pooled 17.65 % vs Red Flag 17.4 % tie; 2018-20 20.7 %, 2021-23 13.5 % WIN, 2024-25
15.2 % -- the same as dev.44: in the lightning part the holdover flag is inert (third confirmation that the lightning part
cannot move the 06:00 alarm list: D.ag, D.ak, D.an).

**Perfect-information ceiling at 06:00, pooled (2026-12-07 16:50 PST).** dev.45's cross-validated predictions on the
MEASURED fire-day inputs (runs_dev.45.npz; more than anything known at 06:00), on the same 06:00 rows and the same pooled
event-clustered bootstrap as ml.v4_morning_pooled: 2018-20 24.2 % (= Red Flag 24.2 %), 2021-23 11.4 % (RF 7.8 %),
2024-25 15.9 % (RF 13.0 %); POOLED 19.0 % vs Red Flag 17.4 %, 90 % CI -1.8..+4.9 -> TIE. Conclusion: with 633 fire events
the 06:00 test cannot show a statistically certain win over Red Flag for this model family even with perfect same-day
weather; better or more continuous data cannot close it. What can: a substantially better ranking on Red Flag days, or
more fire events (each new season adds ~100-200). Recommendation to owner: stop small-tweak search on this contest.

**Blocker found before the 2026 held-out test (17:03 PST 2026-12-07).** (1) NWS stopped issuing LAL in the
Fire Weather Planning Forecast after 2024: fwf_lal.json has ~4,500 zone-days a month May-Nov 2024, 256 in Dec 2024, 40 in
all of 2025, 0 in 2026. dev.44/dev.45's new input is blank for the whole 2026 season and for any live run, so on 2026 the
candidate is dev.31 plus an empty column; its gains came only from 2018-2024 archive rows and cannot ship as built.
(2) 2026 large-fire labels exist only in merged_v38_l28.csv (WFIGS perimeters, 41 large-fire rows; merged_v38.csv has 0).
The one-time 2026 test was NOT run; owner decision needed. Live-available replacement for LAL: observed lightning
(the thunder_night inputs) with a holdover decay (literature: most holdovers within 1-3 days, tail to ~7-14).

### D.ao PRE-REGISTERED 2026-12-07 17:06 PST (before scoring): dev.47 = dev.31 + thunder_fade (observed holdover)
Owner 2026-12-07: "yes go ahead with all 3" (LAL replacement, longer 06:00 test, keep 2026 unspent). best.npz reset to
dev.31 (copied from best_dev31_1206.npz; dev.45 kept as best_dev45_1207.npz) because dev.45's LAL input does not exist
after 2024 and cannot ship. thunder_fade = 7-day observed overnight thunder (ASOS, 50 km), weight halving per day back,
day part. Self-check: 0.38 on 2020-08-19 at 37.4,-122.2 (after the Aug 16-17 outbreak), 0 on 2020-07-10. Scored by
v4_eval vs dev.31, then systems (median rule), 06:00 H06b, pooled. KEEP if no full-test loss and 06:00 pooled not below dev.31.

### D.ap PRE-REGISTERED 2026-12-07 17:16 PST (before any 2015-17 06:00 number is seen): window "2015-17 H06g"
Why: the pooled 06:00 test (633 fire events) cannot resolve a ~2-point edge (even the perfect-information ceiling ties).
2015-17 adds 262 events (+41 %; 2014 has 0 large-fire rows). Forecasts: HRRR 06Z from the GRIB2 archive (ml/hrrr_grib,
own numpy decoder for template 5.3; pip install was blocked). Checked vs the Zarr archive 2018-08-01: gust, wind, direction
exact (<= 0.02), temperature 0.12 (Zarr float16 rounding), daily-minimum RH within 2.1 (RH from dewpoint: old files have
no RH). Old runs are short (06Z to 15 h in 2015-16 = 14:00 PDT, 18 h in 2017), so late fire-day hours are blank:
harder for FireScope, never easier. Separate cache morning_cache_h06g, own forecast correction fitted on it (label-free,
as every window), so the frozen 2018-20 H06b window is unchanged. Scoring: the window is added to the pooled test
(2015-17 H06g + 2018-20/2021-23/2024-25 H06b) for dev.31 (shippable best) and the candidate of D.ao; verdict rule unchanged.

**D.ao result (2026-12-07 17:22 PST): DISCARD.** vs dev.31: AUROC win, top-1 % precision LOSS, rest tie. 06:00 pooled
16.3 % (dev.31 16.8 %, Red Flag 17.4 %); 2018-20 20.3 % (dev.31-like, RF 24.2 %): the observed-thunder holdover fade does
not reproduce LAL's 2018-20 gain. Reading: LAL's value was the FORECAST of dry lightning (known the morning before the
strikes), which observed reports a day later cannot replace; with LAL gone, no live source gives it. Lightning holdover
line closed (D.ag-D.ao). Remaining lever: the larger 06:00 test (D.ap, cache building).

**D.ap amendment (2026-12-07 17:40 PST, before any 2015-17 number):** D.ao's candidate (dev.47) was discarded, so the
2015-17 window and the 4-window pool are scored for dev.31 only (v4/run_h06g.sh, starts when the GRIB build ends).
Correction fitted as D.af (scripts_local/fit_h06g_corr.py). Matching checked on the first batch: 15 of 16 dev rows have a file.

### Independent review handoff (2026-12-07)
Review conclusion: the checked-in evidence does **not** demonstrate deliberate sabotage by Claude. It does document
correctable research and implementation failures: same-day lightning leakage (lesson 21), a partial-year forecast scale
mismatch that made dev.37 look better than it was (D.af), data-source mixing across states (D.u), and other recorded
harness/calibration errors. The log shows those findings being disclosed, affected results voided or candidates withdrawn,
and the baseline restored. This supports a hard/noisy-benchmark explanation; it cannot establish intent or authorship for
every session/worktree.

The finish lines are separate. The Burning Index comparison is PR-AUC on the official-system evaluation; the 06:00
comparison is equal-alarm-budget fire capture against Red Flag warnings. The latest registry says the shippable dev.31
is the 06:00 baseline, dev.44 cleared the revised Burning Index finish line but depends on LAL unavailable for live use
after 2024, and dev.47 was discarded. D.ap is the pre-registered longer 2015-17 06:00 window and its first report must
remain a one-time evaluation: finish the registered dev.31-only run, report coverage and the event-clustered CI, and do
not tune to that result. Keep 2026 genuinely held out for a later prospective check. Any future candidate must use inputs
available at the stated scoring time, use source/scale parity across eras, and be judged on both finish lines under
pre-registered rules. No claim of a reliable 06:00 win is supported until an untouched test shows it.

**D.ap result (2026-12-07 20:51 PST; one-time, reported as-is, per the independent review handoff).** dev.31, 06:00:
2015-17 H06g FireScope 21.9 % vs Red Flag 10.6 %, 90 % CI +6.2..+15.6 (win); POOLED 2015-17 + 2018-20/2021-23/2024-25
H06b (1,435 large fires, 853 events) FireScope 18.35 % vs Red Flag 15.39 %, 90 % CI +0.07..+5.49 -> "win" by the rule.
Coverage: 4,918 of 5,620 2015-17 dev rows have a forecast file; large-fire rows 305/354 (2015 80/84, 2016 72/106, 2017
153/164); fire events 223/262; v4_morning scored 4,872 rows. Old runs stop at 14:00 PDT (2015-16) / ~17:00 (2017).
**NOT CLAIMABLE -- benchmark validity problem found in the same hour (before any tuning):** ml/red_flag stores IEM
vtec_events_bypoint "issue", which is the VTEC event BEGIN (in-effect) time, not product publication time (Tubbs,
2017-10-08: "issue" 18:00Z = 11:00 PDT on the fire day; IEM returns no publication-time field there). rfw_prior therefore
credits Red Flag only for warnings IN EFFECT before 06:00, not all warnings PUBLISHED before 06:00 -> Red Flag is
under-credited in every 06:00 window, most where warnings start late in the day: by year, large fires with a warning
any time that day vs "before 06:00": 2015 28 % vs 0 %, 2017 31 % vs 17 %, 2020 31 % vs 25 %, 2022 8.5 % vs 0 %.
Median warning length 12 h in 2014-16 vs 19-20 h in 2018-20 (era difference in NWS begin times). Every earlier 06:00
number (all windows, all candidates) carries this bias in FireScope's favour. Lesson 29: a benchmark's timestamps must be
checked for meaning (publication vs validity) before any "known before" comparison. Fix needs publication times (IEM
vtec_event product list per event, through the IEM gate); owner decision, then re-score pre-registered.

**D.ap follow-up (2026-12-07 21:14 PST, one gated IEM request, information only):** IEM json/vtec_events.py (per office
and year) returns product_issue = publication time. Tubbs warning MTR 2017 #6: issue (in effect) 2017-10-08 18:00Z,
product_issue 2017-10-06 16:49Z -- published two days before the fire, yet counted as a Red Flag miss at 06:00 on
10-08. Fix size: ~110 requests (California-area offices x 2015-2025), match our stored events on (issue, expire).
Benchmark change awaits the owner.

### D.aq PRE-REGISTERED 2026-12-08 00:35 PST (owner decision, before any corrected number): Red Flag by PUBLICATION time
Owner 2026-12-08 (answered question): "Fix it, re-score once". Rule (the correct reading of D11 "known before 06:00"):
a row counts as warned when an NWS Red Flag Warning covering its tile was PUBLISHED (IEM product_issue) before 06:00
Pacific on the row's date AND its in-effect period [issue, expire] overlaps that date (starts before the day ends, not
expired before it begins). Publication times: IEM json/vtec_events.py, offices EKA MFR STO MTR HNX LOX SGX REV VEF PSR,
2015-2025 (110 requests through the IEM gate), stored in firescope_backfill/rfw_pub/. Our tile events are matched on
(issue, expire); if several office events match with different publication times, the EARLIEST is used (benefit to Red
Flag); unmatched events keep the old rule (in effect before 06:00) and are counted and reported. Old rfw_prior stays as
it was. Bounds measured 2026-12-08 00:30 before this rule (local data only): today's rule pooled RF 15.4 vs FS 18.35
(+0.07..+5.5); any-warning-that-day RF 25.2 vs FS 25.5 (-3.0..+3.3). Scoring, ONCE: dev.31 (no model change), windows
2015-17 H06g + 2018-20/2021-23/2024-25 H06b and the 4-window pool, FireScope alarm budget = Red Flag's corrected
alarm share per window (as always). Verdict rule unchanged. 2026 stays unspent; no tuning on this result.

**D.aq amendment (00:46 PST 2026-12-08, before any corrected score):** 110 office-year lists fetched (gate,
00:35-00:45). Exact (issue, expire) matching left 28 % of row-event checks unmatched because our tile files hold each
ZONE's in-effect period while IEM's office list holds the EVENT's (expire = latest over zones). Matching now: exact
(issue, expire) first (also learns each zone's office), then same start minute + same office + office event ending no
earlier than the zone; earliest publication if several. Self-check (2015-2025 dev rows): Tubbs 2017-10-08 old 0 -> new
1; rows warned 670 -> 975; rows losing a warning 0; large fires warned before 06:00 257 -> 352 of 1,532; row-event
checks matched 953, unmatched 209 (18 %; mostly zones added to an event later, which keep the old in-effect rule:
a small residual bias toward FireScope, bounded by the any-warning upper bound). Scoring starts now, once.

**D.aq result (2026-12-08 01:21 PST; one-time, reported as-is): TIE.** dev.31 at 06:00 vs NWS Red Flag credited by
PUBLICATION time (first run 00:46 was killed at session end before writing any output; restarted 01:13, no number had
been produced). Alarm share roughly doubles vs the in-effect rule (2015-17 2.2 -> 4.1 %, 2021-23 0.9 -> 1.6 %).
2015-17 H06g: FireScope 27.6 % vs Red Flag 18.9 %, 90 % CI +3.1..+14.2 (win). 2018-20 H06b: RF 29.3 vs FS 24.0, CI
-10.1..+1.0 (tie). 2021-23 H06b: FS 17.7 vs RF 16.7 (tie). 2024-25 H06b: 17.4 vs 17.4 (tie). POOLED (1,435 large
fires, 853 events): Red Flag 22.2 %, FireScope 23.0 %, CI -2.4..+4.0 -> TIE. This replaces the D.ap pooled "win",
which came from the in-effect timing bug. Residual bias toward FireScope remains small (18 % of event checks unmatched,
old rule). Conclusion: FireScope MATCHES NWS Red Flag Warnings at 06:00 over 2015-2025; no reliable 06:00 win is
supported. All historical windows are now used; per the independent review handoff, the next 06:00 evidence must be
prospective (2026 season, untouched, scored once with this publication-time rule). No tuning on this result.

### D.ar PRE-REGISTERED 2026-12-08 15:12 PST (owner: "yes score 2026 now"): the 2026 season at 06:00, ONCE
Written before any 2026 label, forecast file, Red Flag publication time or score existed. Model: the shipped artifact
ml/models/v4_dev31.pkl as-is (dev.31 fitted on all development rows, refit 2026-12-06; 2026 never seen). Rows: the
2026 rows of merged_v38.csv (FIRMS detections + spatial/matched controls, data to ~2026-11-28), region not south-high
(as every development window), inputs built exactly as ml.v4_cache (v39 training inputs, lightning_risk, dry thunder).
Label: large_start = fire row inside a mapped perimeter >= 1,000 acres by ml.backfill_matched.label_size's rule (alarm
<= day <= containment + 3 d). FRAP has not published 2026 (our /api/history/perimeters?year=2026 returns 0;
perimeter_cache/perimeters_2026.json is empty since 11-26), so 2026 perimeters = NIFC WFIGS Interagency Perimeters
(perimeter_cache/wfigs_ca_live.json, fetched 2026-12-08 10:07 by the daily history job): acres = poly_GISAcres,
alarm = attr_FireDiscoveryDateTime, containment = attr_ContainmentDateTime. Source-parity check FIRST, on 2025 dev
rows only (WFIGS 2025 vs FRAP 2025 labels): if fewer than 90 % of FRAP large-fire rows are also large by WFIGS, or WFIGS
adds more than 10 % extra, STOP and report to the owner without scoring. Forecast: HRRR 06Z (ml.hrrr_morning, same
cache morning_cache_h06) with the H06b correction (forecast_correction_h06_blend.json), as 2018-25. Red Flag: D.aq
publication-time rule; 2026 office lists (10 offices, 10 requests through the IEM gate) into rfw_pub/. Scoring as
ml.v4_morning: FireScope alarm budget = Red Flag's alarm share on the 2026 rows, event-clustered 90 % bootstrap CI
(1,000 resamples, seed 0), verdict win iff lower bound > 0, loss iff upper < 0, else tie. Expected power: WFIGS lists
38 California fires >= 1,000 acres discovered in 2026 (fewer will have a scored row), so the CI will be wide; a tie
is the likely outcome unless the gap is large. Reported as-is with coverage; no tuning, no re-run on this season.

**D.ar STOPPED at the parity gate (2026-12-08 15:17 PST; no 2026 label, forecast or score was looked at).** Inputs
prepared: rfw_pub 2026 (10 gated requests, 77 warnings), HRRR 06Z cache for 2026 (1,390 cell-days), WFIGS perimeters in
FRAP names (scripts_local/wfigs_perims.py -> perimeter_cache_wfigs/), rows labelled by the unchanged label-size CLI.
Parity on 2025 (526 fire rows): FRAP large-fire rows 55, WFIGS 44, both 43 -> WFIGS finds 78.2 % of FRAP's (gate 90 %),
extra 1.8 %. Misses are source gaps, not chance: BUTLER 2025 (FRAP 21,058 ac, 11 rows) is absent from the WFIGS file;
JAW's WFIGS polygon says 0.1 ac (attr_IncidentSize 4,327). A 2026 score on WFIGS labels would drop a fifth of large-fire
rows, concentrated in big multi-day fires. Per the pre-registration: not scored; 2026 stays unspent; owner decides.
Owner 2026-12-08 15:35: wait for CAL FIRE FRAP 2026 perimeters, then run D.ar unchanged (FRAP labels, no WFIGS), once.

**D.as pre-registered (2026-12-09 08:19 PST, before any score is computed): Burning Index at 06:00.** Question: does
FireScope's 06:00 score beat the USFS Burning Index a forecaster has at 06:00? Until now Burning Index was only compared
on the fire day's measured weather (dev.31 won all 5 measures there); every 06:00 test was against Red Flag.
- Candidate: dev.31 only (the shippable baseline), its saved 06:00 scores (morning_dev.31h06g_*.npz: p_am, y, w, k), no
  refit, no tuning, run once. Windows: 2015-17 H06g + 2018-20/2021-23/2024-25 H06b, pooled (the D.aq set), plus per window.
- Burning Index known at 06:00 = the previous day's (t-1) gridMET BI at the row's nearest tile (gridmet_daily, RAW);
  NFDRS publishes the day's BI the same afternoon, so t-1 is known by 06:00. Same-day BI reported as a reference only.
- Measures: PR-AUC (average precision, population weights) and top-1% precision on the scored rows k; FireScope minus
  BI with a 90 % CI from a 1,000-draw event-clustered paired bootstrap (fires by date x region, controls iid), as D.ap.
- Verdict: win if the PR-AUC CI is above 0; a PR-AUC tie counts as won only if top-1% precision wins and the PR-AUC point
  estimate is higher (owner 2026-12-04); loss if the CI is below 0.
- Parity gates (stop, report, no score, if either fails): (1) same-day nearest-tile gridMET BI vs the model's bench_bi on
  the scored rows, Spearman >= 0.95; (2) t-1 BI present for >= 95 % of scored rows.

**D.as result (2026-12-09 08:20 PST; one-time, reported as-is).** Gates passed (Spearman 0.978; t-1 coverage 100 %).
POOLED (16,141 rows, 1,435 large fires, 853 events): PR-AUC FireScope 0.00145 vs Burning Index (t-1) 0.00535, 90 % CI
-0.0082..+0.0014 -> TIE, and the Burning Index point estimate is higher, so the top-rank rule does not turn it into a
win; top-1 % precision FireScope 0.00074 vs 0.00016, CI +0.0004..+0.0008 (win). By window: 2015-17 tie, 2018-20 tie
(Burning Index PR-AUC point higher in both), 2021-23 WIN, 2024-25 WIN. Reference, same-day BI: pooled win by the top-rank
rule. **Open anomaly, not explained:** the t-1 Burning Index has 8.6x the PR-AUC of the same-day index (0.00535 vs
0.00062); among the 15 highest-ranked rows, t-1 BI holds 11 fires vs 8 for same-day. One untested candidate cause is
label timing (acq_date = first satellite detection, which can fall the day after ignition, making t-1 the true fire
day). Not used to change any model.

**D.as anomaly check (2026-12-09 08:34 PST; diagnostic, no model change).** (1) Date alignment: same-day tile BI vs the
model's bench_bi Spearman 0.978, vs 0.822 (t-1) and 0.826 (t+1): the gridMET files are not shifted. (2) Sturdier
measures on the same 16,141 rows: AUROC t-1 0.593 vs same-day 0.588; large fires caught in the riskiest 10 % 16.0 % vs
16.4 %, riskiest 3 % 4.8 % vs 5.1 %. The two days carry the same information; the 8.6x PR-AUC gap comes from a few
top-ranked rows (PR-AUC fragility, as D20-D21). (3) Label timing ruled out: FPA DISCOVERY_DATE vs CAL FIRE FRAP
ALARM_DATE for 380 of 488 large fires 2015-2024 (matched by name and size within 2x): 90.5 % the same day, 2.9 %
discovered 1-2 days after the alarm. The D.as verdict stands as reported: PR-AUC tie with the index's point estimate
higher, top-1 % precision win.

**D.at pre-registered (2026-12-09 08:35 PST, before any score is computed): the other five indices at 06:00.** Owner: v4.0
is done only when every official system is beaten, including at 06:00. Same design, rules and gates as D.as, one run, no
tuning: dev.31's saved 06:00 scores (morning_dev.31h06g_*.npz) against each index as known at 06:00, i.e. the previous
day's (t-1) value from gridMET daily at the row's nearest tile: ERC (erc), 100-h and 1000-h fuel moisture (fm100, fm1000;
lower = more danger, sign flipped as in train_ab._refs), Fosberg FFWI (fire_danger._ffwi of tmmx, rmin, vs) and
Hot-Dry-Windy (vpd x vs, as fire_danger). Windows pooled 2015-17 H06g + 2018-20/2021-23/2024-25 H06b, plus per window.
Measures, CI and verdict as D.as (PR-AUC; tie won only if top-1 % precision wins and the PR-AUC point is higher). Gates per
index, that index unscored if either fails: same-day tile value vs the model's own column Spearman >= 0.95; t-1 present
for >= 95 % of rows. Sturdier measures (AUROC, caught at riskiest 10 % / 3 %) reported alongside, not used for the verdict.

**D.at result (2026-12-09 08:37 PST; one-time, reported as-is).** Gates passed for all five (Spearman 0.983-0.987;
t-1 coverage 100 %). POOLED (16,141 rows, 1,435 large fires, 853 events), FireScope 06:00 PR-AUC 0.00145 against:
ERC 0.00010 (CI +0.00025..+0.0056) WIN; 100-h 0.00012 WIN; 1000-h 0.00011 WIN; Hot-Dry-Windy 0.00008 WIN; Fosberg
0.00062 (CI -0.00034..+0.0052, tie) won by the top-rank rule (top-1 % precision 0.00074 vs 0.00020, point higher).
Every window wins for all five (Fosberg by the top-rank rule in 2015-17 and 2018-20). AUROC FireScope 0.820 vs 0.54-0.68.
**Standing at 06:00:** five of seven official systems beaten; open: Burning Index (D.as, PR-AUC tie with the index's
point higher) and NWS Red Flag Warnings (D.aq, tie).

**Why the Burning Index leads 06:00 PR-AUC (2026-12-09 08:44 PST; diagnostic, no model change).** With population
weights a control row weighs ~1,700 times a fire row (median 1.36 vs ~0.0008), so weighted PR-AUC is set almost entirely
by the fires ranked above the first control. The previous-day Burning Index has 9 (Sep 9 2020 north, Nov 2018) before its
first control; FireScope has 2. Removing those leading fires: Burning Index 0.000085, FireScope 0.000377. Below them
FireScope's top is far richer: fires in the top 20 / 40 / 100 rows 15 / 31 / 66 vs 11 / 17 / 25, weighted precision in
the top 100 0.00119 vs 0.00020. The fire-free rows FireScope ranks above the outbreak fires are Oct 2019 south wind days
and Sep 2020 north. Lesson: on these windows the PR-AUC verdict hangs on a handful of rows from two or three outbreak
days; tuning a candidate to those rows would be over-fitting the finish line. A fix must come from physics that holds
across years and be judged on every finish line, pre-registered.

**D.au pre-registered (2026-12-09 09:14 PST, before any score is computed): dev.48 = frozen dev.31 + spc_fw_wind.** Physics:
the outbreak days that decide the 06:00 Burning Index tie (Sep 9 2020, Nov 2018, Oct 2019) are regional wind plus
low-humidity events, which the NOAA SPC Day-1 fire-weather outlook maps as Elevated / Critical / Extremely Critical areas
the night before. dev.31 uses only the outlook's dry-thunder areas. spc_fw_wind = the highest wind/RH category whose
polygon contains the place (0 none, 1 ELEV, 2 CRIT, 3 EXTM), from the latest Day-1 product issued before 13:00 UTC (06:00
PDT; stricter in winter); blank before 2006 (the archive starts 2006-01). Monotone rising, day and growth parts.
Timing check: 7 of 4,821 archived products were issued at 13:xx UTC; none carried a dry-thunder area, so dev.31's
spc_dry_thunder (14:00 UTC cutoff) took no post-06:00 data. Source rule: one source (SPC), the second single-source input
after overnight thunder; flagged for the owner. Runs, in order: v4_eval vs dev.31 (search folds), v4_systems (7 systems),
06:00 Red Flag by publication time (FS_RFW_PUB=1) on 2015-17 H06g + 2018-20/2021-23/2024-25 H06b, pooled, then the D.as
and D.at scorers on dev.48's 06:00 scores. KEEP rule unchanged (v4_eval vs dev.31). The 06:00 windows have been looked
at before: any 06:00 gain here is development evidence, not a claim; the claim needs an untouched season (2026).

**D.au result (2026-12-09 09:45 PST): dev.48 DISCARD.** v4_eval vs dev.31: KEEP by the loop rule (AUROC 0.8464 win; PR-AUC,
top-1 %, Brier skill, log loss ties). Finish lines: systems 33 of 35 with the Burning Index PR-AUC back to an unwon tie
(dev.31 cleared it); 06:00 Red Flag by publication 23.8 % vs 22.2 %, CI -1.3..+4.6, tie (dev.31 23.0 %); 06:00 Burning
Index LOSS, PR-AUC 0.00040 vs 0.00535, CI -0.0093..-0.0003 (dev.31 tie), though top-1 % precision rose (0.00082 vs dev.31
0.00074; index 0.00016); 06:00 Fosberg pooled tie (dev.31 won by the top-rank rule); ERC, 100-h, 1000-h, Hot-Dry-Windy
still won. Lesson 30: a region-wide outbreak signal lifts the fire-free rows inside the same outlook areas as much as the
fires, so it improves broad ranking (AUROC, top-1 %, Red Flag capture) while pushing a control above the few leading
fires that decide population-weighted PR-AUC. Signals that separate fires from controls on the SAME outbreak day are
what that measure rewards.

**What sits above FireScope's leading 06:00 fires (2026-12-09 10:14 PST; diagnostic).** FireScope's first fire-free row
(rank 3) is a same-place case-crossover control: the tile of the 2019-10-31 fire, sampled on 2019-10-24, itself an
extreme Santa Ana day (the Tick Fire started elsewhere that day), weight 1.357, about 1,700 times a fire row. The next
fire-free rows are the same October 2019 series. Nothing known at 06:00 separates "this tile burns on Oct 31 but not on
Oct 24". The population-weighted PR-AUC verdict against the Burning Index at 06:00 therefore turns on which outbreak
days drew a heavy same-place control in the sample: a property of the control sampling, not of either system's skill.
Lesson 31: before chasing a PR-AUC gap, check what ranks above the leading fires; if it is a sampled control on an
outbreak day, a model change cannot fix it fairly.

**D.av pre-registered (2026-12-09 13:04 PST, owner choice "denser 06:00 test", before any row exists): FireScope vs the
Burning Index at 06:00 on a population sample.** Why: the 06:00 controls are 99 % case-crossover rows (same place, other
day; 11,640 rows at about 1.37 weight each), drawn next to fires, so one sampled outbreak-day control decides the
population-weighted PR-AUC (lesson 31). Design: 16,000 random FireScope tile-days, uniform over the 4,142 grid tiles and
every date 2015-01-01..2025-12-31, skipping tile-days within 0.25 deg of an FPA fire that day (ml.backfill_matched
population, seed 7). Built with the same feature code and enrichment chain as the day controls (run_dayctl_extras.sh
stages), plus the same 06:00 HRRR caches; TEST-ONLY: never merged into training. Score set: every fire row of the four
06:00 windows (2015-17 H06g, 2018-20 / 2021-23 / 2024-25 H06b; FireScope scored out of fold as now) plus these
population rows as the only controls, population-weighted by T._population_weights. Burning Index = previous day's
gridMET value at the nearest tile (as D.as). Measures and rule unchanged: PR-AUC and precision at the riskiest 1 %, 1,000
event-clustered bootstrap draws, 90 % CI; win = CI above 0; a PR-AUC tie counts as won only if top-1 % wins and the point
estimate is higher. Also scored on the same rows: ERC, 100-h, 1000-h, Fosberg, Hot-Dry-Windy (D.at). The case-crossover
06:00 result (D.as: tie) stays published beside it; this test does not replace it. Model: dev.31 frozen, no change.

**D.aw pre-registered (2026-12-09 17:53 PST, owner "add the pre-2015 6am test", before any GEFS file exists): the 06:00
tests for 2001-2009.** Forecast source: NOAA GEFSv12 reforecast, control member c00, 00Z run of the fire day (UTC; starts
16:00/17:00 Pacific the evening before, so known by 06:00), 0.25 deg, 3-hourly; gust, 10 m wind, 2 m temperature and
specific humidity, surface pressure (ml/gefs_morning, AWS open data, no key). A different forecast source from the HRRR
windows, reported as its own windows. Correction: morning_eval.fit_correction onto the model's blended columns, fitted on
2001-2009 inputs only, no labels (as D.ap). Windows: "2001-05 GEFS" (Burning Index + 5 indices only: the Red Flag archive
starts 2006) and "2006-09 GEFS" (Red Flag too; no publication times before 2015, so a warning counts when in effect before
06:00, the pre-D.aq rule). 2010-2014 (audit block 402) stays locked and is NOT scored. Model: dev.31 frozen, out of fold.
Scored: Red Flag (v4_morning, FS_RFW_PUB=1) and pooled 2006-2025 with the four HRRR windows; Burning Index (D.as rule) and
ERC / 100-h / 1000-h / Fosberg / Hot-Dry-Windy (D.at rule) per window and pooled 2001-2025. Measures, bootstrap and verdict
rules unchanged. GEFS is coarser (0.25 deg vs 3 km, 3-hourly vs hourly): expected to be harder for FireScope.

**D.aw result (2026-12-10 01:13 PST; dev.31 frozen, out of fold).** Build: 28,860 cell-days, 0 without a run (one DNS
outage, resumed; back-off added in 6912f48). Correction fitted on 19,528 pairs. Red Flag at 06:00: 2006-09 GEFS FireScope
33.6 % vs 12.5 % at Red Flag's alarm budget (2.0 % of tile-days), CI +13.4..+29.0, WIN; pooled 2006-2025 (2006-09 GEFS +
four HRRR windows; 2,009 large fires, 1,238 events) 26.7 % vs 18.8 %, CI +4.2..+11.6, WIN. Caveat (must travel with the
claim): before 2015 Red Flag counts by the in-effect rule, which in 2015-2025 caught 17.4 % against 22.2 % by publication
time, about 5 points fewer; the 2006-09 margin (+21 points) is about four times that, but the rule effect before 2015 is
not measured. Burning Index known at 06:00: wins in 2001-05, 2006-09, 2021-23, 2024-25; ties in 2015-17 and 2018-20;
pooled 2001-2025 (2,393 large fires) PR-AUC 0.00084 vs 0.00154, CI -0.0022..+0.0012, TIE, top-1 % precision 0.00065 vs
0.00012 (win): not won by the top-rank rule (index point estimate higher). ERC, 100-h, 1000-h, Fosberg, Hot-Dry-Windy:
pooled 2001-2025 WIN each (Fosberg now a clean CI win). The Burning Index gap again sits in the two windows that hold the
2017-2020 outbreak days (lesson 31); D.av (population controls) is the pre-registered answer to that.

**D.av build note (2026-12-10 05:46 PST, before any score).** Rows: 15,892 of 16,000 built (108 failed the feature or
quality checks, 0.7 %; random sample, so no bias by construction). One deviation from the day-control chain: the
"raw readings" re-read step ran at 25 rows/min (~10 h) and was stopped after 201 rows; on those rows it would fill 13
blank event cells (about 0.06 per row) because the population rows already carry every raw column; the day-control
build's own raw step wrote 0 rows, so the population rows match how the day controls were built. A scorer parity check
rebuilt 496 dev rows the same way: 102 numeric columns, 0 mismatches.

**D.av result (2026-12-10 08:13 PST; dev.31 frozen, out of fold, scored once).** Score set: 19,214 rows with a 06:00
forecast (1,445 large fires, 861 events; 17,769 population tile-days; 1,586 population rows had no forecast: 2018 before
the HRRR Zarr archive and 2015-17 GRIB gaps). Burning Index known at 06:00, pooled 2015-2025: PR-AUC FireScope 0.00238 vs
0.000064, CI -0.0012..+0.0040 (tie); precision at the riskiest 1 % 0.000375 vs 0.000051, CI +0.00023..+0.00042 (win);
FireScope point estimate higher: WIN by the pre-registered top-rank rule. Per window: 2015-17 tie (index point estimate
higher), 2018-20 win (top-rank rule), 2021-23 win, 2024-25 win. ERC, 100-h, 1000-h, Fosberg, Hot-Dry-Windy pooled: WIN
each with the CI above 0. Reading: on a population sample the case-crossover result (D.as tie, index point estimate higher)
does not hold; the one sampled outbreak-day control (lesson 31) drove it. Both results are published side by side; D.as is
not withdrawn. Lesson 32: a test whose controls are drawn next to the fires answers "which day at this place", a
population sample answers "which places today"; FireScope's public claim is the second, so the population test is the
one that matches the product, and the case-crossover test stays as the harder within-place check.

**D.ax pre-registered (2026-12-10 08:14 PST, before any score): the full-day seven-system comparison on the population
sample.** The two open full-day ties (Burning Index and Fosberg PR-AUC) sit on the same case-crossover controls. Score set:
every dev fire row of 2015-2025 (search blocks 403-405) plus the D.av population rows (all 15,881, no forecast needed) as
the only controls. FireScope: dev.31 end-of-day score, out of fold by 5-year block (trained without that block and the
audit block, as v4_eval). Systems: T._refs on the same rows, each calibrated on the other blocks' dev rows
(gates.fit_reference_probs, as v4_systems). Measures, bootstrap (300 event-clustered draws), real-rate weighting for
Brier and log loss, and the finish-line rule (top-rank rule with the bootstrap median) exactly as ml/v4_systems. Model
unchanged. The case-crossover full-day result (33 of 35) stays published beside it.

**D.ax result (2026-12-10 08:20 PST, scored once).** 20,898 rows (1,543 large fires; 2015-2025, blocks 403-405).
32 of 35 wins. Burning Index PR-AUC tie (FireScope 0.00242 vs 0.000065, bootstrap median difference +0.0026, top-1 %
0.00059 vs 0.000061 win) and Fosberg PR-AUC tie (0.00242 vs 0.00135, median +0.0018, top-1 % win): both WON by the
top-rank rule, so the two full-day ties open since v3.9 close on the population sample. NEW non-win: NWS Red Flag
precision at the riskiest 1 % is a TIE with the warning's point estimate higher (0.00059 vs 0.00067, median -0.000077);
it was a win on the case-crossover set (0.00109 vs 0.00055). Finish line on this test: 34 of 35, still not won: Red Flag
top-1 %. Next (tie loop): D.ay diagnostic, which fires the warned tile-days catch inside the riskiest 1 % that
FireScope ranks lower (region, month, wind-driven vs not), before any model change.

**D.ay diagnostic (2026-12-10 08:47 PST; predictions refit identically to D.ax, saved v4/d_ay_preds.npz).** The Red Flag
"top 1 %" is every warned tile-day, 1.49 % of the weighted rows (a binary score cannot be cut at 1 %). At the SAME
alarm share FireScope's precision is 0.00050 vs the warning's 0.00067, so the gap is real, not a cut artefact. Large
fires inside the alarm: warning only 199, FireScope only 98, both 192. The warning-only fires sit on 103 dates; 88
are in 2020, 37 on 2020-08-16..20 (the August 2020 dry-lightning siege), 10 on 2015-07-30, 5 on 2017-08-08; 90 in
August. Their lightning inputs are blank-like: median spc_dry_thunder 0 and own_dry_thunder 0 (same as all fires).
Lesson 33: the warning's remaining edge is dry-lightning outbreak days, where forecasters issue Red Flag for
lightning and FireScope's thunder inputs read zero. Next (D.az): measure how many of those 199 fires have any
non-zero dry-thunder or lightning input on the day, and which archived source (SPC dry-thunder outlook, NLDN-free
GOES GLM flashes, Red Flag text "lightning") was available by the forecast time, before any model change.

**DEFECT in D.av / D.ax / D.ay (found 2026-12-10 08:50 PST while starting D.az): the population rows had NO thunder
inputs.** lightning_risk and own_dry_thunder were blank on 100 % of the 15,881 population rows (filled on 100 % of fire
and dev control rows): both are read from x_v311c_merged.csv, which is keyed to the research rows only, and the parity
check missed it because the rows it rebuilt were research rows already in that file. So D.av, D.ax and D.ay compared
fires with full thunder inputs against controls with none, and are WITHDRAWN (files kept in v4/d_av_v1_nothunder/).
Fix: thunder inputs computed for the population rows with the same ml.v311c_trial.features (SPC outlook 100 %, station
reports 63.7 % vs 74.4 % on 2015+ dev rows), the scorer points lightning_risk/add_dry at a file holding both, and the
build now asserts coverage of all three thunder inputs on 2015+ rows (1.0 / 0.999 / 1.0 after the fix; parity still 496
rows, 102 columns, 0 mismatches). D.av, D.ax and D.ay re-run unchanged otherwise; the corrected numbers replace the
withdrawn ones. Lesson 34: a parity check on rows that already exist cannot catch a feature that is looked up by row
key; every new row set needs a per-column coverage check against the rows it is compared with.

**Corrected D.av / D.ax / D.ay (2026-12-10 09:03 PST, thunder inputs filled; otherwise unchanged).** Every verdict is
the same as the withdrawn run; numbers moved in the 4th decimal at most. D.av: Burning Index known at 06:00 pooled
PR-AUC 0.002378 vs 0.000064 (CI -0.0012..+0.0040), top-1 % 0.000375 vs 0.000051 (win): WIN by the top-rank rule;
2015-17 tie, 2018-20 win (top-rank), 2021-23 win, 2024-25 win; ERC, 100-h, 1000-h, Fosberg, Hot-Dry-Windy pooled
win. D.ax: 32 of 35 wins, Burning Index and Fosberg PR-AUC ties won by the top-rank rule, Red Flag top-1 % tie still
open (finish line 34 of 35). D.ay: at the warning's alarm share (1.49 %) FireScope 0.00049 vs 0.00067; large fires in
the alarm: warning only 199, FireScope only 95, both 192. Lesson 33 stands: the warning-only fires cluster on
dry-lightning outbreak days (37 on 2020-08-16..20). Next D.az: on those fires the thunder inputs ARE filled
(own_dry_thunder > 0 on 38 % of warning-only fires vs 22 % of fires both catch); find why the lightning part does not
lift them into the top 1.49 %.

**D.az diagnostic (2026-12-10 09:14 PST, no model change).** Lightning explains only part of the Red Flag gap. Of the
199 warning-only large fires, 35 % are lightning-caused (FPA "Natural"; fires both catch 19 %, FireScope-only 8 %);
on the August 2020 siege 49 %. Their thunder inputs stay low even where filled (median lightning_risk 0.06 on the siege
days, 0.021 elsewhere, own/SPC dry-thunder 0), while 39 % of research rows on those dates had an SPC thunder category
and 43 % prior station thunder: the inputs exist on the day but the lightning part does not lift these rows. FireScope
puts the warning-only fires at a median 0.59 of its alarm cut (siege 0.69): near misses, not blind spots. They are
less dry (median day-minimum RH 13 % vs 9 % for fires both catch). Red Flag as an input was already tried (D.t,
dev.33 discarded). Reading: dev.31 is trained mostly on case-crossover controls (which day at this place), and the
gap opens on the population question (which places today). Next (D.ba, pre-registered below).

**D.ba pre-registered (2026-12-10 09:14 PST, before any number).** dev.49 = dev.31 with the random-spot ("spatial")
training controls given the same total weight as all case-crossover controls together, inside the fit only (rows,
inputs and parts unchanged; no new data). Judged: (1) ml/v4_eval head_to_head vs dev.31 on the search folds, KEEP =
no loss + one win; (2) the seven systems on the search folds (ml/v4_systems); (3) the D.ax population-sample test
with the corrected rows. Adopted only if (1) keeps and (3) closes the Red Flag top-1 % gap without opening another.
AMENDED 09:14 PST, before any number: the "spatial" controls already train their own part (place part = fires vs
spatial + same_season; day part = fires vs same-place controls), so re-weighting them inside a part does not change the
balance between the two questions. dev.49 is instead dev.31 with the day part's weight v39.BETA 3.0 -> 2.0 (one value, no
search; dev.23 tried the other direction, 4.5, and lost). Judging (1)-(3) unchanged.

RESULT D.ba 09:48 PST: dev.49 DISCARD. (1) vs dev.31 on the search folds: AUROC 0.84631 tie, PR-AUC tie, top-1 % tie,
Brier and log loss WIN: keeps. (2) seven systems 33 of 35, but the Burning Index PR-AUC tie is no longer won by the
top-rank rule (bootstrap median FireScope - index -0.000133; dev.31 +0.000162; point 0.00100 vs 0.00130), so the
finish line on the search folds goes from all won to one open. (3) population sample: Red Flag top-1 % still a tie,
the gap narrowed from 0.00058 vs 0.00067 to 0.00065 vs 0.00067 (median -0.000081 -> -0.000023); 32 of 35, Burning
Index and Fosberg still won by the top-rank rule. Reading: weighting "which places today" more closes most of the
population-sample Red Flag gap but costs the within-place Burning Index ranking; the two tests pull the day weight in
opposite directions, so no single BETA wins both (and searching it would tune to the test). Lesson 35: the open item is
a trade-off between the two control designs, not a missing input; the next candidate must add separation on the
outbreak days themselves (D.az: lightning-caused near misses) rather than re-balance the parts.

**D.bb diagnostic (2026-12-10 10:27 PST, block 404 refit of dev.31, no model change).** The lightning part separates the
warning-only lightning fires (median 5.7e-5 vs 9e-6 on population rows, 6x) but tops out near 7.7e-5 (90th pct), while
the alarm cut is 3.8e-4: added as 1-(1-main)(1-light), it can never lift a row into the top 1.49 %. Their main score
(1.4e-4) is below the population rows FireScope does alarm (3.3e-4). Inputs: lightning_risk 0.375 vs 0.01 and
own_dry_thunder > 0 on 69 % vs 7 % of population rows; night_thunder_150 is low (the lightning comes that day).

**D.bc pre-registered (code committed 10:27 PST in c6e4767 before the run started; this text written 10:29 PST, while
fold 1 of 5 was running and before any score was printed): dev.50 = dev.31 + own_dry_thunder and lightning_risk in the
case-crossover day part, rising.** Untried (dev.17-19 boosted the lightning part; dev.25/26 put night thunder in the
day part). Judged as D.ba: (1) head_to_head vs dev.31 on the search folds, KEEP = no loss + one win; (2) seven systems
on the search folds, finish line must stay all won; (3) D.ax population sample must close the Red Flag top-1 % gap
without opening another.

PROCESS ERRORS (10:54 PST), both caught before a decision: (a) the first dev.50 search run (10:27) ran the dev.49 module (the
run script was copied from dev.49 and kept --candidate ml.v4_dev49): voided; (b) ml.v4_eval auto-saves a search "keep"
as best.npz, so dev.49 became the comparison baseline at 09:19 although D.ba discarded it; restored to dev.31 (the
dev.49 file kept as best_dev49_autokept_0919.npz). D.ba was judged against dev.31 (best was dev.31 when it ran). Rule
added: a run script is written fresh per candidate, never sed-copied; after any discard, check best.npz is the incumbent.

RESULT D.bc 10:54 PST: dev.50 DISCARD. (1) vs dev.31 on the search folds: AUROC 0.84552 tie, PR-AUC LOSS, top-1 %,
Brier, log loss tie. (2) seven systems 33 of 35, Burning Index PR-AUC tie no longer won by the top-rank rule.
(3) population sample: Red Flag top-1 % still a tie (0.00062 vs 0.00067, median -0.000056; dev.31 -0.000081), 32 of
35. Same-day dry thunder in the day part narrows the population gap a little and costs within-place ranking, the
same trade as dev.49 (lesson 35).

**D.bd diagnostic (2026-12-10 11:13 PST, no model change): the human-caused 65 % of the warning-only fires.** The 129
warning-only human-caused large fires look like ordinary warned tile-days, not like the fires both systems catch:
median wind 4.7 m/s (both-caught human 5.4, warned population rows 5.2), RTMA gust 10.7 (16.8; 12.2), day-minimum RH
12.1 % (8.6; 12.6), fm1000 8.0 (7.0; 8.7), road distance 407 m (199; 162). FireScope's own alarm admits windier,
higher population rows (wind 6.4, gust 14.1, elevation 1,034 m). No single input separates these fires from the warned
tile-days that did not burn: the warning's edge there is its area coverage on the day, not a signal FireScope lacks.
Reading: after dev.49 and dev.50 (lesson 35), the Red Flag top-1 % tie on the population sample is a trade-off with
the within-place Burning Index result, not a fixable blind spot with the current inputs. Held for the owner's call on
which test is the v4 finish line; no further candidate on this gap until then.

**D.be diagnostic (2026-12-10 12:13 PST, no model change): the 2015-17 06:00 Burning Index tie on the population
sample.** Rows 5,242, 305 large fires. The index's whole PR-AUC (0.00334 vs FireScope 0.00029) comes from one row: its
single highest value of the window (BI 121, 2017-12-06 south-mid, the December 2017 Santa Ana outbreak) is a large
fire; removing that one event drops the index's PR-AUC by 0.00328 of its 0.00334, and no other event moves it more
than 0.00001. FireScope's rank 1 is a fire-free population tile-day (2016-07-24 south-mid), its first fire is rank 2,
and 4 of its top 7 rows are large fires (the index: 1 of 8). Same mechanism as lesson 31 (one top-ranked row decides
PR-AUC at this fire rate); the window stays a tie and is reported as one, and the pooled result (top-rank rule) is
unaffected. No candidate: optimising for one row would be tuning to the test.

**D.bf pre-registered (2026-12-10 17:45 PST, owner "Can we beat this caveat?", before any fetch or score): remove the
D.aw Red Flag caveat.** D.aw counted pre-2015 Red Flag warnings by the in-effect rule because no publication times
had been fetched before 2015. Fetch IEM json/vtec_events.py publication times for the same 10 offices, 2006-2009 only
(40 requests, IEM gate; 2010-2014 stays locked and is not fetched), into rfw_pub/ exactly as D.aq. Then re-run, once,
the D.aw Red Flag scoring unchanged except for those files: ml.v4_morning (FS_RFW_PUB=1, dev.31 frozen, the same six
windows) as tag dev.31gefspub, and ml.v4_morning_pooled over 2006-09 GEFS + the four HRRR windows. Reported: matched
vs unmatched event checks for 2006-2009, the 2006-09 window and the 2006-2025 pool. The D.aw numbers stay published
until this result exists; whatever it says replaces the caveated claim. FireScope may lose the win: in 2015-2025 the
same fix turned a pooled win into a tie (D.aq).

**D.bf result (2026-12-10 17:58 PST, scored once): the caveat is removed and the win holds.** 40 office-year files
fetched (476 events, 100 % with a publication time; 81-89 % published before they took effect). 2006-2009 dev rows:
459 event checks matched a publication time, 113 unmatched (20 %, D.aq had 18 %: zones added to an event later, old
rule); large fires warned before 06:00 72 -> 77 of 581; 0 rows lost a warning. 2006-09 GEFS: Red Flag alarm share
2.0 -> 2.56 %, Red Flag 13.4 % vs FireScope 36.4 %, CI +14.8..+31.4, WIN (D.aw 12.5 vs 33.6). POOLED 2006-2025 by
publication time (2,009 large fires, 1,238 events): FireScope 27.7 % vs Red Flag 19.1 %, CI +4.7..+12.6, WIN (D.aw
26.7 vs 18.8 with the caveat). The HRRR windows reproduce D.aq exactly (2015-17 win, 2018-20 tie). Claim, no caveat:
at 06:00 over 2006-2025, FireScope's riskiest places held 27.7 % of large fires against 19.1 % for NWS Red Flag
Warnings published by then, at the warnings' own alarm share; 2015-2025 alone is a tie (D.aq).

**Owner decision 2026-12-10 ("Yes to all"):** the population-sample Red Flag top-1 % tie (D.ax) COUNTS toward the v4
finish line. Research on it resumes.

**D.bg pre-registered (2026-12-10 18:17 PST, before the input exists or any number): regional fire-weather extent in
the PLACE part.** D.bd: the warning's remaining edge is area coverage on fire-weather days, which FireScope has no
input for; lesson 35: re-balancing the day part trades against the within-place test. New input bi_p90_share_150 =
share of tiles within 150 km whose same-day gridMET Burning Index is at or above that tile's own 2000-2025 90th
percentile (unlabelled data only; scripts_local/region_bi_share.py). dev.51 = dev.31 + bi_p90_share_150 in the place
part only (fires vs random spots + same-season controls), rising; the day part is untouched, so same-day controls
are not affected (lesson 30). Nothing else changes. Judged as D.ba/D.bc: (1) head_to_head vs dev.31 on the search
folds, KEEP = no loss + one win; (2) seven systems on the search folds, finish line stays all won; (3) D.ax
population sample, must close the Red Flag top-1 % tie without opening another. Run script written fresh.

RESULT D.bg 19:13 PST: dev.51 DISCARD. (1) vs dev.31 on the search folds: AUROC 0.84658 tie, PR-AUC tie, top-1 % tie,
Brier skill LOSS (pred/obs 0.975), log loss tie. (2) seven systems 33 of 35, finish line still all won (Burning Index
PR-AUC median +0.000173, dev.31 +0.000162): the first candidate on this gap that does not cost the within-place
result. (3) population sample: Red Flag top-1 % still a tie, 0.000585 vs 0.000671 (median -0.000085; dev.31
-0.000081): unchanged. The regional extent input (sane: 87 % of tiles extreme on 2020-09-08, 0 % in January) does not
move the warning-only fires into FireScope's top 1 %. Four candidates on this gap (dev.49, dev.50, dev.51, plus the
D.t warning-as-input) have now failed to close it; lesson 36: neither re-balancing nor a same-day regional signal
changes the population top 1 %; the warned tile-days that burn are not separable with the inputs FireScope has.

**D.bh diagnostic (19:14 PST 2026-12-10, no model change): is the population Red Flag gap one cluster (as D.be)?** No.
At the warnings' own alarm share (D.ay preds), FireScope 0.000492 vs warnings 0.000671. Leaving out any one year
2015-2025 keeps FireScope behind (worst-case closest: 2017 out, 0.000471 vs 0.000657; 2020 out, 0.000313 vs 0.000454);
leaving out the 2020-08-15..22 siege (127 large fires) keeps it behind (0.000457 vs 0.000590). The gap is broad, about
27 % of the warnings' precision in every year: it is a real skill difference on this design, not a single-event tie.

**D.bi diagnostic (19:16 PST 2026-12-10, no model change): what fills FireScope's population top 1 % instead of fires.**
(a) Forecast lever rejected before any download: the free NWS forecast-grid archive (NDFD, AWS open data) starts
2020-04, and the full-day test already gives FireScope the OBSERVED wind and humidity, which a forecast cannot add to.
(The gap does exist on 2020-05..2025 alone: 0.000637 vs 0.000806.) (b) At equal alarm share, FireScope's top-1 %
non-fire rows have median humidity 25.5 and fm100 5.6 (drier air than the warnings' non-fire rows, 34.1 / 7.5) but
KBDI 286, against 476 on FireScope's top-1 % fire rows and 339 on warned non-fire rows; 48 of its 354 false alarms
fall in Jan-Mar (warnings: 10 of 502). FireScope over-ranks dry-air days whose fuels are not in drought.

**D.bj pre-registered (19:16 PST 2026-12-10, before scoring): dev.52 = dev.31 + dry_x_drought in the day part.**
dry_x_drought = clip((40 - humidity) / 40, 0, 1) x kbdi / 800: air drier than 40 % RH counts only in proportion to
deep drought. Day part only, rising; every other input and part unchanged. Chosen from D.bi (b), not from scores of
the input. Same three judgements as D.bg: (1) head_to_head vs dev.31 on the search folds, KEEP = no loss + one win;
(2) seven systems on the search folds, finish line all won; (3) D.ax population sample, must close the Red Flag top-1 %
tie without opening another. Run script written fresh.

RESULT D.bj 20:13 PST: dev.52 DISCARD. (1) vs dev.31: AUROC 0.84636 tie, PR-AUC tie, top-1 % tie, Brier skill LOSS
(pred/obs 0.972), log loss tie. (2) seven systems 33 of 35, finish line still all won. (3) population Red Flag top-1 %
still a tie, 0.000580 vs 0.000671 (median -0.0000925; dev.31 -0.000081): slightly worse. The explicit dry-air x
drought term does not remove the low-drought dry-air days from the top 1 %; the trees already see both inputs.
Lesson 37: an input that is a function of inputs the model already has does not change its top 1 % (dev.51 and dev.52
both moved calibration, pred/obs 0.975 / 0.972, and nothing else).

**D.bk pre-registered (20:16 PST 2026-12-10, before the input is built or scored): live fuel moisture (new information).**
California Red Flag criteria require critical fuels, judged partly from sampled live fuel moisture; FireScope has no
live-fuel input (other-risk-drivers.md #9) and D.bi found its false alarms on dry-air days without dry fuels. Source:
Globe-LFMC 2.0 (Yebra et al. 2024, Scientific Data 11:332; figshare 25413790, CC0, no login): 63,627 California
samples, 158-213 sites a year 2015-2022, ends 2023-01. Input lfmc_anom = mean over sites within 60 km of (latest
sample at each site-species in the 35 days BEFORE the day, never the day itself) minus that site-species' same-month
mean over all years (unlabelled climatology); blank where no site/sample. dev.53 = dev.31 + lfmc_anom in the day part,
falling (drier than normal = more risk). Judged as D.bj (search folds; seven systems; D.ax population). Because the
source ends 2023-01, 2023-2025 rows are blank: a KEEP would also need a live feed before it could ship (owner scope).

RESULT D.bk 20:52 PST: dev.53 DISCARD by the KEEP rule, but the best candidate yet on this gap. (1) vs dev.31 on the
search folds: AUROC WIN (0.84739 vs 0.84625), PR-AUC tie, top-1 % tie, Brier skill LOSS (pred/obs 0.970 vs 0.976),
log loss tie. (2) seven systems 33 of 35, finish line still all won. (3) population sample: Red Flag top-1 % still a
tie but narrowed most of any candidate, 0.000611 vs 0.000671 (median -0.0000623; dev.31 0.000585 / -0.000081), and
the Burning Index PR-AUC on the population sample becomes an outright WIN (median +0.00385; was a tie won only by the
top-rank rule): 33 of 35 outright there. Lesson 38: new information (field-sampled live fuel moisture) moves the
population top 1 % where derived inputs (lessons 36-37) did not; the warnings' edge is partly fuel state.

**D.bl pre-registered (20:53 PST 2026-12-10, before scoring): dev.54 = dev.53 + lfmc_level in the day part.** Fire
agencies call fuels critical from the ABSOLUTE live fuel moisture (e.g. chamise near 60 %), not from the departure
from normal that dev.53 used. lfmc_level = mean over sites within 60 km of the latest sample per site-species in the
35 days before the day (same window and sites as lfmc_anom), falling. Everything else as dev.53. Same three
judgements; a KEEP still needs a live feed before shipping (owner scope).

RESULT D.bl 21:14 PST: dev.54 DISCARD. (1) vs dev.31: AUROC win (0.84732), PR-AUC tie, top-1 % tie, Brier skill LOSS,
log loss LOSS (pred/obs 0.971). (2) seven systems 33 of 35, finish line all won. (3) population: Red Flag top-1 % tie,
0.000619 vs 0.000671 (median -0.0000586, a little closer than dev.53) but the Burning Index population PR-AUC falls
back to a tie (32 outright). The absolute level adds little over the anomaly and costs log loss: dev.53 stays the best
fuel-moisture form. Note: dev.31 maps its ranking onto the v3.7 probability distribution (BLEND_W 0.75) with fitted
level constants k / k_out, so there is no single calibration knob to "fix" the Brier loss after the fact.

**D.bm pre-registered (21:14 PST 2026-12-10, before scoring): dev.55 = dev.53 with lfmc_anom in the PLACE and day parts.**
Live fuel moisture differs between places on the same day (chaparral vs grass vs timber), which is what the place
part ranks (fires vs random spots and same-season controls). Same input as dev.53; only its parts change. Same three
judgements.

RESULT D.bm 21:30 PST: dev.55 DISCARD. (1) vs dev.31: AUROC win (0.84742), Brier skill LOSS (pred/obs 0.971), rest tie.
(2) seven systems 33 of 35, finish line all won. (3) population: Red Flag top-1 % tie 0.000596 vs 0.000671 (median
-0.0000777), further from the warnings than dev.53 (0.000611); Burning Index population PR-AUC a win (+0.00423).
Live fuel moisture helps as a DAY signal (dev.53); in the place part it dilutes the top 1 %.

**D.bn diagnostic + DATA FAULT (21:34 PST 2026-12-10).** A classifier on FireScope's inputs separates the 199
warning-only large fires from FireScope's 354 top-1 % false alarms at 5-fold AUROC 0.966, too high to be real. Cause:
grass_share and shrub_share (dev.31 fuel type, all three parts) are blank on 99.9 % of the 15,881 population rows in
every year (0 % blank on fire and every other control type): ml.v314 looks them up by (lat, lon, year) in
x_fuel_type_v2.csv, which was fetched for training rows only; the D.av build never fetched them (the same class of
fault as lesson 34, thunder inputs). Single-input AUROC 0.88 / 0.86 for the two blank columns confirms it. EVERY
population-sample result since D.av (D.av, D.ax, D.ay, D.az, D.bd, D.bh, D.bi and the population judgement of dev.49 to
dev.55) scored FireScope with its fuel-type inputs missing; the D.av 06:00 and dev search-fold results do not use
population rows and are unaffected. Fix: fetch fuel type for the population rows with the training definition
(scripts_local/fuel_type_fetch.py + fuel_evc_fetch.py, FUEL_ROWS=popctl_fuelrows.csv -> x_fuel_type_pc.csv /
x_fuel_evc_pc.csv), add them to the lookup, rebuild the population rows, assert coverage, re-score D.ax for dev.31
and dev.53. Lesson 39: before any population-sample judgement, assert every model input's blank rate on population rows
matches the fire rows (not only the inputs named in the last fault).
Correction (22:51): run_dav_v2.sh also scores the D.av 06:00 tests (D.as / D.at) on the population rows, so those were
affected too, not only the full-day ones.

**RESULT D.bo, the corrected population re-score (22:51 PST 2026-12-10).** Fuel type fetched for the population rows
(13,419 location-years; NLCD epoch <= year + LANDFIRE EVC, 1 km; EVC in 300-point batches after 1,500-point Earth
Engine requests stalled, scripts_local/fuel_evc_fetch_small.py). Checks: 0 % blank; population means (grass 0.143,
shrub 0.351) match the random-spot controls (0.141 / 0.341); the 10 population keys also in the training file match it
exactly; dev-row parity 496 rows x 102 columns, no mismatch. Old outputs kept in v4/d_av_v2_nofuel/. dev.31 unchanged:
- **D.ax full day, 2015-2025, 20,898 rows, 1,543 large fires: 34 of 35 outright; Fosberg PR-AUC tie won by the
  top-rank rule; still not won: none.** NWS Red Flag top-1 % now a WIN: 0.000820 vs 0.000671 (bootstrap median
  +0.000137; was a tie 0.000581, median -0.000081). Burning Index PR-AUC now an outright win (+0.00286).
- D.ay at the warnings' own alarm share (1.49 %, wider than 1 %): FireScope 0.000654 vs warnings 0.000671 (was 0.000492):
  nearly level, still a hair behind on this diagnostic (not a finish-line measure). Warning-only large fires 168,
  FireScope-only 159, both 223 (was 199 / 95 / 192).
- 06:00 (D.as / D.at): verdicts unchanged (BI pooled win by the top-rank rule; 2015-17 tie; 2018-20 top-rank win;
  2021-23 and 2024-25 wins; all five indices win), with FireScope's top-1 % precision higher in every window
  (pooled 0.000704; 2018-20 0.000473 -> 0.000842; 2024-25 0.000242 -> 0.000489).
The population Red Flag "gap" (D.ax / D.ay / D.az / D.bd / D.bh / D.bi) and the population judgements of dev.49-dev.55
were measured with FireScope's fuel-type inputs missing; lessons 35-38 stand only for the search-fold parts of those
tests. The population-sample finish line is now met by the incumbent dev.31.

**D.bp pre-registered (22:53 PST 2026-12-10, before scoring): one-by-one removal test of v4.0's four new inputs** (the
README's open item). v4.0 (dev.31) is live since 2026-12-06; this closes its open list. For each of night_thunder
(50 km), night_thunder_150, grass_share, shrub_share: rm_<input> = dev.31 with that input blanked in with_night, which
both fitting and prediction pass through, so it leaves every part it enters (lightning part, growth part, outbreak
level band for night_thunder_150; place/day/growth for the fuel shares); nothing else changes. Each is scored with
ml.v4_eval vs dev.31 on the search folds, ml.v4_systems, and D.ax on the (corrected) population sample. Reading: the
input EARNS ITS PLACE if removing it loses at least one measure vs dev.31 on the search folds, or loses a finish-line
item (seven systems or population). If removal loses nothing and wins something, the input is flagged as not earning
its place; dropping it from the live model is the owner's call. best.npz is restored to dev.31 after each run.
Amendment (23:13, before any thunder result existed): blanking night_thunder / night_thunder_150 crashed the lightning
part's fit (an all-blank column); for those two the input is also taken out of the lightning and growth input lists
(blanking still switches off the outbreak band). The two runs are repeated after the fix.

RESULT D.bp grass_share (23:13): removing it LOSES AUROC (0.84419 vs 0.84625), Brier skill and log loss; seven systems
unchanged (33 of 35, finish line all won). grass_share earns its place.

RESULT D.bp complete (23:46 PST 2026-12-10): **all four of v4.0's new inputs earn their place.** Removing each loses at
least one measure vs dev.31 on the search folds (seven systems stay 33 of 35 with the finish line won in every case):
- grass_share: AUROC 0.84419, Brier, log loss LOSS. Population: Red Flag top-1 % still a win (0.000856).
- shrub_share: AUROC 0.83845, Brier, log loss LOSS. Population: Red Flag top-1 % falls to a TIE (0.000748).
- night_thunder (50 km): AUROC 0.84580 LOSS (rest tie). Population: Red Flag top-1 % still a win (0.000822).
- night_thunder_150: AUROC 0.84248, PR-AUC, Brier, log loss LOSS (pred/obs 0.957). Population: Red Flag top-1 % falls
  to a TIE (0.000770) and only 32 of 35 outright.
best.npz confirmed dev.31 after the runs. The README's "removal test" open item is closed.

**D.bq pre-registered (2026-12-11 18:05 PST, owner "prove to me that our system can't beat it", before any number below
is computed): is the 06:00 large-fire Burning Index PR-AUC verdict (D.aw/D.as pooled 2001-2025: FireScope 0.000837 vs
previous-day index 0.001538, CI -0.0022..+0.0012, tie with the index's point higher) a property of the index's skill or
of a handful of sampled rows?** Diagnostic only, dev.31 frozen, same 34,835 rows and scores as D.as (`d_as_dev.31gefs`).
Official indices stay out of the model (gate 3), so "add the index as an input" is not an available fix.
Measures, all on those rows:
1. Paradox check (already computed in D.as, restated): the same index on the same day (strictly more information) scores
   PR-AUC 0.000338; real ranking skill does not fall when information is added.
2. Bootstrap: in the same 1,000 event-clustered draws as D.as (seed 0), the share in which FireScope's PR-AUC is higher.
3. Fragility: the smallest number of rows, removed from both rankings at once (greedy by effect on the gap), that makes
   FireScope's point estimate higher; and the dates, tiles, row type (fire, case-crossover control, spatial control) and
   weights of those rows.
4. The rows above each system's leading fires: date, tile, row type, weight, and whether the control is the same place
   as a fire.
Decision rule: if 3 or fewer of the 34,835 rows (<= 0.01 %) reverse the point estimate AND the bootstrap share is
between 0.2 and 0.8, the point verdict is declared set by sampling (not decidable at this sample size); no model change
is made for it (lesson 31), and the claim rests on the denser population test (D.av, won). Otherwise the index's lead is
treated as real skill and a new pre-registered candidate is required.

**D.bq result (2026-12-11 18:20 PST; `scripts_local/d_bq_proof.py`, `v4/d_bq.json`).** Parity with D.as first: same
34,835 rows, PR-AUC FireScope 0.000837 vs previous-day index 0.001538. (1) The same index on the same day scores 0.000338.
(2) FireScope's PR-AUC is higher in 36.3 % of the 1,000 bootstrap draws (90 % CI of the gap -0.0022..+0.0012). (3)
Removing ONE row of 34,835 reverses the point estimate: FireScope 0.001606 vs the index 0.001538. The row is a
case-crossover control, tile 34.3,-119.1 (Santa Paula) on 2019-10-24, an extreme Santa Ana day; the same tile burned on
2019-10-31. Its weight is 1.357, about 2,200 times a fire row's 0.0006. (4) FireScope ranks it 3rd, after two fires; the
index's first heavy control (2004-09-04, tile 39.1,-123.1) is 7th, after six fires. Under these weights the verdict is the
number of fires ranked before the first heavy control, and the gap between the two systems is that one Santa Ana day.
**Decision (pre-registered rule): the point verdict is set by sampling, not decidable at this sample size.** No model
change is made for it (lesson 31). The claim rests on the denser population test (D.av, won by the top-rank rule).
Lesson 40: when a weighted PR-AUC verdict reverses after removing one row, report it as undecided, and settle it with a
denser sample, not with a model change.

**D.br pre-registered (2026-12-11 19:45 PST, owner "we need to win fully across", before any row exists): the random place-day test
extended to 2001-2009, then every comparison pooled over 2001-2025.** Why: D.bq showed the large-fire 06:00 Burning Index
verdict turns on one case-crossover row; the denser population design (D.av) is the fair version of that comparison but
covers 2015-2025 only. Design, unchanged from D.av except the years: 13,100 random FireScope tile-days (the same density as
D.av, about 4 per day), uniform over the 4,142 tiles and every date 2001-01-01 to 2009-12-31, `backfill_matched population`
with its fixed seed 7, test-only (never trained on); built with every D.av fix (thunder inputs, fuel type, blank-rate check
vs the fire rows, parity rebuild). 06:00 forecasts: GEFSv12 reforecast 00Z, the same cache builder and correction as D.aw.
The locked audit block (block 402, fire years 2010-2014) is not touched: no population row is dated after 2009 and its fires
stay out, as in every 06:00 window. dev.31 frozen, out of fold as in D.av. Scored once:
1. 06:00 vs the Burning Index (D.as scorer) and ERC, 100 h, 1000 h, Fosberg, Hot-Dry-Windy (D.at scorer), each as known at
   06:00 (previous day), on windows 2001-05 and 2006-09 GEFS, pooled with the four D.av windows (rows reused unchanged).
2. Full day vs the seven official systems (D.ax scorer, years widened to 2001-2025) on the same pooled population rows.
Verdicts: the usual win / tie / loss with the top-rank rule; any win by that rule or any tie also gets the D.bq fragility
check, and if 3 or fewer rows reverse it, it is reported as undecided. Results stand whatever they show: no second seed, no
model change, no re-run; any loss or undecided item is a new open item. The original case-crossover result (D.as/D.aw) is
kept and published beside it.

**D.br result (2026-12-12 05:45 PST, scored once as pre-registered).** 12,801 random 2001-2009 tile-days kept of 13,100 (2.3 %
rejected by the standard quality gate), pooled with D.av: 37,222 rows / 2,410 large fires at 06:00, 38,906 / 2,508 full day.
Build parity 496 rows x 102 columns, 0 mismatches; forecasts for every row. Blank-rate gap: station gust (gust_event)
blank on 15.7 % more population rows than fires (stations within 25 km; random tiles sit farther away).
- 06:00 vs ERC, 100 h, 1000 h, Fosberg, Hot-Dry-Windy (previous day): outright WIN on every pooled PR-AUC (CI above 0).
- 06:00 vs Burning Index: PR-AUC 0.001502 vs 0.000065 (CI -0.000292..0.00259, FS higher in 90.6 % of draws), top 1 %
  precision win: top-rank-rule win, but the fragility check flips the point after 3 rows -> UNDECIDED.
- Full day vs the seven systems: 34 of 35 measures won outright; Fosberg PR-AUC 0.00205 vs 0.000157 tie, top-rank-rule
  win, fragility flips it after 2 rows -> UNDECIDED.
Why (measured on the full-day rows): one population control weighs 2,148 fires (weighted prevalence 4e-5), so weighted
PR-AUC is set mainly by how many fires a system ranks above its first sampled control. FireScope ranks 2 fires there,
every official system 0; above FireScope's top 1 % of fires sit 5 controls (systems 65-814). A 2-vs-0 count flips when
those rows are removed, and more controls cannot raise the count. Lesson 41: at real-rate weighting PR-AUC is a top-of-
ranking count; a sample cannot settle a 2-vs-0 lead. What settles it is a model whose ranking holds more fires above its
first false alarm, on the same frozen rows (next: diagnose FireScope's top-ranked controls).

**D.br diagnosis (2026-12-12 05:45 PST, descriptive, same frozen rows).** Negatives in the full-day test are 28,671 fire-free days
(weight 1.35) and 7,727 small fires (weight 0.034, 55 large fires each). FireScope ranks 17 large fires above its first
fire-free day (rank 20); Fosberg 5; ERC, BI, 100 h, 1000 h, Hot-Dry-Windy 0 (Red Flag ties are not rankable). The only
negatives above FireScope's top large fires are 2 small fires on the most extreme days (2019-10-31, 173 acres; 2017-10-09,
150 acres); the Fosberg flip turns on one of them. So both undecided items rest on which ignitions on extreme days stayed small.

**D.bs pre-registered (2026-12-12 05:45 PST, before scoring): is fire size predictable within a day?** On the D.br full-day rows, for
every (date, region) group with at least one large and one small fire, every (large, small) pair: the share where the score
ranks the large fire higher (pair-AUC; 0.5 = coin flip), for FireScope and each of the seven systems, with a
1,000-draw bootstrap over groups (seed 0). Reading, fixed now: if FireScope's within-day pair-AUC 90 % CI includes 0.5, the
size of a fire that starts on a given day is not predictable from the information any of these systems use, and the
undecided PR-AUC items rest on that unpredictable part (evidence that no model on these inputs can settle them). If it is
above 0.5, size is partly predictable and a model targeting it is the next candidate. No model change before this scores.

**D.bs result (2026-12-12 05:46 PST, scored once): size is partly predictable within a day, and only FireScope does it.** 606
(date, region) groups, 1,028 large and 1,134 small fires, 4,071 pairs. Within-day pair-AUC: FireScope 0.717 (90 % CI
0.673-0.741); Red Flag 0.578 (0.525-0.604); ERC 0.515, 1000 h 0.506, 100 h 0.494, BI 0.487, HDW 0.484, Fosberg 0.473 (all
CIs include 0.5). So the official indices carry no within-day size signal; FireScope does, and by the pre-registered reading
a candidate that separates large from small ignitions on extreme days better is the next step (plan before any build).

**D.bs diagnosis (2026-12-12 06:14 PST, descriptive).** Within-day large-vs-small pair-AUC of single inputs (606 groups): greener than
normal vegetation 0.65 (veg_anom), slope 0.64, distance to road 0.64, NDVI anomaly 0.63-0.65, tree stress 0.62, grass share
0.61, distance to power line 0.60; built-up / population 0.39-0.41 (small fires sit in built areas); wind 0.43-0.45. Remote,
steep, fuel-rich ignitions grow: an initial-attack-and-fuel signal FireScope has as inputs but is not trained on directly.

**D.bt pre-registered (2026-12-12 06:14 PST, before any build): dev.32 = dev.31 x a size head.** Size head: the same gradient-boosting
family and inputs as dev.31, trained ONLY on fire rows to separate large from small fires, out of fold by the same 5-year
blocks (audit block 402 and 2026 untouched). dev.32 score = dev.31 score x (q / mean q)^a, q = size-head probability, a fit
on training folds only by maximising within-day pair-AUC (grid 0, 0.25, ..., 2). No other change; dev.31 stays live.
Scored once on the frozen D.br rows with the unchanged scorers (D.as / D.at / D.ax) and the D.bs and fragility checks.
KEEP only if all hold: (1) every outright win in D.br still a win; (2) BI 06:00 and Fosberg full-day PR-AUC verdicts survive
the fragility check (more than 3 rows needed to flip); (3) within-day pair-AUC higher than 0.717. Otherwise dev.32 is
recorded as a failure with its numbers, and the open items stay undecided.

**DEFECT in the first D.bt run (found 2026-12-12 06:24 PST, before any verdict was scored; stopped).** The exponent was chosen by
comparing dev.31's IN-SAMPLE scores on the training fires (within-day pair-AUC 0.92-0.95) with the size head's held-out
scores, so a = 0 won in all six windows and dev.32 equalled dev.31: the test could not answer its question. Fix: dev.31 is
refitted with each training block left out too, so both sides of the exponent choice are held out. Re-run unchanged
otherwise (same rows, scorers and keep rule). Lesson 42: when tuning a blend, every component must be scored out of fold.
Second fix (2026-12-12 06:36 PST, still before any verdict): held-out dev.31 by 5-year block is impossible inside these windows (with
the test and audit blocks out, one more block leaves dev.31's grouped calibration a single group: no fold fitted). The
exponent's inner folds are therefore 3 DATE folds of the training rows (a fire and its same-day controls together); every
inner fit keeps all its year blocks. Outer test rows unchanged.

**D.bt result (2026-12-12 07:17 PST, scored once on the frozen D.br rows): dev.32 KEPT (all three pre-registered conditions met).**
Exponent per window (inner date folds, held-out within-day pair-AUC): 1.0, 1.0, 2.0, 2.0, 1.25, 1.25.
- 06:00 pooled vs Burning Index: PR-AUC 0.001814 vs 0.000065, 90 % CI 0.000113..0.005995 (above 0): outright WIN (was a
  top-rank-rule win with CI across 0); FireScope higher in 96.3 % of draws; fragility: 4 rows to flip (rule: more than 3),
  so it STANDS, by one row. Top 1 % precision 0.000527 vs 0.000036 (dev.31 had 0.000666).
- 06:00 pooled vs ERC, 100 h, 1000 h, Fosberg, Hot-Dry-Windy: outright wins (as dev.31).
- Full day vs the seven systems: 35 of 35 outright (dev.31: 34 + 1 top-rank). Fosberg PR-AUC 0.009981 vs 0.000157; fragility:
  still 0.006362 vs 0.002055 after the search limit of 10 rows removed, STANDS.
- Within-day large-vs-small pair-AUC 0.729 (90 % CI 0.692-0.751), dev.31 0.717.
Not yet done: the locked audit block (2008-2014) has not been scored with dev.32; dev.31 stays live.

**Audit of dev.32 pre-registered (2026-12-12 07:19 PST, owner approved "yes run the locked audit on dev.32").** Identical procedure to
audit.dev31 (2026-12-05): `ml.v4_eval --audit --tag audit.dev32 --candidate ml.research.v4_dev32` (fit on every
non-audit block, score block 402 once), then `ml.research.v4_systems --tag audit.dev32 --audit` (seven systems, five
measures, each system calibrated on the search blocks). Run once, never re-run. Reading fixed now: dev.32 passes the audit
if it wins all 35 measures (dev.31: 35 of 35); any tie or loss is recorded as dev.32's audit result and stands.

**Audit of dev.32 result (2026-12-12 07:23 PST, run once): PASSED, 35 of 35** vs ERC, BI, 100 h, 1000 h, Fosberg, Hot-Dry-Windy and Red
Flag on block 402 (2008-2014), every measure a win. Against dev.31 on the same block: AUROC 0.880 vs 0.869 (win), Brier and
log loss (real rate 0.000504 vs 0.000518) wins, PR-AUC and top 1 % precision ties. Predicted/observed at the real rate 0.67
(dev.31 1.25): dev.32 under-predicts the level by a third; ranking and both probability scores are still better.

### D.bu dev.32 on the three items still open for dev.31 (pre-registered 2026-12-12 07:28 PST, before any number)
Owner: "We still have to beat all official systems, prove to me that our system can't beat it". dev.32 was scored on the
population rows (D.bt) and the audit block only. The open items in the README are on the fire-vs-matched-control rows:
1. Search folds vs the seven systems (`ml.v4_eval --tag dev.32` then `ml.research.v4_systems --tag dev.32`); dev.31: 33/35,
   BI and Fosberg PR-AUC ties (won only by the top-rank rule).
2. 06:00 vs Burning Index known then (t-1), six windows pooled (`ml.research.v4_morning --tag dev.32gefspub` with
   FS_RFW_PUB=1, then `d_as_bi_morning.py`, `d_at_morning.py`); dev.31: PR-AUC tie, index's estimate higher.
3. 06:00 vs NWS Red Flag at equal alarm budget (`ml.research.v4_morning_pooled`, same five windows as D.bf); dev.31: pooled
   2006-2025 win, 2015-2025 tie.
Same commands, rows, scorers and rules as dev.31's runs. Run once each. Verdict per item: win, top-rank-rule win, tie or
loss as the scorers print it; any tie is then followed by the D.bq fragility search and a power check (what PR-AUC gap
the bootstrap could detect at these counts) before anything is called impossible.

**D.bu result (2026-12-12 07:56 PST).** (1) Search folds: dev.32 AUROC 0.8608 (dev.31 0.846), PR-AUC 0.00313 vs dev.31 0.00142, but
Brier skill NEGATIVE (-0.000257; dev.31 +0.000122): vs the seven systems 28/35 (dev.31 35/35 with the top-rank rule);
BI and Fosberg PR-AUC still ties won by the top-rank rule; 5 new Brier skill ties (ERC, BI, Fosberg, HDW, Red Flag).
(2) 06:00 vs BI known then: PR-AUC 0.001301 vs 0.001538 (dev.31 0.000837), CI -0.001506..0.001436, tie, index estimate still
higher; top 1 % 0.000558 vs 0.000117 (win). ERC, 100 h, 1000 h, Fosberg, HDW: wins. (3) Red Flag at equal alarm budget,
2006-2025 pooled: 28.0 % vs 19.0 %, CI +5.5..+12.0 points, win. Cause of (1): (q / mean q)^a with a up to 2 stretches the
top of the scale; one level constant fixes only the mean, so top-ranked fire-free rows get probabilities far too high.

### D.bv dev.33 = dev.32 with a monotone calibration (pre-registered 2026-12-12 07:56 PST, before any number)
`ml/research/v4_dev33.py`: sigmoid(c0 + c1 log raw) fitted on out-of-fold raw scores of every training row (same 3 date
folds, real-rate weights), replacing the single constant. Monotone, so parity check first: every ranking measure on the
search folds must equal dev.32's (AUROC 0.8608); otherwise the run is invalid. KEEP if: search folds vs the seven systems
35/35 with the top-rank rule, and the population full-day test (d_ax) stays 35/35. Same commands as D.bu / D.bt. The
locked audit block is NOT re-scored without the owner's decision (it is a second look at block 402).

### D.bw Why the 06:00 Burning Index PR-AUC tie stays open (2026-12-12 08:00 PST; D.bq fragility pre-registered, the rest post hoc diagnostics)
Rows: dev.32's 06:00 scores (dev.33 ranks identically), 34,835 rows, 2,393 large fires, 1,549 fire events
(`scripts_local/d_bq_proof.py`, `d_bw_proof.py`, `d_bw_starts.py`; v4/d_bu_fragility_bi.json, d_bw_proof.json, d_bw_starts.json).
- Fragility (pre-registered): FS 0.001301 vs BI 0.001538, FS higher in 43.6 % of draws; removing ONE row (2018-11-12,
  39.8,-121.4, Camp Fire) flips it to 0.001302 vs 0.001298. Verdict: undecided.
- The index's PR-AUC is its top 6 rows: Camp Fire 2018-11-09 and 11-12, North Complex 2020-09-09 (x4). FireScope ranks them
  28, 2,879, 7, 152, 271, 233. The 11-09 and 11-12 rows are FIRMS detections of the Camp Fire (started 11-08, FPA FOD row)
  still burning; on 11-12 wind was 4.4 (11-08: 6.4).
- The index cannot be told from itself: previous-day BI 0.001538 vs same-day BI 0.000338, CI -0.000333..0.002836.
- FireScope's first top-ranked fire-free row (2019-10-24, 34.3,-119.1, rank 5) is more extreme than 98.9 % of all large-fire
  days on minimum humidity (5.8 %), 98.9 % on wind, 96.7 % on 100 h fuel moisture, 97 % on Hot-Dry-Windy (15.9, vs 9.3
  on the fire day a week later at the same tile). No weather and fuel model can rank it safe.
- Split by row kind (diagnostic, not a verdict): ignition rows (FPA FOD, 934 fires) FS PR-AUC 0.000608 vs BI 0.000037, AUROC
  0.737 vs 0.571; satellite detections of burning fires (FIRMS, 1,459) FS 0.001633 vs BI 0.002670, AUROC 0.890 vs 0.640.
  The index's PR-AUC edge is persistence on fires already burning, which is also why yesterday's index beats today's.
- Power: the test CAN detect a real win. Lifting 1 % of large fires (24) above every fire-free row gives FS 0.0113, CI
  +0.0058..+0.0145. A win therefore needs about 24 large fires ranked above every fire-free row; FireScope has 4, the index 6
  (two fires). Each further fire costs ranking above physically more extreme fire-free days (above), so it means guessing
  ignition, which no input measures.

### D.bx Gate-free ceiling at 06:00 (pre-registered 2026-12-12 08:07 PST, before any number; owner asked whether more physics gates help)
`ml/research/v4_ceiling.py` = dev.32 with every monotone physics constraint off; leakage gate kept (no bench_, rfw, firms_,
frp, ta_ inputs). Scored once with the D.bu 06:00 commands (`v4_morning` FS_RFW_PUB=1, six windows, then
`d_as_bi_morning.py`). Reading fixed now: if the ceiling's pooled 06:00 PR-AUC vs BI (t-1) is still a tie or below, the
physics gates are not what keeps the tie open (the information is not in the allowed inputs); if it wins, the gates cost
the win and the next step is finding which constraint. Diagnostic only, never a ship candidate (it breaks gate 2).

**D.bx result (2026-12-12 09:09 PST).** Gate-free ceiling at 06:00 vs BI (t-1): PR-AUC 0.002155 vs 0.001538, CI -0.001165..0.00326,
FS higher in 82.3 % of draws, top 1 % 0.00056 vs 0.000117: scorer verdict "win (top-rank rule)". Fragility (D.bq rule):
3 rows flip it (2023-12-10 34.3,-119.1; 2020-08-18 40.1,-122.7; 2020-08-17 39.6,-122.6 -> 0.001306 vs 0.00154): UNDECIDED.
Large fires above the first fire-free row: 7 (dev.32: 4; index: 6); that fire-free row is again 2019-10-24 34.3,-119.1
(rank 8). Reading: the physics constraints cost some of the point estimate, but removing every one of them still does not
give a decided win; the item stays decided by 3 or fewer rows with or without gates.

**D.bv result (2026-12-12 09:09 PST): INVALID as pre-registered.** Parity failed: search-fold AUROC 0.85834 vs dev.32 0.8608. The premise
was wrong: each outer fold fits its own calibration curve, so pooling five monotone maps reorders rows across folds (dev.32's
per-fold constant does too, less). Numbers kept for the record: PR-AUC 0.004709 (outright wins vs ERC, BI, Fosberg), Brier
skill still negative (-0.000298), systems 30/35 (5 Brier skill ties). The population half did not run (a script edit of
mine deleted its opening line). Lesson 43: a per-fold monotone map is not rank-preserving across pooled folds.

### D.by dev.34 = dev.33 with inner folds by YEAR (pre-registered 2026-12-12 09:09 PST, before any number)
Diagnosis of the Brier loss in dev.32/33: the 3 inner folds were by date, so a multi-day fire (Camp Fire 2018-11-08/09/12)
sat in several folds; the "held-out" scores had seen the same fire, so the exponent and the calibration were fitted on
over-sharp scores. dev.34 folds by year (a fire's days stay together; crc32(year) % 3). KEEP if: search folds vs the seven
systems 35/35 with the top-rank rule AND the population full-day test (d_ax) 35/35. Same commands as D.bu / D.bt.

**D.by result (2026-12-12 09:36 PST): DISCARD as pre-registered.** Search folds AUROC 0.85307; vs the seven systems 28/35: Brier skill
-0.000729 (loss vs BI, Fosberg, HDW; tie vs ERC, Red Flag); PR-AUC vs BI and Fosberg ties won by the top-rank rule.
Population full day (d_ax): 35/35 outright. The year-fold diagnosis did not fix the Brier verdict.

### D.bz The finish-line scorer judges probability at the flat average rate (pre-registered 2026-12-12 09:36 PST, before re-scoring)
Found while breaking the D.by Brier loss down by block: under the evaluator's own weights (ml.v4_eval summary, per-year real
rate, lesson 27) dev.34's held-out Brier skill is HIGHER than dev.31's in 4 of 5 blocks and overall (0.000392 vs 0.000200;
dev.32 0.000276). `ml/research/v4_systems.py` (and scripts_local/d_ax_systems.py) still weight at ONE flat average rate,
the rule lesson 27 replaced. Fix: switch FS_PER_YEAR=1 (years= passed to real_rate_weights), output systems_<tag>_py.json;
the default is unchanged and must reproduce dev.31's recorded systems_dev.31.json exactly (regression check). Re-score
from saved scores (no refit): dev.31, dev.32, dev.33, dev.34. Every result is reported under BOTH rates. The per-year
verdict is what lesson 27 already requires; because this was found after seeing dev.32-34 lose under the flat rate,
switching the finish line to it is put to the owner and not assumed. Ranking measures do not change (weights only touch
Brier and log loss).

**D.bz result (2026-12-12 09:39 PST).** Regression: default (flat) scorer re-run on dev.31 gives identical FireScope values and verdicts
(two systems' calibrated Brier moved in the 4th digit, e.g. -6.438e-05 -> -6.435e-05, from the reference calibration fit).
Per-year rate (lesson 27), search folds vs the seven systems, Brier skill FS / verdict:
dev.31 0.000200, 33/35, finish line all won | dev.32 0.000276, 33/35, all won | dev.33 0.000188, 31/35 (4 Brier ties) |
dev.34 0.000391, 33/35, all won. (Flat rate, as recorded: dev.31 all won; dev.32 28/35; dev.33 30/35; dev.34 28/35.)
The D.bu/D.bv/D.by Brier "regressions" exist only under the flat rate lesson 27 retired. Lesson 44: every scorer must apply
the same probability rule; the finish-line scorer had kept the pre-lesson-27 rate since it was written.

### D.ca dev.34 on the 06:00 tests (pre-registered 2026-12-12 09:39 PST): same commands as D.bu items 2 and 3, tag dev.34gefspub, once.
First run crashed on its third window (a year fold left one 5-year block; dev.31's grouped calibration cannot fit),
fixed by skipping such a fold (5bd9e82; search and population results unaffected: no fold failed there), rerun once.
**Result (2026-12-12 10:08 PST).** Red Flag at equal alarm budget, 2006-2025 pooled: 27.0 % vs 19.1 %, CI +5.0..+11.3 points, WIN.
ERC, 100 h, 1000 h, Fosberg, HDW: outright wins. Burning Index (t-1): PR-AUC 0.002089 vs 0.001538, CI -0.001397..0.003873,
FS higher in 73.6 % of draws, top 1 % 0.000725 vs 0.000117 (win): scorer verdict "win (top-rank rule)". Fragility: 2 rows
(2021-07-03 41.4,-122.3 and 2023-12-10 34.3,-119.1, both large fires) flip it to 0.001358 vs 0.001539: UNDECIDED.
Across dev.31 (index ahead, 1 row), dev.32 (index ahead, 1 row), the gate-free ceiling (FS ahead, 3 rows) and dev.34 (FS
ahead, 2 rows) the sign of this comparison is set by 1-3 rows: the measure cannot separate these models from the index on
these rows, whichever way its point estimate falls.

### D.cb dev.34 on the random place-day 06:00 test (run once, 2026-12-12 10:44 PST; same commands as D.bt)
Exponent per window 2.0, 1.75, 0.75, 0.5, 2.0, 2.0 (2001-05 and 2018-20 used 2 of 3 year folds). Pooled 06:00, 37,222 rows,
2,410 large fires: vs Burning Index (t-1) PR-AUC 0.003361 vs 0.000065, CI +0.000865..+0.008912, top 1 % 0.000732 vs
0.000036: WIN; FS higher in 98.8 % of draws; fragility 5 rows (rule: more than 3): STANDS. ERC, 100 h, 1000 h, Fosberg, HDW:
outright wins (CIs above 0).

**dev.34 scoreboard (2026-12-12).** Search folds vs seven systems: all won at the per-year rate (lesson 27; 28/35 at the flat
rate, owner decision pending). Population full day: 35/35 outright. Population 06:00: all six indices outright, BI stands
(5 rows). Fire rows 06:00: Red Flag win, five indices win, BI top-rank-rule win UNDECIDED (2 rows; D.ca/D.bw: undecidable on
these rows for every model tried). Locked audit: not scored for dev.34 (a further look at block 402; owner decision).

### D.cc dev.34 population full day at the per-year rate (2026-12-12 13:20 PST; scripts_local/d_ax_systems.py FS_PER_YEAR=1, lesson 44)
35/35 outright, identical verdicts to the flat rate (D.by). The per-year rule changes no population verdict for dev.34.

### D.x IEM blocked us; one gate and NOAA/NWS fallbacks (2026-12-06, 11:30-12:45 PST)
What happened: on 12-06 four of our jobs hit IEM at once (station-history fills for OR/NV, the daily station steps, a
full-year Nevada refresh test, California's refresh); IEM answered "429 Too Many Requests" 15 times between 09:33 and
09:53, every script retried after 20 s, and from ~11:30 IEM's campus network dropped all our TCP/UDP (ping still
answered; other campus hosts dropped too; cloud-hosted Iowa State sites fine). Most likely a block of our IP; unconfirmed.
Lesson: a 429 means stop for the day, never retry; one request at a time per source; small windows only.
Fixes: (1) ml/iem_gate.py, loaded for every local Python process (venv .pth file; Render and GitHub runners do not load
it): one IEM request at a time across processes, >= 5 s apart, <= 2,000 a day, a 429/403 or 3 connection failures in a
row stop all IEM requests until 09:00 Pacific next day, every request logged. Tested with a fake connection (no
request sent). Stopped by hand until 2026-12-07 09:00 (owner: leave IEM alone, try tomorrow).
(2) Station weather fallback: NOAA GHCN-hourly (ml/ghcnh.py; same METARs, ~4 days behind; the old ISD service stopped
2025-08). 198 of 211 active CA/OR/NV stations match by ICAO. Versus stored IEM days, 20 stations, Nov 1-28: >= 98.9 %
of 448 day-values within tolerance on every field (mean |diff| temperature 0.013 C, gust 0.05 m/s, min RH 0.26);
NOAA's copy can miss hours (SFO 11-09: 20 vs 45 reports) so only days with >= 23 of 24 hours are kept (81 % of days),
the rest left for IEM. Nevada copy test: 96 station-days re-added, 0 duplicates, |diff| <= 0.05.
(3) Red Flag fallback: NWS API alerts (keeps ~6 days), VTEC start/end per zone in IEM's record shape so IEM's records
replace them later; test covers new/extend/cancel. (4) Weekly ingest: new Red Flag tiles are skipped while IEM is
stopped (bench_rfw blank, benchmark only). (5) Daily job: station steps now run after the History push.

### D.w Weekly ingest gate, per state (2026-12-06, owner decision 11:00 PST)
The weekly data-health gate rejected Oregon's first week (20 real pairs, 2025-11-16..29). Replay of 60 real past weeks
per state, each judged against the other years (range failures only, blanks there are stored-history gaps):
| Rule | real weeks rejected OR / NV / CA | injected faults caught (humidity /100, temp in K, wind x3.6, blank, stuck 0) |
|---|---|---|
| same month, 0.5-99.5 % (old) | 72 % / 68 % / 73 % | all |
| own state, whole year, 0.1-99.9 %, bench_* skipped | 8 % / 0 % / 28 % | all |
Cause: ~65 inputs each checked, any one failing rejects the week; and OR/NV history is built from fire-season fires, so
it holds no wet-season weather. Humidity sources were added to the cross-source "real weather" rule (all four agreed on
97 % RH); alone that hid a x100 fault in a wet week, so humidity also has hard 0-100 bounds. Adopted for all three states
(scripts_local/ingest_health.py; replay scripts_local/gate_backtest.py). Result: Oregon week PASS, its 5 injected faults
caught; California's saved 40 rows pass under both rules. Known limit: a source returning the wrong season (a date bug)
is no longer caught by the season comparison; a slow 10 % drift is caught by neither rule.

### D.u State data mix-up, found and fixed 2026-12-06 08:20-08:30 PST
What happened: the West pilot's Oregon (44) and Nevada (29) ASOS station files were written into California's
thunder_night/ (12-05 15:27) and thunder_daily/ (12-05 18:16-18:33). Overnight thunder within 150 km of a California
tile then counted OR/NV stations. Found because neither dev.25 nor dev.31 reproduced its stored 06:00 scores
(max relative difference 1.53 and 1.27); with a California-only station folder both reproduce EXACTLY (difference 0.0).
Built on the mixed data: the one-time audit (12-05 22:14), the shipped artifact (fit 22:30) and the live overnight
station list (180 stations: 118 CA, 39 OR, 23 NV). Not affected: every search result and the 06:00 Red Flag test
(scored 11:30-12:34, before the mix); daytime thunder inputs (baked into cache_dev.pkl on 12-02; live list CA-only).
Fix (owner 2026-12-06: "make each data for each state separately"): one folder per state. thunder_daily/ and
thunder_night/ hold California only (161 each); OR/NV moved (not deleted) to thunder_{daily,night}_{or,nv}/. The fetch
scripts take OUT and fetch one state's list per run (they used to add California's list to every run).
Re-run on California-only data: audit.dev31ca AUROC 0.8698 (mixed run 0.8687), tie with the mixed run on all five
measures, 35 of 35 vs the seven systems. Artifact refit (k 0.916 -> 0.924, outbreak-night constant 1.257 -> 1.424);
live station list 118 California stations.
Still open: West pilot runs west.1-3 (all discarded) used the mixed folders; they are void until rebuilt with
each state's own stations.

Addendum 2026-12-06 11:13 PST: the West pilot's peak-gust file (west/x_gust.csv) had been filled from a combined
CA+OR+NV station file; 22 of 3,538 West gust values (20 NV, 2 OR rows) came from California stations. Rebuilt per state
(each row only its own state's stations): those 22 are now blank (no own-state station within 25 km / 300 m), every
other value identical. The combined file is retired by rename (stations/asos_daily_ca_or_nv_MIXED_retired_1206.csv; no
code reads it); the old gust file is west/x_gust_mixed_1205.csv. west/merged_west.csv still holds the 22 old values; it
is rebuilt from x_gust.csv only if the West pilot is reopened (22 of 27,224 rows; the weekly gate's OR/NV history).

### D.v Fresh 06:00 window 2018-20, PRE-REGISTERED 2026-12-06 08:17 PST (before any 2018-20 morning number)
Why: the 06:00 Red Flag test is a tie because it is small (423 large fires, 2021-25) and its windows were looked at 10
times (lesson 23). JMA day-ahead forecasts for 2018-20 were downloaded 2026-11-30 (D23) but never scored by any
candidate; 683 of 764 large fires already have a forecast, the last 383 cell-days are fetched on the paid key first.
Window: 2018-20 rows outside the audit block, JMA day-ahead (as 2021-23: no gusts, wind speed stands in, the same
forecast_correction_jma.json), Red Flag issued before 06:00 (rfw_prior), FireScope at Red Flag's own alarm share,
event-clustered bootstrap, ml/v4_morning unchanged. Out of fold: each window's 5-year blocks are held out of training.
Primary: the SHIPPED dev.31 (ml/v4_dev31, frozen), verdict on 2018-20 alone and pooled with 2021-23 + 2024-25 HRRR
(ml/v4_morning_pooled). Win only if the lower 90 % bound is above 0.
Secondary (comparison, cannot change what ships on its own): dev.25, rebuilt from dev.31's file and accepted only if it
reproduces its stored 2021-23 morning scores exactly.
No tuning on 2018-20: whatever it shows is recorded as the result.
RESULT 2026-12-06 08:34 PST (California-only station thunder; morning_dev.31m1820 / dev.25m1820):
| Window | large fires | Red Flag before 06:00 | dev.31 (shipped) | dev.25 |
| 2018-20 (fresh) | 762 | 23.9 % | 20.6 %, CI -8.8 to +2.2, tie | 20.5 %, CI -9.0 to +2.1, tie |
| pooled 2018-20 + 2021-23 + 2024-25 HRRR | 1,186 | 17.4 % | 15.9 %, CI -4.8 to +1.8, tie | 17.4 %, CI -4.0 to +3.2, tie |
Verdict: TIE, and the fresh window leans to Red Flag. dev.25's 2021-25 morning edge (13.5 % vs 9.3 %) does not hold on
fresh years (lesson 23: windows looked at 10 times). In 2018-20 even FireScope's END-OF-DAY score catches 22.6 %, below
Red Flag's 23.9 %: the day-ahead forecast is not the bottleneck; the top of the ranking is. Each of the three windows
alone is also a tie for both models. More historical weather alone will not turn this into a win.

### D.z One-time audit, 2026-12-05 22:25 PST (owner chose: audit dev.31 now; shadow-score Red Flag at 06:00)
dev.31 trained on every search block, scored once on block 402 (2008-2014): AUROC 0.8687, predicted/observed 1.248.
Against the seven official systems (each calibrated on the search blocks): **35 of 35 won**, every measure, including
Burning Index and Fosberg PR-AUC (ties on the search folds). The Red Flag row is the all-day warning record; the
06:00 equal-alarm-budget test needs day-ahead forecast archives (2021+), so it is decided by prospective shadow scoring.
Open: the 25 % over-prediction in 2008-2014 (search folds ~0.98). Result: results/v4_audit_dev31_systems.json.

### D.y 06:00 vs NWS Red Flag, 2026-12-05 (owner: the equal-alarm-budget test stays the criterion)
Pooled evaluator ml/v4_morning_pooled.py (2021-23 + 2024-25 HRRR, each window at its own Red Flag alarm share,
event-clustered bootstrap), pre-registered before the first pooled number. Large fires caught at Red Flag's budget:

| Candidate | 2021-23 | 2024-25 HRRR | Pooled | Pooled 90 % CI (FS - RF) | Verdict |
|---|---|---|---|---|---|
| Red Flag | 7.72 % | 13.04 % | 9.27 % | | |
| dev.11 | 3.51 % | 13.04 % | 6.29 % | [-0.078, +0.016] | tie |
| dev.22 | 3.51 % | 13.04 % | 6.29 % | [-0.079, +0.014] | tie |
| dev.23 | 3.51 % | 12.32 % | 6.08 % | [-0.077, +0.010] | tie |
| dev.24 | 3.86 % | 13.77 % | 6.75 % | [-0.077, +0.017] | tie |
| dev.25 | 11.93 % | 17.39 % | 13.53 % | [+0.003, +0.077] | WIN (search) |

Findings: (1) the whole 2021-23 deficit of dev.11-24 was one dry-lightning outbreak (2023-08-15; without it RF 9 = FS 9
catches); (2) FireScope already out-ranked Red Flag on full-ranking measures (within-day 0.75 vs 0.53, day-level
0.85 vs 0.54), but the criterion is the equal budget; (3) HRRR day-ahead forecasts exist only from 2024 (no 2021-23 HRRR);
(4) dev.25 still wins without 2023-08-15 (2021-23 FS 7.06 % vs RF 3.35 %; 2024-25 catches spread over 20 days).
Caveat: five looks at these windows in one day (dev.22-25) make this a search result (lesson 23); it counts only after
the audit block and the fresh 2026 window confirm it. Results: results/morning_pooled_dev.*.json.

Update 2026-12-05 evening: dev.25/27 win Red Flag but lose Burning Index PR-AUC (raw regional thunder in the case-crossover lifts wet-thunder non-fire rows); dev.28-31 instead give outbreak nights their own fitted level constant and win all six official systems, with Red Flag at 06:00 a tie ahead on the point (dev.31: 10.02 % vs 9.27 %). The 06:00 windows have now been looked at 10 times; no more tuning on them. The audit block (2008-2014) has no day-ahead forecasts, so it can confirm the six systems but not the 06:00 Red Flag test.

### D.x Diagnosis 2026-12-03: what Burning Index and Fosberg catch that v4.0 (dev.11) misses
Search folds (audit block excluded), 2,508 large-start fires. Of Burning Index's top-5 % fires (233), 45 are ranked below
FireScope's 80th percentile; Fosberg 49 of 217; ERC 26 of 257 (results: v4/miss_diag_dev11.json).
The missed fires are ordinary summer days, not extreme-weather days: July to September (vs September to October for
fires both rank top), humidity anomaly +1.3 (vs -11.9), offshore-wind event 1.1 (vs 4.5), gusts 10.8 (vs 16.4),
overnight humidity recovery 59 % (vs 35 %), lower elevation, more people nearby.
Reading: the official indices score absolute fuel readiness (cured fine fuels, seasonal dryness), which is high every
California summer afternoon; FireScope's case-crossover day part scores what is unusual for a place, so a normal hot
summer day with a human ignition ranks low. Missing signal: seasonal fuel readiness (herbaceous curing, absolute
fine-dead-fuel dryness). Next: per-part decomposition (ml/v4_parts_diag.py) to confirm which part ranks these low.
Per-part decomposition (ml/v4_parts_diag.py, dev.11, search folds): for the 45 Burning Index top-5 % fires FireScope
ranks low, median part percentiles are place 0.40, day 0.67, growth 0.67, v3.7 part 0.63 (vs 0.79 / 0.99 / 0.98 / 0.97
for the 116 fires both rank top). Every part is lukewarm and the place part is lowest: lower, populated foothill spots
on ordinary summer days. Decision: the backfilled curing signal (F5) is tried first in the day and growth parts.
F5 curing (2026-12-03): backfilled MODIS Terra + Aqua EVI 2000-2026 for all 40,215 training locations; curing = position of
current EVI in its past-365-day range (composites count only from period end + 14 d). Gates: Terra-Aqua agreement 0.657,
redundancy R^2 0.31 linear / 0.62 trees (both pass). Screen: alone it does not separate fire days (AUROC vs same-place
days 0.42; Jul-Aug large fires read LOW curing because forest and shrub are near their green peak in summer); curing x
grass share no better than grass share. Trial dev.14 (day + growth parts) is the deciding test.
Fine dead fuel moisture (NFDRS 1-h, Simard EMC from RTMA and ERA5 afternoon temperature + minimum humidity; sources agree
0.884): FAILS redundancy, R^2 0.979 linear / 0.991 trees vs existing inputs; ranks fire days like rh_min_event (0.685 vs
0.691). FireScope already carries this information. Not trialled.
Power analysis (2026-12-03, dev.11, search folds, event-clustered paired bootstrap, 400 draws): PR-AUC differences vs
Burning Index (0.001364 vs 0.001297, diff CI90 [-0.00165, 0.00263]) and Fosberg (0.001364 vs 0.000188, CI90 [-0.00187,
0.00342]) are ties because the PR-AUC estimate is dominated by a few top-ranked rows at the real tile-day rate. With
1,641 independent large-fire events (every confirmed California large start in the record), resolving the gap at this
size would need about 31,300 (BI, 19x) and 19,100 (Fosberg, 12x) events. Top 20 ranked rows: FireScope 16 fires, BI 10,
Fosberg 8, ERC 0. Conclusion: these two ties cannot be resolved by more data or by model tuning on this record; the
open finish-line items that tuning can still move are Red Flag at 06:00 and the final audit-block and prospective checks.

### Lesson 29 (2026-12-03): browser tests must not drive the live API at scale
A local History render test forwarded its data calls to the live API and opened ~16 History years in an hour; the API
was OOM-killed at 2 GiB (Render event 2026-12-04 05:48:30Z, back in 10 s). Root cause in code: services/cache._mem never
evicted and served entries kept parsed JSON. Fixes: capped cache (512 MB, bytes only for served entries), at most two
uncached perimeter computes at a time. Rule: browser tests that load many records use recorded fixtures, never the
live API (same principle as mocking Open-Meteo).

### audit.dev34 pre-registration (2026-12-13 14:30 PST, owner approved)
One-time look at locked block 402 (2008-2014) with dev.34 (`ml.research.v4_dev34`), trained on all search blocks.
Pass rule, fixed before scoring: no loss on any of the 35 metric-system cells vs the seven official systems at the
per-year real fire rate (lesson 27, `FS_PER_YEAR=1`, now the finish-line rule by owner decision 2026-12-13); the flat-rate
result is reported alongside. The 06:00 fire-row Burning Index item stays "undecided" (fragility 2 rows, D.cc), by owner decision.

### audit.dev34 result (2026-12-13 15:00 PST): PASSED
Locked block 402 (2008-2014), dev.34 trained on all search blocks: AUROC 0.8809, log loss 0.000502, pred/obs 0.842.
- vs the seven official systems: 35/35 at the per-year rate and 35/35 at the flat rate. Pre-registered pass rule met.
- vs live dev.31 (audit.dev31ca): AUROC, Brier skill, log loss win; PR-AUC, top 1% tie. No loss.
- vs dev.32 (audit.dev32): Brier skill LOSS (0.000258 vs 0.000435), the rest tie. dev.32 vs dev.34 is a split: dev.34 has the
  better Brier on the search folds (0.000391 vs 0.000276, D.cb), dev.32 on the audit block. Calibration pred/obs: dev.34 0.84, dev.32 0.67.
Block 402 has now been looked at three times (dev.31, dev.32, dev.34); it is no longer an untouched holdout for choosing between them.

### dev.34 goes live (2026-12-13 17:15 PST, owner)
dev.34 refit on all 45,982 development rows (ml/v4_dev34.py, production copy of the research module; artifact
ml/models/v4_dev34.pkl): exponent 1.25, all 3 year folds used, calibration slope 1.075. Percentile climatology from its own
out-of-fold runs (runs_dev.34 + runs_audit.dev34). On 2,000 development rows its ranking correlates 0.92 with dev.31 and its mean
is 1.31x dev.31's (dev.31 under-predicted: audit pred/obs 0.67 for dev.32-family, dev.34 0.84). dev.31 kept as the rollback.

### D.w2 Weekly ingest gate: every input cross-checked (2026-12-16, owner decision)
Owner: accept out-of-range values that other weather sources confirm, for all inputs. The 12-14 run rejected all three
states' winter week (2026-11-30..12-07) on wind, gusts, solar radiation, temperature normals and RH minimums, which had no
partner source, and on station-gust blanks (2 Nevada rows, 100 % blank vs a 90 % history). Changes
(scripts_local/ingest_health.py; the replay now imports that gate, so the two cannot drift apart):
1. Partner groups for every input with an independent source: temperature, wind, gust, RH minimum, VPD, rain, offshore
   (RTMA/ERA5/MERRA-2 and station), fuel moisture, soil, RH and temperature normals, Terra/Aqua NDVI. Solar radiation is
   checked against top-of-atmosphere sunshine computed from date and latitude (FAO-56 eq. 21): measured must be 2-85 % of it.
2. A partner confirms only on the same rows: it must sit in the outer quarter of its own history on the same side, the
   reading must stay within 2.5x of the history range (signed inputs: half a range past it), and the two sources' difference
   must match their usual difference within 3 interquartile ranges. A unit fault moves one source only, so it breaks this.
3. Extra blanks fail only when unlikely by chance (one-sided binomial p < 0.01 against history + 5 points); the values
   that are present still get the range check (a first draft skipped it and missed 2 injected faults; fixed before use).
Replay, 60 real past weeks per state (NV 22), whole-year rule:
| | real weeks rejected, old -> new | injected faults caught, new (10 kinds) |
|---|---|---|
| CA | 17/60 (28 %) -> 8/60 (13 %) | all, except wind in knots 48/52 |
| OR | 6/60 (10 %) -> 1/60 (2 %) | all 59/59 each |
| NV | 0/22 -> 0/22 | all 22/22 each |
New faults added to the replay: knots, RTMA wind and gust in km/h, solar x10, ERA5 temperature in K. The 4 knots misses are
calm weeks where x1.94 stays inside history; no range rule (old or new) sees them. Kept weeks re-gated: CA 11-23 and 11-30,
NV 11-23 and 11-30, OR 11-22 and 11-23 PASS (CA +56 rows, NV +4 rows to live_rows; OR rows were already in). Still FAIL:
OR 11-30 (Aqua NDVI -0.5 to -0.67 on 4 rows, Terra near normal, so not confirmed) and CA 11-17, the first test run, whose
power-line inputs are 100 % blank. Its 40 rows were appended under the 12-01 gate and are still in live_rows_2026.csv
(not removed; flagged for whoever reads live_rows). Known limit unchanged: a slow 10 % drift is caught by no rule.

### D.reg34 — regional and seasonal diagnostic, registered 2026-12-21 before scoring

Use only the saved dev.34 out-of-fold search predictions, excluding block 402 and 2026. No fit or selection.
Compare against all seven raw references on identical finite rows per pair, with the existing search design
weights. Report weighted AUROC and average precision by six gates.region_of regions, four meteorological
seasons and the top decile of finite gust_event across search rows. Show missingness, sample counts and
positive counts. Withhold comparisons below 200 matched rows or either class absent. Estimate descriptive
90% intervals for AUROC differences by resampling calendar dates together within each comparison (300 draws,
seed 34). These exploratory slices overlap. No multiplicity adjustment or change to the official pass rule.

**D.reg34 results (2026-12-21).** The first inventory found five populated regions. The revised output includes
the sixth as empty. The 38,142 development search rows reproduce AUROC 0.85307. All 70 available paired AUROC
point differences favor FireScope. 69 date-bootstrap intervals exclude zero. North-low vs Hot-Dry-Windy is
uncertain (0.741 vs 0.705, difference interval −0.019 to +0.109). Average precision is higher in 67/70.
It trails Burning Index in north-high and south-mid and Fosberg in south-mid. South-high was held out and
has no estimate. The upper gust decile starts at 13.807 m/s among observed rows, with 13,004 missing gusts.
These are retrospective diagnostics, not independent wins.

### D.west34 — frozen geographic transfer diagnostic registered 2026-12-21 before scoring

Apply the frozen CA dev.34 artifact to pre-2026 West development inputs with state-specific thunder and corrected
station gusts. Exclude exact CA development place-day matches (coordinates rounded to four decimals).
Split by existing West state_of convention. Use the same paired AUROC and average precision protocol as D.reg34
including CA design weights as a common convention, not a local prevalence estimate. No retraining, calibration,
production use or official pass claim. Report each reference's missing rows. The pilot excludes some terrain,
uses FPA controls and lacks equivalent tree mortality coverage. It cannot validate statewide deployment.

**D.west34 results (2026-12-21).** All three source shards finished (27,254 data rows). The corrected per-state
gust table changed 20 station values on 27,224 merged rows, affecting 11 final gust inputs. No exact place-day
overlap with CA development rows. The frozen artifact scored 15,970 Oregon and 10,983 Nevada pilot rows through
2024. Higher AUROC in 14/14 comparisons, all 90% date-bootstrap difference intervals above zero. Average
precision higher in 13/14, trailing Fosberg in Oregon (0.003006 vs 0.004158). For the four complete references,
FireScope AUROC was 0.797 Oregon and 0.753 Nevada. ERC and BI each lacked 12,139 Oregon and 7,924 Nevada
rows. Red Flag lacked 3,681 and 2,843 respectively. These are historical ranking diagnostics on a selected
sample. They do not establish probability calibration, forecast-time reliability or statewide performance.

### D.reg34a — first-ranked errors, registered 2026-12-22 before scoring

On the four D.reg34 and D.west34 slices where FireScope had lower average precision, reproduce the
original weighted estimates. Compare the top ten rows, then remove each of the union of both top tens'
calendar dates in turn from both systems. Report sign reversals and dates with the largest change.
Also compare precision at the existing weighted 1% threshold. Break top-ten diagnostic ties in stable
input order. This is a sensitivity check selected after seeing the results, with no model changes.

**D.reg34a result (2026-12-22).** All four average precision deficits reproduced. Removing one date
reversed the northern high-elevation Burning Index comparison in 2/9 trials (largest change Sep 9, 2020)
and Oregon Fosberg in 1/10 (Sep 8, 2020). Neither southern mid-elevation deficit reversed (0/16 against BI,
0/13 against Fosberg). Of the first ten southern rows FireScope ranked three large starts, three smaller
fires and four controls, versus six large starts for BI and eight for Fosberg. On the broader weighted top
1%, FireScope precision was higher in all four comparisons. Southern mid-elevation precision at that budget
was 0.000802 vs 0.000166 for BI and 0.000247 for Fosberg. The weakness is concentrated at the head of the
ranking. This exploratory result does not justify a threshold change or identify a causal feature.
