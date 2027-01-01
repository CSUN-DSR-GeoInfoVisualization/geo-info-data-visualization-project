# FireScope 4.1 research plan

**Decision on January 1, 2027** — Keep the v4.0 grid in service. The app 4.1 series tracks monitoring fixes and experiments on where and when fires are reported. A discovery timestamp can follow ignition. The grid estimates risk and cannot predict an exact ignition time.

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

## Vegetation coverage on January 1, 2027

D.canopy160 compared Aqua alone with the historical mean of Terra and Aqua greenness anomalies.
Of 10,137 development site-days in 2021–24, 10,120 had both readings, four had only Terra,
ten had only Aqua and three had neither. Aqua alone had the opposite sign from the mean on
10.6% of paired observations. In January, the mean absolute difference was 0.0334 across
587 pairs. A linear adjustment trained on earlier years did not improve overall mean absolute error.
Keep the two-sensor rule. This comparison does not test the separate EVI input used during ingest.

The December 31 afternoon archive had 4,098 anomalies across 4,142 tiles. The January 1
06:19 Pacific archive had none on the same tiles. EVI was populated on all 4,142 tiles
in both exports. A populated field alone cannot establish satellite freshness.

Replaying the December 31
exported inputs with the v4 artifact differed on 2,986 probabilities, 2,293 percentiles and
six risk labels before changing any inputs. The export rounds values and combines inputs
from different scoring steps. The cause and the effect of missing vegetation on live tiers remain open.

## Grid replay verification on January 1, 2027

D.replay161 tested two simulated builds using the December 31 afternoon and January 1
morning tile inputs. We added 0.00042 to nonmissing wind, humidity, 100-hour fuel moisture,
lightning risk and vegetation anomaly values to test rounding. The earlier export combined
values from several models and rounded some to three decimals. It produced 941 and 441
probability mismatches. Both new exports reproduced every published field on replay and
the scoring outputs were unchanged. This test exercised JSON storage and CSV serialization
offline. It cannot restore lost precision in previous builds.

After the December fixture passed replay, blanking only its vegetation anomaly changed 12
of 4,142 tier labels. That result measures sensitivity on simulated inputs. It cannot
establish actual tier changes on January 1 or whether an alternative improves prediction.
Keep the two-sensor rule and record the archive precision change when comparing future runs.

## Before a model change

1. Check the first new production archive against the matching model before estimating live sensitivity to vegetation loss. Preserve the paired-sensor rule until a replacement is validated.
2. Check historical weather at coastal sites, remove repeated incident labels from start counts in a separate replay, and preserve frozen experiments.
3. Test timing and location on fresh dates with publication evidence. Report missing days, false alarms, displaced hits and uncertainty. Keep sealed outcomes separate. These experiments establish no win across all seven official systems.

For each follow-up, register the question and comparison before scoring. Append the results, limitations and decision under the same identifier. Keep raw observations, fitted artifacts and private collector configuration outside the public repository.
