# FireScope 4.1 research plan

**Decision on December 31, 2026** — Keep the v4.0 grid in service. The app 4.1 series tracks monitoring fixes and experiments on where and when fires are reported. A discovery timestamp can follow ignition. The grid estimates risk and cannot predict an exact ignition time.

## What changed in the experiments

The [experiment registry](lessons-and-test-registry.md) includes the December 27–31 work through D.spatial158. Search for the identifiers below to find the protocols, results and decisions.

| Question | Evidence to read | Next decision |
|---|---|---|
| Was each feature available when a forecast would have been issued? | D.timing34, D.issue34, D.multi51 | Record observation, publication and prediction times separately. Perturb later pixels and verify earlier scores stay fixed. |
| Could an operational forecast be evaluated fairly? | D.forward35, D.prospective78 | Retain the first eligible snapshots, count missed dates and verify timestamps before joining outcomes. |
| Does daily weather improve on historical location alone? | D.local153, D.records154, D.separate155, D.cutoff156 | Compare the same dates, sites, source coverage and daily selection budgets. Report discovery and growth separately. |
| Can terrain and forecasts find places with few previous reports? | D.forecast157, D.spatial158 | Measure losses at displaced sites alongside gains at previously unreported sites. |

## July 2025 replay

The July 2023–24 timing fits excluded the region being evaluated and a geographic buffer. Each method selected 40 of 4,139 sites per day, split across four regions with 9, 11, 8 and 12 slots. The table counts matches among 1,668 WFIGS wildfire discovery cell-days after 06:00 Pacific. Only the historical source changes between rows.

| 2020–22 site history | History alone | With weather | Weather + terrain pooling | Weather + hourly lightning | Weather + both |
|---|---:|---:|---:|---:|---:|
| WFIGS | 233 | 235 | 236 | 232 | 230 |
| FPA FOD | 148 | 148 | 158 | 151 | 159 |

The combined change gained 11 matches using FPA FOD and lost five using WFIGS. Paired day bootstrap 95% intervals were +3 to +20 and −13 to +2 respectively. Consecutive days can be dependent. This month was previously explored, so the differences are exploratory.

- **Location.** Pooling used 16 neighbors selected by distance, elevation and slope. For 101 sites with missing slope, it used distance and elevation. None of the methods selected a site with zero prior reports. That left 57 WFIGS-history and 80 FOD-history discoveries out of reach.
- **Lightning.** Thirteen hourly forecasts from the same 06 UTC HRRR cycle covered 06:00–18:00 Pacific. The maximum within 20 km was positive on 6,354 of 128,309 site-days, including 141 discoveries. Both file and index timestamps had to precede 13 UTC.
- **Fuel.** Of 4,884 California fuel moisture records from 2025, 4,849 had positive moisture and required fields. A sample within 60 km taken 7–35 days earlier covered 1,552 discoveries. Publication times were unavailable, so readings stayed out of the scores.

## Before a model change

1. Evaluate the loss of Terra coverage separately for EVI and greenness anomaly. The EVI fallback can use Aqua. The anomaly calculation still requires both satellites. Compare missing inputs with any proposed replacement using paired site-days and report tier changes.
2. Check historical weather at coastal sites, remove repeated incident labels from start counts in a separate replay, and preserve frozen experiments.
3. Test timing and location on fresh dates with publication evidence. Report missing days, false alarms, displaced hits and uncertainty. Keep sealed outcomes separate. These experiments establish no win across all seven official systems.

For each follow-up, register the question and comparison before scoring. Append the results, limitations and decision under the same identifier. Keep raw observations, fitted artifacts and private collector configuration outside the public repository.
