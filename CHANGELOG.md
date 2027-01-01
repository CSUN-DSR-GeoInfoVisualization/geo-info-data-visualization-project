# Changelog

All notable changes to FireScope are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). The [Git workflow](docs/GIT_WORKFLOW.md) tracks application versions separately from model releases.

## App 4.1 — in development

### app-v4.1.0-dev.5 — 2027-01-01

- Preserve the exact v4 scoring inputs for future builds. Record the model that served each tile, including fallback tiles. Compute v4 coverage from its own inputs.
- Add an offline replay check for probability, percentile, display score and label. D.replay161 found no score changes on two simulated builds. Older logs retain their original precision.

### app-v4.1.0-dev.4 — 2027-01-01

- Keep unfinished fire dates queued when a fire or its prior-year control runs out of time.
- Save validated pairs from partial retries in both training files. Keep the two-date limit, stop on the first incomplete retry and deduplicate later arrivals.
- Print separate nonblank counts for EVI and vegetation anomaly in the grid workflow log. Warning rules remain unchanged.
- Document the D.canopy160 vegetation comparison and the grid replay discrepancy. The live model and quality thresholds are unchanged.

### app-v4.1.0-dev.3 — 2027-01-01

- Let the background lightning reader handle startup downloads. The map retries while coverage is unknown and distinguishes partial coverage from an observed empty window.
- Respect operations cache lifetimes in the browser, including responses marked `no-store`.
- Record the outcome of idle operations refreshes. The digest counts confirmed refreshes and pending reads separately while retaining every warning.

### app-v4.1.0-dev.2 — 2026-12-31

- Recheck confirmed empty live vegetation pixels after 24 hours so earlier Terra-only checks cannot block newly available Aqua observations for a full composite cycle. Timeouts leave the previous check time intact. Training windows and model weights are unchanged.

### app-v4.1.0-dev.1 — 2026-12-31

- Added [research results and next tests](docs/research/app-4.1.md) through D.spatial158. The live model remains v4.0.
- Kept extreme readings in drift calculations and restored the executable pre-commit scanner.
- Added the Render commit to API health and expiration information to the operations source catalog.
- Limited cache reuse after restarts and bounded browser and CDN reuse of cached operations data.
- Added a cross-file observation check to scheduled ingest. Retain failed dates and retry a second queued date only after a successful first recovery.

## Model 4.0 — 2026-12-06

- Released the [v4.0 grid](README.md#risk-model) with overnight station thunder, outbreak timing and fuel type. The previous model remains available for fallback.

## [3.18] — 2026-12-02 (promoted by the gate ratchet after an independent audit; [`v3.18-stable`](https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v3.18-stable))

- v3.17 x 0.882: one constant fitted on development years so predictions match the observed fire rate.
  Rankings and map tiers are identical to v3.17 (same percentile; only the "1 in N" figure changes).
- Why (AUDIT-1, after the Codex audit): the probability rule introduced earlier today judged Brier and log
  loss on fires + random spots, rows carrying a weighted fire rate 9.2x the real tile-day rate, so it
  rewarded over-prediction. Probability is now judged with those rows reweighted to the real rate.
- Re-judged under the corrected rule: v3.15 vs v3.10 and v3.16 vs v3.15 would have failed (2026 probability
  losses; the lightning part predicts too high, v3.15 at 1.35x the real rate); v3.17 vs v3.16 passes; the
  live v3.17 lost 2026 Brier/log loss to v3.10. v3.18 vs v3.10: 20-year AUROC, Brier and log loss win,
  2026 no loss (the window's fifth look). 34/35 vs the seven systems under the corrected rule.

## [3.17] — 2026-12-02 (promoted by the gate ratchet; [`v3.17-stable`](https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v3.17-stable))

- v3.16 plus two dry-thunderstorm inputs in the lightning part: the NOAA SPC Day-1 fire-weather outlook's
  dry-thunderstorm level (isolated / scattered; categories exist from 2014, blank before) and our own
  signal, the SPC thunderstorm-outlook level times the day's lowest-humidity dryness. 27 inputs.
- Why: 10 of Red Flag's 19 extra 6 AM catches in 2021-23 came on one dry-lightning day (2023-08-15).
- Judged against the live v3.16 on the same rows: 20 years (2014+) PR-AUC win, rest tie; 2026 window Brier
  and log loss win on both tests, ranking ties; no loss; gates 1-9 pass. The pair itself is not yet proven
  on ranking (AUROC +0.0001, CI spans 0); most of its effect comes from our own signal.
- 6 AM Red Flag re-score (F3): 2021-23 loss -> tie (3.5 % vs 7.7 %), 2024-25 tie (14.0 % vs 11.7 %).
- Live: the dry-thunder reader matches the backfill 180/180; a day with no qualifying outlook area counts
  as 0, as in training.
- Independent audit (Codex): no leakage, comparisons aligned, ranking gains hold. Caveats: the
  probability rule (fires vs random spots) rewards over-prediction, so the probability wins of v3.15-v3.17
  are tentative; the 2026 window was used for four candidates, so it is exploratory. Promotions paused
  until probability is checked against real daily fire rates (lesson 26).
- Fix: the About tab crashed for every visitor from about 11:10 to 12:25 PST (a model-card rewrite dropped
  its badge and tone); restored, and a missing tone now falls back instead of crashing.

## [3.16] — 2026-12-02 (promoted by the gate ratchet; [`v3.16-stable`](https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v3.16-stable))

- v3.15 minus the heat family (air temperature, temperature vs normal, VPD) in the case-crossover half;
  the lightning part and the v3.7 half are unchanged. 25 inputs.
- Why: family-level weights (each family removed together, Bonferroni over 8 families) found heat
  over-fitted (-0.0075 AUROC overall, -0.0095 which-day); fuel moisture, vegetation, terrain, fire history
  and lightning earn their weight.
- Judged against the live v3.15 on the same rows: 20 years out of fold AUROC + log loss win, rest tie;
  2026 locked window ties plus PR-AUC win with day controls; no loss; gates 1-9 pass.
- Fix: saving a zone override required air temperature as a slider; the legacy fields now fill from the
  zone's live values.

## [3.15] — 2026-12-02 (promoted by the gate ratchet; [`v3.15-stable`](https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v3.15-stable))

- v3.10 plus a separate lightning part, P = 1 - (1 - P_v3.10)(1 - P_lightning); the lightning part is trained
  only on large lightning-caused starts. New input: lightning risk today (NOAA SPC Day-1 outlook issued
  before 14:00 UTC + airport-station thunder in the 3 prior days, calibrated to GOES GLM), 28 inputs.
- Judged under the new rules: probability accuracy on fires vs random spots, fresh 2026 locked window.
  20 years out of fold: beat v3.10 (AUROC 0.825 vs 0.815, PR-AUC, Brier, log loss), 34/35 vs the 7 systems.
  2026: ranking ties v3.10, Brier and log loss win, gates 1-9 pass. Live lightning inputs match training
  exactly (180/180 values on 5 days of 2026).
- Fix: the grid scorer loaded the v3.9 artifact directly instead of the one the live switch names, so some
  grid builds since 2026-12-01 may have scored with v3.9 under the v3.10 label; the status endpoint now
  reports which artifact scored each grid.
- About page: input verdict "Over-fitted, under review" (with the multiple-testing caveat) replaces the
  stale "being fixed in v3.10"; what-if gains a Lightning group.

## [3.14] — 2026-12-02 (never promoted; [research release](https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v3.14))

- First candidate under the forward plan: probability judged on fires vs random spots, a fresh 2026 locked
  window, one shared Platt calibration. Won development out of fold (34/35 vs systems, beat v3.10) but lost
  2026 Brier and log loss: the Platt step, fitted on a fire-enriched subset, inflated probabilities ~10x.

## [3.13] — 2026-12-02 (never promoted; [research release](https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v3.13))

- Lightning part built with the case-crossover recipe (place half + day half vs same-place other days).
- Lost to v3.10 out of fold and on the locked test, failed the Red Flag own-rate gate: the lightning part
  came out ~8x too large (one linear recalibration cannot undo a fire-enriched day sample).

## [3.12] — 2026-12-02 (never promoted; [research release](https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v3.12))

- Lightning as its own model part: P = 1 - (1 - P_v3.10)(1 - P_lightning), the lightning part trained only
  on large lightning-caused starts with inputs known by 06:00.
- Beat v3.10 over 20 years out of fold (AUROC, PR-AUC, Brier, log loss) and won locked ranking with day
  controls, but lost locked Brier and log loss with day controls; v3.12b (dev-only recalibration) and
  v3.12c (dev-only shrink) did not change that. Drift ruled out.

## [3.11] — 2026-12-02 (never promoted; [research release](https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v3.11))

- Four attempts to add lightning as one more input, all failed: same-day lightning leaked the future at
  06:00 scoring (lesson 21) and live radar did not match the archive (lesson 22); morning-known lightning
  risk and dry lightning lost all-rows AUROC because lightning starts ~8 % of fires.
- Lightning continues as its own model part (v3.12).

## [3.10c] — 2026-12-02 (rejected v3.10 candidates; [research release](https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v3.10c))

- v3.10a (locked AUROC loss, selection on scoring folds), v3.10b2 (locked AUROC loss + Red Flag own-rate
  gate) and v3.10c (10-hour fuel moisture, 95 % redundant with humidity and temperature). v3.10 itself
  passed and is live.

## [3.10] — 2026-12-01 (promoted by the gate ratchet; live 21:28 PST, [`v3.10-stable`](https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v3.10-stable))

### Model
- **v3.9 without the nearest-road input (27 inputs).** v3.9's own weight study (out-of-fold AUROC lost when each input is
  removed, 20 years) found nearest road the most over-fitted input (−0.0048 overall, −0.007 which-day); the likely cause is
  that fire records cluster near roads, where people report them.
- **Evidence:** 20 years out of fold vs v3.9: AUROC and log loss **win**, no loss; vs the seven systems 34 of 35. Locked test
  vs the shipped v3.9: no loss (with day controls AUROC 0.728 vs 0.722, Brier and log loss win); gates 1–9 pass.
- **Red Flag Warnings:** at their own alarm rate (2.4 % of tile-days) v3.10 is now narrowly ahead: capture 10.67 % vs 10.46 %,
  CSI 0.000205 vs 0.000202 (v3.9 trailed, 10.0 % vs 10.5 %). The morning-time comparison is still open.
- **Rejected on the way:** v3.10a (drop all five over-fitted inputs: picked and scored on the same folds, lost locked AUROC,
  lesson 20) and v3.10b2 (drop the humidity twins: locked AUROC loss). Both candidates of the final round were fixed before
  any result. v3.9 stays on the server as the rollback.

## [3.9] — 2026-12-01 (promoted by the gate ratchet; live 17:51 PST, [`v3.9-stable`](https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v3.9-stable))

The interface changes below are already live on firescope.dev; they are documented under v3.9 and the
v3.9 model ships with them when it passes the gate ratchet.

### Model
- **Case-crossover design:** separate models for which places burn, which day at a place, and whether a
  start grows past 1,000 acres.
- **Four new inputs, each from two sources:** years since the place last burned (CAL FIRE + NIFC
  perimeters), overnight humidity recovery (gridMET + ERA5-Land in training; RTMA + Open-Meteo live), last
  winter's rain vs normal (gridMET + PRISM), stressed or dying trees (USFS LCMS + USFS aerial survey). 28 inputs.
- **Probability level:** v3.9's ranking mapped to v3.7's probability level and averaged 50/50 with v3.7
  (weights fixed in advance), which removed v3.9's over-prediction in low-fire years.
- **Calibration keeps the ranking** (ties broken by the raw score), fixing a scoring artifact that had made
  the Burning Index look ahead on PR-AUC.
- **Results:** 20 years of fires the model never trained on, AUROC 0.812, **34 of 35 wins** against the
  seven official systems; locked test (2024–25 + a held-out region): gates 1–9 pass, no loss to v3.7.
- **Not yet:** raw PR-AUC vs the Burning Index (tie); Red Flag Warnings at their own alarm rate on 2024–25
  (10.0 % vs 10.5 %); morning-time Red Flag 2021–23 (re-score with lightning in progress). v3.9 was shaped
  after two looks at the locked test, so the 20-year out-of-fold result is the primary evidence.
- **Promotion:** shadow-scored on the 2026-12-01 grid first (4,142/4,142 tiles); gate 12 on the first live
  build: every county, ZIP, tract and neighborhood scored. v3.7 stays as rollback and half of the blend.
- Rejected after testing: coastal sea temperature, April 1 snowpack, dew point, ENSO/PDO, holidays.
  Full record: [docs/research/v3.6-v3.7-findings.md](docs/research/v3.6-v3.7-findings.md).

### Risk Map operations view (2026-12-01)
- Live layers for firefighters: satellite heat detections (clustered, "new outside known fires" list),
  GOES-18 lightning (last hour), wind and gust particle flow, spread outlook, live weather stations, NWS
  Red Flag Warnings / Fire Weather Watches, smoke, fire stations and air bases, power outages and PSPS,
  transmission lines; 12-hour forecast timeline (mph/knots).
- Two fire danger heat maps: **based off our model** (the five NFDRS tiers, same colors as the zones) and
  **based off weather only** (Hot-Dry-Windy, Now or Peak in the next 12 h, faded where there is little to
  burn); risk zones optional.
- Watch list of the highest heat zones by county, with "My station" distance and direction.
- The forecast, Dashboard weather and lightning are served by the server (shared hourly forecast on the
  paid Open-Meteo plan; lightning read in the background), so pages load in about 0.2 s.

### Interface (live)
- **Icons:** Phosphor Duotone across the site, replacing Lucide and emoji; Tailwind now compiles at
  build time (styles that were silently missing now apply).
- **History:** 3D view of every CAL FIRE-inspected building, colored by damage (334 fires, Overture
  footprints); shows the year's perimeters, the California border and damage dots when zoomed out; the
  button works on "All fires" and for complexes split into member fires (LNU = Hennessey + Walbridge).
  Damaged buildings always draw above burned areas on the 2D map.
- **Shelters & Evacuation:** live shelters from FEMA + American Red Cross with down-source warnings; only
  non-zero evacuation counts are listed and shelter-in-place reads as a stay-indoors order; only shelters,
  zones and fires are clickable, business icons hidden; the zones button matches the banner color.
- **Research:** what-if groups appear once a zone is selected, start closed, and show each input's live
  value; compact value fields, slim sliders, 44 px touch targets on phones.
- **Dashboard:** the risk-zone and fire popups fit inside the map and scroll.
- **Speed:** every page's code and the public live data are prefetched on first load (sign-in screen
  included); GET responses are reused for 45 s; the Shelters map updates its layers in place instead of
  rebuilding them on every zoom.
- **Settings → About:** alert threshold stated as High (40 %+).

### Research page
- **What-if sliders for every input the live model uses (24, was 6)**, grouped into wind, heat,
  moisture and drought, vegetation, terrain, and people and infrastructure.
  - Each slider shows a plain label, a one-line reason it matters, its value in real units, and the
    live value it was changed from.
  - Moving a slider re-scores the zone with the live model (v3.7) after a 250 ms pause.
  - Saved overrides keep every input for 24 hours.
  - Keyboard operable, with labeled values for screen readers (WCAG 2.2 AA).
  - Four controls the model never used (NDVI, a fire yes/no box, date, latitude/longitude) were removed.
- Every what-if input can also be typed in everyday units (°F, people, %). A value applies on Enter or
  when leaving the field; Escape reverts; an out-of-range entry shows its error under the field.
- Slider group icons are Phosphor Duotone (see v3.9 Interface).
- Known issue: below about 640 px wide, the research side panel covers most of the map.

### Operations
- The grid workflow has backup runs at 06:45 and 14:45 PT. A scheduled run skips if a grid was built
  in the last 90 minutes, so a skipped or late GitHub run recovers by itself while builds stay at two a day.
- Zone and fuel cache writes retry once when the database connection drops, so a dropped connection no
  longer loses the day's fuel cache.

### Documentation
- The README, About page and model card describe the live v3.9 model; the About page credits Ido Cohen as project lead and lead researcher.

### Fixed
- News: a feed that refuses access (HTTP 401/403) is paused and retried after 3 hours instead of
  failing on every run. Cal OES News sits behind an Azure firewall that intermittently blocks the
  server's cloud IP (the same request succeeds from other networks); by policy FireScope does not
  work around a source's block, so Cal OES items may arrive up to ~3 hours late.
- Open-Meteo free-tier spend survives redeploys, warns at 70 % / 90 % of the daily cap, and is shown
  at `/api/research/admin/v35-status`.

### Next
- Red Flag Warnings at their own alarm rate and morning time (lightning re-score), raw PR-AUC vs the Burning Index.
- 2002–2005 Red Flag Warning backfill (parser gate: 84 % precision / 90 % recall so far, needs >= 90 % both).
- Weekly 28-input training ingest is live (Mondays); new rows reach a model only through the gate ratchet.

## [3.8] — 2026-11-29 (held, never promoted; [research release](https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v3.8))

- v3.7 minus 7-day mean wind and power-line distance, trained with 28,405 same-place other-day controls.
- Beat live v3.7 on ranking and capture on the locked test that includes day controls; tied on the
  established one; morning-time Red Flag moved from a loss to a tie (7.3 % vs 11.7 %).
- **Not promoted:** lost Brier skill on both locked tests (over-predicted 2024–25 by 1.9–2.5×) and lost
  4 of 5 measures on fires vs random spots. Retired 2026-11-29 19:58 PST; live stayed v3.7, and the
  case-crossover design became the v3.9 candidate.

## [3.7] — 2026-11-29 (promoted by the gate ratchet; live 06:39 PST)

### Model
- **New input: greenness vs normal** (Terra + Aqua NDVI anomaly, 2003–2020 normal). The strongest
  single input in v3.7: it earns +0.011 AUROC on unseen fires (90 % CI 0.005 to 0.018). The live grid
  reads it with the training reader for the current 16-day MODIS period.
- **Calibrated probabilities:** a final temperature-scaling step fitted on scores neither model trained
  on. Ranking, capture and risk tiers are unchanged; Brier skill improves from −0.000113 to −0.000019.
- **Pre-2015 gust fill:** an airport station within 25 km and 300 m is the second gust source (weight
  0.30), so gust is no longer blank before 2015 where a station exists.

### Results (locked test: 2024–2025 plus the held-out south-high region)
- AUROC 0.6425 (v3.6: 0.631); large fires caught in the riskiest 10 % of days 21.2 % (20.1 %); in the
  riskiest 3 %, 7.7 % (5.2 %).
- Beats the six official indices on ranking and capture. Over 20 years of fires the model never
  trained on, its probabilities also beat every index on Brier and log loss.
- **Not yet:** NWS Red Flag Warnings, judged at morning time (warnings issued before 06:00 vs FireScope
  from day-ahead forecasts): 11.7 % vs 6.2 % of large fires in 2024–2025. Two PR-AUC ties (Burning
  Index, Fosberg) remain open.
- Full research record: [docs/research/v3.6-v3.7-findings.md](docs/research/v3.6-v3.7-findings.md).

### Research tools
- `/api/research/what-if`: score the live model with any of its 24 inputs changed (validated against
  data-driven ranges); saved researcher overrides now keep all 24 inputs.

### Operations
- The grid workflow restarts a build whose start was lost to a redeploy; the status endpoint reports
  the loaded model artifact.

## [3.6] — 2026-11-28 (promoted by the gate ratchet)

### Added
- Five human-footprint inputs, two pre-fire sources each (gate 3b): built-up area (GHSL + NLCD
  impervious), population within 1 km (WorldPop + GHSL), nearest road (TIGER + GRIP4), nearest
  transmission line (California Energy Commission + DHS HIFLD), wildland share (NLCD + MODIS).
- `ml/power_lines.py` (power-line distances), `ml/models/tile_static_v1.json` (static inputs per
  tile), a new "human" group in the per-group gate.

### Changed
- Combined calibration: King & Zeng with the base rate as a fixed offset (IRLS).
- Gates measure what the site ships: percentile tiers per region (gate 6), effects in percentile
  units (gate 5).

### Results (2024–25 + south-high locked test, real-world mix)
- AUROC 0.631, reliably above every reference (best: 100-hour fuel moisture 0.601).
- Large-fire capture: 0.201 in the riskiest 10 % (best reference 0.160), 0.052 in the top 3 % (0.050).
- Model A AUROC 0.727, Model B 0.744.

### Known issues
- Brier ties the references at the 0.3 % real-world rate (bootstrap gain −0.0000); gate 10 is not
  passed and stays as set.
- Vegetation (EVI) is the weakest group (5.7 percentile points against a 5-point gate).

## [3.5-stable] — 2026-11-28

The first two-model release: the map now shows the chance that a wildfire which grows past 1,000 acres
starts in each 0.1° tile today, ranked against ordinary days in the same region.

### Added
- **Models A and B** (`ml/train_ab.py`, shipped by `ml/v35.py`): A = a wildfire starts, B = it grows
  past 1,000 acres; risk = A × B, calibrated, then shifted to the region × month start rate from USFS
  FPA FOD (`ml/absolute_risk.py`, `ml/models/base_rates_v0.json`). 18 inputs, each blended from at
  least two sources: event-day gust, offshore push, lowest humidity and peak VPD (RTMA, ERA5, MERRA-2,
  station-skill weights), 7-day rain, 100/1000-hour fuel moisture (gridMET + our NFDRS calculation),
  temperature and humidity versus normal (ERA5-Land + PRISM), soil moisture (ERA5-Land, SMAP, GLDAS),
  slope and aspect (3DEP), plus the original six.
- **Training set** `merged_v35`: 53,310 rows, 12,969 confirmed wildfires (FPA FOD + labelled FIRMS),
  2,148 that grew large, 2001–2024.
- **Daily grid** of all 4,142 California land tiles (`.github/workflows/v35-grid.yml`, 14:00 and
  22:00 UTC; `POST /api/research/admin/build-v35-grid`, `GET /api/research/admin/v35-status`), built
  with the training readers. The live ERA5 slot uses the Open-Meteo forecast with a fitted
  forecast-to-ERA5 correction (`ml/models/forecast_correction_v0.json`).
- **Percentile tiers** (NFDRS convention): Low < 60th, Moderate 60–80, High 80–90, Very High 90–97,
  Extreme ≥ 97th percentile of ordinary days in the region.
- **UI**: the map popup and the research panel show the percentile, the real-world chance, the
  model's fire-weather inputs and the official ERC / Burning Index / fuel moisture for the same tile.
- **Gates**: population-weighted verification (every measure and every reference under the same
  design weights), the full scoreboard (AUROC, PR-AUC, Brier, Brier skill, log loss, capture, FAR,
  CSI, Heidke, lift) against ERC, BI, 100 h, 1000 h, Fosberg and Hot-Dry-Windy.

### Results (2024–25 + south-high locked test, real-world mix)
- AUROC 0.620 vs 0.601 (100 h), 0.583 (ERC), 0.569 (1000 h), 0.554 (BI), 0.530 (HDW), 0.501 (FFWI).
- Large-fire capture in the riskiest 3 / 10 / 20 %: 0.056 / 0.172 / 0.330, ahead of every reference.

### Known issues
- The AUROC margin over 100-hour fuel moisture is not yet bootstrap-reliable; Brier is about even.
- Live rain uses gridMET in the MERRA-2 slot (MERRA-2 lags real time).
- Researcher sliders and single-point predictions still use v3.4, which also serves whenever the
  grid is missing or older than 36 hours.
- Tiers rank against region-level ordinary days; per-tile climatology comes later.

### Fixed
- `pandas` was missing from the server requirements (the first grid build failed; v3.4 kept serving).
- Feature-cache upserts retry the concurrent-insert race (`KBDI cache write failed … duplicate key`).

## [3.4-stable] — 2026-11-26

The 2001 → present training backfill is complete, and the model trained on it is live.

### Added
- **2001 → present training set** (`backend/ml/training_data/weather_app_plan/california_weatherapp.csv`,
  29,196 rows): the matched fire / same-place-a-year-earlier design extended back to 2001 (MODIS 1 km
  labels before 2012, VIIRS 375 m after), merged with every re-checked row. Each row carries
  `weather_method`, `n_weather_sources`, `sensor`/`pixel_m` and each weather source's raw reading.
- **Skill-weighted loader gate** (`ml.retrain_and_gate.check_skill_weighted`): the trainer refuses any
  row whose weather is not tagged as the skill-weighted blend or has fewer than two sources.
- `ml.backfill_matched raw` (adds raw per-source readings to older rows without changing stored values,
  and checks they reproduce the stored blend) and `merge` (builds the training set; drops only exact
  duplicates).
- `ml.station_truth`: quality-controlled daily truth table from every California ASOS/AWOS station in
  the Iowa Environmental Mesonet archive (range, spike and stuck-sensor checks), for scoring each
  weather source per region.

### Changed
- The trainer reads the 2001 → present set when present. **Promoted 2026-11-26**: on 705 held-out
  rows newer than the previous model, AUROC 0.594 / Brier 0.249 vs 0.521 / 0.328 for the model it
  replaced (the old matched set alone: 0.561 / 0.364). Same six inputs, so the live map is unchanged.
  Known limit: wind has no measurable effect in this model (a 7-day mean of daily-max wind); Models
  A/B address it with event-day gusts.
- Tile pre-warm covers California land only (9,696 → 4,142 tiles); the ocean/out-of-state tiles
  failed on every run and flooded the failure digest.
- NASA POWER: parallel lookups of one window send one request; event-day parameters ride on it.
- **Every data source documented** (README and Settings → About): new "Weather, Stations & Terrain"
  section (NOAA RTMA, ERA5 via Open-Meteo, NASA POWER/MERRA-2, Open-Meteo live, Iowa Environmental
  Mesonet ASOS/AWOS stations, NOAA USCRN, USGS 3DEP + Open-Elevation), NIFC InterAgency Fire
  Perimeter History, the FIRMS MODIS/VIIRS training archive, Earth Engine as the primary EVI source,
  and the KBDI's data source. Removed the outdated "GIS_ACRES ≥ 100" perimeter filter note.
- Daily ingest rows carry the same provenance columns; each training file keeps its own header.

## [3.3-stable] — 2026-11-25

Training-data integrity, failure alerting, and security hardening.

### Added
- **Structure-damage archive** (`backend/data/dins/`, `data/dins_archive.py`): every CAL FIRE DINS
  fire-damaged structure 2013 → latest published (77,515 across 2013–2025; CAL FIRE's point-level
  inspections begin 2013-08-07), validated (fire hazard, recorded damage, in-California coordinates,
  incident name/number/date, de-duplicated) and checked against CAL FIRE's own counts per year. Each
  incident keeps its full inspection tally, including undamaged and inaccessible structures.
  `dins-sync.yml` refreshes the current and previous year daily; `/api/history/dins` serves the
  archive and falls back to a live, identically filtered fetch.
- **Three-source, skill-weighted weather** for training rows: NOAA RTMA (2.5 km hourly analysis of
  surface observations, via Earth Engine) joins ERA5 and MERRA-2. Per-feature weights come from measured
  error against 212 station samples (15 ASOS airports + 7 independent USCRN sites, Jun–Nov 2026),
  following the NWS National Blend of Models: humidity is blended (RTMA 0.55 / ERA5 0.33 / MERRA-2
  0.11); temperature and wind use RTMA with ERA5 then MERRA-2 as fallbacks. Error vs stations: humidity
  4.47 RH pts (ERA5 alone 6.20), temperature 0.59 °C (1.14), wind 1.98 m/s (3.34). A source that grossly
  disagrees with the other two is dropped for that feature; two disagreeing sources still reject the row.
- **Weather App Plan data path**: daily ingest and the offline backfill (`ml/backfill_matched.py`) pick
  fires with one shared function (one detection per ~5 km cell per day, seeded shuffle), screen static
  heat sources (refineries, plants; 168 cells from FIRMS archive type-2 detections), and keep complete
  fire/control pairs only. Backfilled rows use FIRMS archive vegetation fires only (type 0).
- **Weather App Plan dataset** (`training_data/weather_app_plan/california_weatherapp.csv`): backfill
  2018 → present plus re-graded rows; daily ingests are appended to it and to the original matched set.
  Original training files are unchanged.
- **Weekly training-data quality gate** (`POST /api/internal/ml/weather-skill`, `ml/weather_skill.py`):
  scores RTMA, ERA5, MERRA-2 and the production blend against 22 stations, flags degradation, lost
  sources, weight drift and unpaired recent fires, emails the details and fails the weekly run, which
  blocks promotion.
- **Matched-control training set** (`training_data/california_matched.csv`): every fire is paired with
  the same point on the same date one year earlier, with every time-varying feature backdated to that
  date. Replaces uniform-random no-fire points, which taught the model *where* fires happen (and
  inverted the humidity/temperature/wind priors) rather than fire *conditions*.
- **Backup source for every training feature**, each measuring the same quantity: weather Open-Meteo
  archive (ERA5) → NASA POWER (MERRA-2); EVI Earth Engine → NASA ORNL DAAC (same MOD13Q1 composite
  rule); KBDI spinup NASA POWER → Open-Meteo archive; elevation USGS 3DEP → Open-Elevation. A point with
  no source left is dropped, never interpolated.
- **Weather cross-reference** between two independent reanalyses (ERA5 vs MERRA-2, same ±3-day window
  and definitions); tolerances (8 °C / 30 RH pts / 5 m/s) sit above the largest disagreement measured
  on validated rows.
- **Failure emails to the owner**: an hourly digest of every failure, fallback and error the API logs
  (`services/failure_digest.py`); `notify-failure.yml` emails the failed jobs/steps and log tail of any
  workflow run that doesn't succeed; the daily ingest alerts when a run returns only one class.
- Date-targeted ingest backfill (`daily-retrain.yml` `date` input); per-point fetch failures, class
  counts and single-source counts in the ingest response and workflow log.
- Per-IP rate limits on `/login` (plus per account), `/register` and `/predict*`.

### Changed
- Daily ingest uses detections from **6 days back** so every feature is observed, not forecast, and
  present in both weather sources.
- Controls pair only with accepted fires; even 30 s / 30 s fire/control budget.
- Weekly gate: leak-free, location-grouped holdout (the previous holdout let the production model be
  scored on rows it was trained on, so every candidate was rejected from 2026-08-24 to 2026-11-16).
- **Weekly auto-promotion held in dry-run** until the first matched-control model is reviewed.
- gunicorn runs with `--threads 8`, so a long ingest no longer stalls page loads.
- Training-data stall watchdog fails the run red after 2 days without new data.

### Added
- **Fire-history supplement** (`backend/data/fire_history/`, `data.fire_history_archive`, weekly
  `fire-history-sync.yml`): 2,475 California wildfires that are in NIFC's InterAgency Fire Perimeter History
  but not CAL FIRE's record (e.g. Ralston 2007, Slinkard 2002, Fort Piute 1994, Saline 1984), each validated
  (California land, not prescribed, not a duplicate of a CAL FIRE or NIFC record) and tagged with its source.
  63 of CAL FIRE's 77 undated fires get their year from the matching NIFC record; the 20 early years with no
  mapped fire in any source (1879–1904) are labelled as such.

### Fixed
- **Live EVI**: the newest MODIS composite is masked at some pixels, so ~345 lookups an hour fell back to
  interpolation; the live map now uses the newest valid composite per pixel (training unchanged).
- **Live KBDI**: NASA POWER rate limits sent lookups to an interpolation fallback that returned 0 (no
  drought) everywhere; it now falls back to Open-Meteo, as training already did, and logs the 429.
- **Researcher fire data**: FIRMS was queried for a fixed January 2025 date that the NRT feed rejects, so the
  layer returned no detections.
- **Fire-alert cache reads** called `get_cached_data` without its required arguments and always fell through
  to a live recompute.
- Failure emails now include the exception behind `logger.exception` messages.
- **History showed ~30% of recorded fires**: `/api/history/perimeters` defaulted to a 100-acre floor,
  hiding 10,453 of CAL FIRE's 23,334 perimeters (2025: 113 of 521), including small fires that destroyed
  homes. It now returns every recorded fire; with all sizes shown, 99.82% of fire-damaged structures link
  to a FRAP fire by name, complex name or location (the other 140 belong to fires CAL FIRE never mapped).
- **GNews rate limit**: GNews (100 requests/day) was called on every 15-minute news refresh and after every
  restart. It is now called at most hourly and backs off an hour after a failure.
- **History → structure damage**: 41% of mapped points were undamaged inspections; the map now shows
  only fire-damaged structures. The popup read an address field the API never requested (always
  "Unknown address"); it now shows the address, damage level, the fire that caused it, that fire's
  cause, and (where recorded) how fire reached the structure, hiding unrecorded fields. The two
  point-size/opacity sliders were removed.
- **Database out-of-memory crashes**: the 256 MB Postgres was OOM-killed 13 times (2026-11-20 and -25).
  The boot cache warm no longer loads the multi-MB fire-history rows, and past-year fire history never
  expires, so it is never recomputed and rewritten.
- Manual (backfill) ingest runs no longer redeploy the API once per day processed; only the scheduled run
  and promote runs deploy.
- County risk: a failed weather batch no longer fans out into repeated Open-Meteo calls per county.
- Failure digest subject reads "since the last report" (the shutdown flush is not hourly).
- A data push rejected because `main` moved during the run dropped that run's rows; the push now
  rebases and retries.
- **Daily ingest stopped on 2026-11-06**: the NASA FIRMS S-NPP NRT feed went empty; switched to
  VIIRS NOAA-20.
- Ingest rows could silently carry interpolated EVI/KBDI when a live source failed; 11 such rows from
  2026-11-20 removed.
- The previous second weather source compared a current-hour reading with a 3-day mean and dropped
  valid fire rows.
- Archive-weather lookups failed for the last 3 days of dates (end date past today); now clamped and
  retried.
- The zone-risk fallback multiplied one failed weather batch into many Open-Meteo calls, exhausting
  the shared rate limit for other callers.
- `quarantine.csv` was gitignored, so rejected-row records were never kept.
- Daily pre-warm failed every day on the retired Cal OES shelters source, which also stopped the
  endpoints after it from warming.

### Security
- The failure digest redacts credentials embedded in upstream error URLs (query keys and path keys) before
  emailing; a library retry still in progress is no longer reported as a failure.
- Removed a legacy, unwired-in-docs alert blueprint whose routes lacked authentication, and its
  scheduler (its jobs also failed on every run).
- Admin cron endpoints now require the internal token.
- Signup never grants the Admin role.
- Production refuses to start without `SECRET_KEY` and `JWT_SECRET_KEY`.
- Removed an unused component that embedded an API key.

### Removed
- `backend/data/weather_crosscheck.py` (MET Norway cross-check), `backend/routes/alerts.py`,
  `frontend/src/components/FIRMSMap.tsx`.

## [3.2-stable] — 2026-06-19

### Added
- **Data-quality gate on every ingested row** (`routes/ml_ingest.py`): physical-range/sanity checks,
  a low-confidence FIRMS label filter, no-fire verification (reject points inside an active NIFC
  perimeter or near a fire in a 3-day window), a California-land mask on no-fire sampling, and
  **cross-source weather corroboration** (Open-Meteo vs MET Norway — drop grossly-disagreeing
  points). Rejected rows are quarantined to `training_data/quarantine.csv`.
- **Weekly data-quality monitors**: outlier rate (robust z) + distribution drift (PSI, recent vs
  earlier ingest) via `POST /api/internal/ml/data-health` (weekly digest with a random row sample);
  `POST /api/internal/ml/backtest` scores recent real fires against the live model (alerts on low
  recall); `POST /api/internal/ml/feature-audit` cross-validates cached elevation vs an independent
  DEM. Email alerts via `POST /api/internal/ml/alert` (feed-outage detection in the daily run too).
- **Weekly gated auto-promotion** (`.github/workflows/weekly-promote.yml`, Sunday night): retrains on
  the full rolling dataset and promotes only if the candidate clears the physics + AUROC/Brier gate;
  archives the previous model, deploys, and emails the owner (`POST /api/internal/ml/promotion-email`).
  Manual promotion any day before Sunday is preserved.
- About page (Settings → About): documented the model, scoring, live inputs, data-quality
  safeguards, and the weekly monitoring + auto-promotion.
- **Constant/dead-feature detector** (`ml/data_quality.constant_features`): flags any feature whose
  values are ≥95% identical in the recent window (a flatlined feature that, being in-range, evades
  the outlier monitor). Surfaced in the data-health report + email.

### Fixed
- **Dead wind feature**: `_features_for` read the wrong key (`wind` vs Open-Meteo's `wind_speed`), so
  wind was recorded as `0.0` on every ingested row. Now records real wind (ingest path only). A
  **wind sanity check** in `retrain_and_gate._load_dataset` also excludes the historical zero-wind
  rows (`wind <= 0`) from the training/evaluation union so they cannot degrade auto-promotion.
- **Navbar stacking**: header z-index is set inline (this build doesn't compile Tailwind arbitrary
  `z-[…]`), and `<main>` is isolated, so the sticky nav stays above all map overlays on every page.
- Removed stale "random forest" wording from current model descriptions, GitHub docs, and the
  website (the live model is the monotonic HistGradientBoosting + isotonic classifier; version
  history retains its original wording).

### Changed
- Shelters & Evacuation: surface CalOES shelter-in-place orders; "Show on map" buttons render only
  when there's something to show; directions live only on open-shelter cards (not evacuation zones).
- Ingest point-loop budget 55s → 35s for headroom (added perimeter load + wider FIRMS fetch +
  per-point cross-source call).

## [3.1-stable] — 2026-06-03

### Added
- **Monotonic risk model (promoted to production)** — `HistGradientBoostingClassifier` with
  monotonic constraints `[0,1,1,-1,0,1]` over `[evi, air_temp, wind, humidity, elevation, kbdi]`,
  isotonic-calibrated, behind a **PDP physical-direction gate** that rejects any candidate whose
  constrained features point the wrong way. Replaces the CalibratedRF that had learned backwards
  relationships (wind anti-correlated, humidity inverted, KBDI saturating, dead EVI slider).
- **Continuous daily retraining, entirely in GitHub** — dataset committed in-repo (zero DB
  cost-risk); `daily-retrain.yml` ingests FIRMS detections → appends → gated retrain → promote.
- **Per-user saved zone overrides** (researcher page) — `user_overrides` table, 24h TTL,
  "Save for 24 hours" button, reset this/all zones, 20-zone shared total cap across all 4 zone
  types, EVI slider fixed to 0–1.
- **Active-fire accuracy** — `/api/fire-perimeters` shows only real active fires (WF type, not out,
  <100% contained, current ≤14 days): 77 → 7. Enriched fire popups; active-fire totals on the
  dashboard and Shelters & Evac.

### Changed
- Evacuation header splits **orders vs warnings**; 7-day active-only filter drops stale/`**TEST**`
  zones; real cause surfaced via `NOTES`/`EDIT_DATE`. Shelters are OPEN-only with a 5-min refetch.

### Fixed
- **Cache durability** — root-caused a 13-day stale-feed freeze: `endpoint_cache.computed_at` froze
  at first insert. Timestamps now advance on every write; dirty transactions roll back before save;
  a force-recompute backstop logs any stale row.
- **Deploy reliability** — `restart-after-backend-deploy.yml` calls the Render restart API because a
  "live" deploy does not reliably restart gunicorn (old workers served stale code).
- **Typecheck gate** — added `frontend/tsconfig.json` + `scripts/typecheck-gate.cjs` to `npm run
  build`, blocking the undefined-reference crash class that white-screened the app post-login.

## [3.0-stable]

### Added
- **Fourth alert channel — wildfires in your county** — per-county bundled CAL FIRE incident alerts
  every 10 min, change-driven SHA-256 dedup, one-final-"fully contained" email then silence.
- **Universal one-click email unsubscribe** — RFC 8058 `List-Unsubscribe` native Gmail/Apple button,
  per-channel footer links, HMAC-token-authed public endpoint.
- **Breaking-news pipeline cleanup** — NWS title cleaning, per-user CA-county filter, two-pass
  cross-source dedupe, live CAL FIRE containment enrichment.

### Changed
- Fire-perimeter map auto-retires contained fires; high-risk alerts capped at 20 locations.
- Email shell hardened to be Gmail-bulletproof (table-based, hex colors, hosted PNG markers).

## [2.9-stable]

### Changed
- **Canonical NFDRS 5-tier risk model** — replaced the custom 9-tier scale with the standard National
  Fire Danger Rating System bands (Low / Moderate / High / Very High / Extreme), wired through a
  single source of truth across every polygon overlay and the email renderer.
### Added
- **Shelters & Evacuation page rebuild** — ref-based overlay (no flicker), OPEN-only shelters,
  independent shelter/zone/fire popups, status banners with fit-to-bounds.
- **Researcher shelter overlay** toggle; **county-match + pickable-fire + shelter-opened** alert
  improvements; evac cron moved to in-process cache reads (20–90 s → 0.5–5 s).

## [2.8-stable] — and earlier

- Four alert channels and the Resend email pipeline; 5-tier risk palette; map and history surfaces.
- **v2.7 / v2.6 model evolution** — moved from KNN/uncalibrated RF to a sigmoid-calibrated Random
  Forest over 6 features (adds **KBDI** drought index), real MODIS EVI via Google Earth Engine +
  USGS elevation, date-restratified negatives, spatial-block cross-validation, and SHAP attribution.
  Headline: 91.7% accuracy / ROC-AUC 0.964 on the spatial-CV regime.

See [`docs/SESSION_HANDOFF.md`](docs/SESSION_HANDOFF.md) for the full per-release detail.
