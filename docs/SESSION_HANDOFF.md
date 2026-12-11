# FireScope — Session Handoff

**Stable tag:** `v3.7-stable` (2026-11-29) — prior: `v3.6-stable`, `v3.5-stable` (2026-11-28/29), `v3.4-stable` (2026-11-26)
**Live URL:** https://firescope.dev (custom domain, HTTPS) · https://firescope.netlify.app
**API:** https://firescope-api.onrender.com/api
**GitHub Release:** https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v3.7-stable
**Repo:** the GitHub org was renamed from `CSUN-ARCS-GeoInfoVisualization` to `CSUN-DSR-GeoInfoVisualization` (old URLs redirect).

This document is the single source of truth for picking up FireScope work in a fresh session. Read this first, then `README.md`, then jump in.

---

## Current state: v3.7 (2026-11-29)

**Live model.** Two stages: Model A (a wildfire starts in a 0.1° tile today) × Model B (a start grows
past 1,000 acres), both monotonic HistGradientBoosting, calibrated to real-world probabilities
(region × month base rate) plus a final temperature-scaling step. 24 inputs, each from ≥ 2 sources.
Tiers are percentiles against ordinary days in the tile's region.
- Code: `backend/ml/train_ab.py` (training, gates, calibration), `backend/ml/v35.py` (live grid,
  scoring, what-if), `backend/ml/gates.py` (verification gates), artifact `backend/ml/models/v37_ab.pkl`
  (`v36_ab.pkl` / `v35_ab.pkl` kept for rollback). `backend/ml/inference.py` is the v3.4 fallback only.
- Live grid: 4,142 tiles, built twice daily by `.github/workflows/risk-grid.yml` (06:00 and 14:00 PT,
  with :45 backups that skip if a grid was just built). Status: `GET /api/research/admin/v35-status`.
- Zones (counties, ZIPs, census tracts, 2,834 cities & neighborhoods) take the tile under their center;
  zone caches are keyed to their boundary file.
- Researcher what-if: `GET /api/research/what-if/inputs`, `POST /api/research/what-if`; the Research
  page has a slider and a typed field for each of the 24 inputs (`frontend/src/components/WhatIfSliders.tsx`).

**Standing vs official systems.** v3.7 beats ERC, Burning Index, 100 h / 1000 h fuel moisture, Fosberg
and Hot-Dry-Windy on ranking and capture (locked test), and on Brier / log loss over 20 years of unseen
fires. Open: NWS Red Flag Warnings, judged at morning time (11.7 % vs 6.2 %), and two PR-AUC ties.
Full record: `docs/research/v3.6-v3.7-findings.md` (every test, result and decision).

**In progress.** Same-place controls on other days (the model learned *where* fires start but too little
about *which days*); then retrain and re-judge Red Flag at morning time.

**Promotion rule (gate ratchet).** Until the first model beats every official system: gates 1–9 on the
locked test + beats the live model; after that, all gates. Gate 12 is the post-deploy check with rollback.

---

## What v3.4-stable adds (2026-11-26)

- **Training set 2001 → present** (`backend/ml/training_data/weather_app_plan/california_weatherapp.csv`,
  29,000+ rows; MODIS labels before 2012, VIIRS after). Every row: `weather_method=skill_weighted_v0`,
  ≥2 weather sources, raw per-source readings. `ml.retrain_and_gate` reads it and refuses anything else
  (`check_skill_weighted`). Daily ingest appends to it (each file keeps its own header).
- **Model promoted 2026-11-26** (same six inputs): held-out AUROC 0.594 / Brier 0.249 vs 0.521 / 0.328.
  Wind has no measurable effect (flagged by the gate as a dead feature).
- **In progress (not live):** Models A (fire start: same-place, wet-season and random-spot controls) and B
  (growth to ≥ 1,000 acres from each mapped fire's first detection), with event-day inputs (peak gust,
  offshore push, min RH, max VPD, 7-day rain) stored raw per source. Tools: `ml.backfill_matched raw /
  spatial / growth-set / label-size / merge`, `ml.research.event_skill`, `ml.train_ab`, `ml.station_truth`.
  RTMA gusts start 2014-02; gust is blank (not filled) before its two-source era.
- Tile pre-warm covers California land only; NASA POWER lookups are single-flight.
- **Promotion path:** `gh workflow run daily-retrain.yml -f promote=true`, then run the
  "Restart Render after backend deploy" workflow by hand (bot commits don't trigger it).

## v3.3-stable updates (2026-11-25, part of the release)

- **Two datasets, one folder each** (`backend/ml/training_data/`): the original files stay at the top
  level unchanged; the **Weather App Plan** set is `weather_app_plan/california_weatherapp.csv`
  (backfill 2018 → present + re-graded rows, all 3-source weather). Daily ingests append to both.
- Daily ingest and `ml/backfill_matched.py` select fires identically (shared thinning, static
  heat-source screen, complete pairs only).
- Weekly training-data quality gate: `POST /api/internal/ml/weather-skill` (in `weekly-promote.yml`).
- **History**: CAL FIRE perimeters + NIFC-only supplement (`backend/data/fire_history/`, weekly
  `fire-history-sync.yml`; every feature has `SOURCE`). Every recorded fire is shown (the 100-acre floor hid ~70%); structure damage comes from the
  validated DINS archive `backend/data/dins/` (fire-damaged only; `dins-sync.yml` daily).
- Failure digest redacts credentials; GNews is called at most hourly.
- **Backfill tool** `ml/backfill_matched.py` covers 2001 → present (MODIS labels before 2012-01-20 with
  `sensor`/`pixel_m` provenance, VIIRS after, NRT past the archive). Results are merged into
  `weather_app_plan/` only after review.

- Training weather is a **3-source skill-weighted blend** (NOAA RTMA + ERA5 + MERRA-2); weights in
  `WEATHER_WEIGHTS` (`backend/routes/ml_ingest.py`), learned against station data — see CHANGELOG.
- **Database**: the 256 MB Postgres OOM-crashed 13 times (deploy overlaps, multi-MB history writes).
  Mitigated in code (boot warm skips history; past-year history never expires; backfill runs don't
  redeploy). The durable fix is a larger plan (`basic-1gb`), pending a decision.
- Gate status (2026-11-25, dry-run): holdout now 390 rows (203/187); REJECT — candidate AUROC 0.569 /
  Brier 0.413 vs production 0.542 / 0.307. The holdout is November-only (mostly agricultural and
  prescribed burns), so neither model is judged fairly yet; the 2020–2026 backfill adds every season.

## What v3.3-stable adds (on top of v3.2)

A **training-data integrity, observability and security** release. See `CHANGELOG.md` for the full list.

- **Matched-control training set** (`california_matched.csv`): each fire is paired with the same point
  one year earlier, fixing the inverted physics the random no-fire sampler taught. Weekly gate now uses
  a leak-free, location-grouped holdout. `california_daily.csv` is a historical record only.
- **Observed, backed-up, cross-referenced features**: daily ingest uses detections 6 days back
  (`INGEST_LAG_DAYS`); every feature has a backup measuring the same quantity (ERA5 → MERRA-2 weather,
  Earth Engine → ORNL EVI, NASA POWER → Open-Meteo KBDI, USGS → Open-Elevation); ERA5 vs MERRA-2
  weather is cross-checked; a point with no source left is dropped, never interpolated.
- **FIRMS feed**: NOAA-20 VIIRS (the S-NPP NRT feed went empty ~2026-11-06). Date-targeted backfill
  (`daily-retrain.yml` `date` input).
- **Every failure is emailed** to the owner: hourly API digest of logged failures/fallbacks
  (`services/failure_digest.py`), `notify-failure.yml` for any failed workflow, one-class ingest alert,
  2-day training-data stall (fails red).
- **Security**: unauthenticated legacy alert blueprint removed; admin cron routes require
  `X-Internal-Token`; per-IP rate limits on login/register/predict; signup never grants Admin;
  production refuses to start without real secrets.
- **Ops**: gunicorn `--threads 8` (an ingest no longer stalls page loads); the map's fallback no longer
  fans one failed weather batch out into 9 Open-Meteo calls per zone.
- **Model**: production model unchanged (2026-08-17). Weekly auto-promotion is **held in dry-run**
  (`weekly-promote.yml`) until the first matched-control model is reviewed.

## What v3.2-stable adds (on top of v3.1)

A **data-quality + self-updating-model** release. The model now keeps itself current safely:

- **Multi-stage ingest data-quality gate** (`backend/routes/ml_ingest.py`): range/sanity per row,
  low-confidence FIRMS label filter, no-fire verification (active NIFC perimeter + 3-day fire window),
  California-land mask on no-fire sampling, and cross-source weather corroboration (Open-Meteo vs MET
  Norway, `data/weather_crosscheck.py`). Rejected rows → `training_data/quarantine.csv`.
- **Weekly monitors** (`backend/ml/data_quality.py` + endpoints): outlier rate + PSI drift, a
  constant/dead-feature detector, a row-sample digest email, a live-model backtest on recent real
  fires, and a cached-elevation cross-check.
- **Weekly gated auto-promotion** (`.github/workflows/weekly-promote.yml`, Sunday 06:00 UTC): retrains +
  promotes only past the physics + AUROC/Brier gate; archives the old model, deploys, emails the owner.
  Daily ingest stays dry-run; manual promote (`daily-retrain.yml` promote=true) preserved.
- **Fixes**: dead wind feature (wrong dict key → wind was always 0) — fixed forward, and a wind
  sanity check in `retrain_and_gate._load_dataset` excludes the 343 historical zero-wind rows from
  training so auto-promotion isn't degraded; navbar z-index (inline, `<main>` isolated) so the sticky
  nav stays above all maps; "random forest" wording removed from current descriptions/docs/site (the
  live model is monotonic HGB + isotonic; version history left as-is).
- About page now documents the model, scoring, inputs, data-quality safeguards, and auto-promotion.

All new ML safeguards are confined to the ingest/cron path — the live prediction/website path is
untouched (no latency impact). Email alerts go to `ido.the.cohen@gmail.com`.

## What v3.1-stable adds (on top of v3.0)

A large release: a physically-correct **monotonic risk model + continuous daily retraining**, **per-user saved zone overrides** on the researcher page, a **live-data accuracy pass** across the Shelters & Evac + Active Fires surfaces, and an **infrastructure overhaul** (cache durability, deploy reliability, a build-time typecheck gate) that closed two production-outage classes found during the work.

### Monotonic risk model (PROMOTED to production)
The shipped CalibratedRF (1,022 rows) had learned physically-backwards relationships — verified live: **wind anti-correlated** with risk, **humidity inverted** at the dry end, **KBDI dipping then saturating**, and a **dead EVI slider** (UI sent 0–5000 but the model's EVI is 0–1). Replaced with `backend/ml/train_monotonic.py`:
- `HistGradientBoostingClassifier(monotonic_cst=[0,1,1,-1,0,1])` over `[evi, air_temp_encoded, wind, humidity, elevation, kbdi]` (temp/wind/kbdi increasing, humidity decreasing; evi/elevation free), isotonic-calibrated.
- A **PDP physical-direction gate** (`validate_monotonicity`/`gate_passes`) — a candidate is REJECTED if any constrained feature points the wrong way.
- Tradeoff (honest): physics-correct but ~6pp lower in-distribution AUROC on the 2020 base; the continuous pipeline recovers accuracy as data accumulates. Live KBDI/humidity now move correctly; wind/temp are inert (data-limited, not inverted).
- Model metadata: `model_type: monotonic_hgb_isotonic`. Old model archived to `backend/ml/models/archive/`.

### Continuous retraining pipeline (entirely in GitHub — zero DB cost-risk)
- **Dataset in the repo**, not the DB: `backend/ml/training_data/california_2020_kbdi.csv` (committed base) + `california_daily.csv` (appended daily).
- `POST /api/internal/ml/ingest` (token-authed) pulls the day's FIRMS VIIRS detections + matched no-fire points, computes the 6 features via the live modules prod already uses, and RETURNS them (no DB write); a 55s time budget keeps it under the 90s gunicorn timeout.
- `backend/ml/retrain_and_gate.py` trains the monotonic candidate on base ∪ daily, applies a **physics-hard + metric gate**, archives + promotes on pass, appends `models/RETRAIN_LOG.md`.
- `.github/workflows/daily-retrain.yml`: daily ingest → append → gated retrain (DRY-RUN on schedule, promote only on manual dispatch with `promote=true`) → commit dataset (+ model on promote). 15 tests across the ML modules.

### Per-user saved zone overrides (researcher page)
- New `user_overrides` table (per user, per zone, 24h TTL, upsert-per-zone) + `POST/GET/DELETE /api/overrides`. risk_score+label frozen at save time. Expired rows pruned on read.
- UI: **"Save for 24 hours"** button (sliders stay transient until saved); **Reset this zone / Reset all zones**; sliders seed/reset to each zone's **live feature values** for all 4 zone types; **EVI slider fixed to 0–1**; color-drift-on-reload fixed (humidity consistency).
- **20-zone cap is a shared TOTAL across all 4 zone types** (enforced server-side); header shows `N/20 zones saved — Counties a · ZIP b · Neighborhoods c · Census Tracts d`; map legend notes the policy.

### Live-data accuracy pass
- **Evacuation zones**: split **orders vs warnings** in the header (was mislabelling warnings as orders); filter to genuinely-active — drop `**TEST**` records + zones not edited within 7 days (Cal OES retains stale/test zones); surface the real cause via `NOTES` + `EDIT_DATE` last-updated (the descriptive fields it used before are null upstream).
- **Shelters**: OPEN-only (live) + a 5-min refetch so a closing shelter drops off without a reload.
- **Active fires**: `/api/fire-perimeters` now shows only REAL active fires — `IncidentTypeCategory='WF'`, `FireOutDateTime IS NULL`, <100% contained, AND perimeter current within 14 days (`poly_DateCurrent`). Verified live: **77 → 7** (drops sub-acre fragments + non-fire dispatch records like `ASSIST`/`NEED FRE CODE`). Fire popup enriched with county/cause/managing-org/fire-id/type. **Total active fires** shown on the dashboard ("Active Fires — N active in California") + a Shelters & Evac fires banner.

### Infrastructure overhaul (closed two outage classes)
- **Cache durability** — root-caused a 13-day stale-feed freeze: `endpoint_cache.computed_at` was set only on INSERT (no `onupdate`), so it froze at first-insert and the freshness logic broke. Fixed: timestamp advances on every write; `_save_to_db` rolls back any dirty transaction first (silent-rollback was why calfire never persisted); `get_cached_data` now actually caches (entries carry `data`); `serve_cached` force-recomputes + logs any row past 4× its freshness window. Live feeds self-heal — a multi-day freeze can't recur.
- **Deploy reliability** — `.github/workflows/restart-after-backend-deploy.yml`: Render reports a deploy "live" but does NOT reliably restart gunicorn (old workers serve stale code — the deeper root cause of the stale feeds). On `backend/**` pushes this waits for the deploy then calls the Render **restart API** (which DOES swap the code; verified 77→7 at 75s). `RENDER_API_KEY` is a repo secret.
- **Typecheck gate** — the frontend had **no tsconfig**, so esbuild never type-checked and `nifcPerimeters is not defined` shipped and white-screened the app post-login. Added a lenient `frontend/tsconfig.json` + `frontend/scripts/typecheck-gate.cjs` wired into `npm run build` — fails the build on fatal runtime-crash codes (TS2304 cannot-find-name, use-before-decl, etc.), proven to catch the exact bug. ~100 pre-existing non-fatal type errors intentionally don't block (yet).

### Files touched in v3.1 (high level)
```
backend/ml/train_monotonic.py, retrain_and_gate.py            (NEW — monotonic model + gate)
backend/ml/training_data/california_2020_kbdi.csv             (committed base dataset)
backend/routes/overrides.py, ml_ingest.py                     (NEW — overrides API + ingest)
backend/routes/predict.py                                     (evac + fire active-only filters, fields)
backend/services/cache.py, models.py                          (cache durability + UserOverride)
backend/routes/shelters.py is unchanged; evac/shelter logic in frontend
frontend/src/components/research-page.tsx                     (overrides UI, header, EVI slider)
frontend/src/components/evacuation-routes.tsx                 (orders/warnings, fires banner, refresh)
frontend/src/components/GoogleRiskMap.tsx                     (Active Fires count)
frontend/tsconfig.json, scripts/typecheck-gate.cjs, package.json  (NEW — typecheck gate)
.github/workflows/daily-retrain.yml, restart-after-backend-deploy.yml  (NEW)
migrations/versions/...overrides + ttl + drop training_samples
```

### Operational notes (don't relearn the hard way)
- **After a BACKEND code change, verify it's actually live** (curl the changed behavior). The `restart-after-backend-deploy` workflow handles this automatically now, but if a change still doesn't appear, force it: `POST https://api.render.com/v1/services/srv-d71dltgule4c73cqkbj0/restart` (or `{"clearCache":"clear"}` to `/deploys`).
- **To bust a stuck live cache**: `DELETE FROM endpoint_cache WHERE cache_key IN ('evac_zones','fire_perimeters','calfire_incidents:false','shelters_ca')` — SAFE (NOT the forbidden `zone_risk_cache`). `history_*` rows are intentionally permanent.
- **Continuous-retrain build plans live OUTSIDE the repo** (`~/.firescope-plans/`) — never commit them (public CSUN repo).

---

## What v3.0-stable adds (on top of v2.9)

### New 4th alert channel — wildfires in your county
- `alerts-fires.yml` cron (`*/10 * * * *`) → `POST /api/internal/alerts/fires`.
- Per-county bundling: one email per county that has active CAL FIRE incidents containing a saved location (never mixes counties).
- New model column `notification_preferences.fire_alerts_enabled` (opt-in, default FALSE), auto-migrated via `_ensure_notification_pref_schema` on boot.
- Change-driven dedup: SHA-256 of per-fire fingerprint `(UniqueId, IsActive, 10pct-containment-bucket, 100-acre-bucket)`.
- One-final-"Fully contained"-email-then-silence: `fire_closed:<UID>` marker in `alert_activity` permanently excludes a fire from future bundles for that user.
- Email body uses a "View updated fire perimeters on map" CTA button (static maps were tried then dropped — see commit history `678ecd0`).
- "Other major active fires in California" context section for ≥5000-acre fires outside the user's counties, labeled "Not near your saved locations."

### Universal one-click email unsubscribe (all 4 channels)
- RFC 8058 `List-Unsubscribe` + `List-Unsubscribe-Post` headers → native Gmail/Apple unsubscribe button.
- 3-link footer fallback (this channel / all / manage preferences).
- Public token-authed endpoint `GET|POST /api/notifications/unsubscribe?u=&c=&t=`, token = `HMAC-SHA256(SECRET_KEY, "unsub:<user>:<channel>")[:24]`.
- `c=all` flips `opted_in` + `email_enabled` + every channel toggle off.

### Breaking-news pipeline cleanup
- `_clean_nws_title` — strips "issued … by NWS <office>", appends extracted CA counties + expiry.
- `_extract_ca_counties` — validates against the 58-county list, walks trailing sub-sequences ("Eastern Lassen" → "Lassen").
- Per-user CA-county filter on NWS articles (users with no saved locations get the statewide feed).
- `_dedupe_news_articles` — two-pass: exact (source, title) + cross-source same-fire.
- `_build_fire_status_lookup` + `_live_summary_for` + `_enrich_title_with_containment` — overwrite stale ingested titles/summaries with live CAL FIRE numbers.

### Map + misc
- `/api/fire-perimeters` now drops explicit-100%-contained fires AND always prefers CAL FIRE containment over stale NIFC.
- High-risk alerts capped at 20 locations (`HIGH_RISK_MAX_LOCATIONS_PER_EMAIL`) with truncation disclosure.
- History page distinguishes loading vs loaded-empty → "No fire perimeters recorded for this year."
- Email shell is Gmail-bulletproof (pure `<table>`, no structural `<div>`, hex colors, `background-color` not shorthand, per-cell font-family, HTML-comment anti-trim marker, jsDelivr-hosted PNG markers).
- New env: `MAPBOX_PUBLIC_TOKEN` on Render.
- 34 regression tests in `tests/test_email_render.py`.

### Files touched in v3.0
- `backend/routes/internal_alerts.py` (all alert senders + crons + helpers)
- `backend/routes/notifications.py` (public unsubscribe endpoints)
- `backend/routes/predict.py` (`_compute_nifc_perimeters` containment filter)
- `backend/models.py` + `backend/app.py` (`fire_alerts_enabled` column + auto-migration)
- `frontend/src/components/notification-settings.tsx` (4th channel toggle, bell-icon removal)
- `frontend/src/components/history.tsx` (empty-year state)
- `frontend/src/services/AuthService.ts` (`fire_alerts_enabled` type)
- `frontend/public/email-icons/*.png` (shelter + user-location markers, jsDelivr-served)
- `.github/workflows/alerts-fires.yml` (new cron)
- `tests/test_email_render.py` (34 tests)

---

## What v2.9-stable adds (on top of v2.8)

### Canonical NFDRS 5-tier risk model

The v2.8 release shipped a custom 9-tier label scale (Catastrophic / Critical / Severe / Extreme / Very High / High / Elevated / Guarded / Low) that didn't match the agency advisories users see elsewhere. Replaced with the standard **National Fire Danger Rating System (NFDRS)** 5-tier scale, equal 20% bands:

| Tier | Range | Hex | RGBA polygon |
|---|---|---|---|
| Extreme   | 80–100% | `#7f1d1d` | `[127,29,29,200]` |
| Very High | 60–80%  | `#dc2626` | `[220,38,38,180]` |
| High      | 40–60%  | `#f97316` | `[249,115,22,160]` |
| Moderate  | 20–40%  | `#facc15` | `[250,204,21,140]` |
| Low       | 0–20%   | `#22c55e` | `[34,197,94,120]`  |

**Single source of truth chain (everything reads from these):**

1. `frontend/src/lib/riskTiers.ts` — `RISK_TIERS_DESC`, `RISK_TIERS_ASC`, `riskRgba(score)`, `tierForScore(score)`.
2. `backend/ml/inference.risk_label(score)` — emits the label on every `/predict` and `/predict/batch` response.
3. `backend/routes/locations._TIER_THRESHOLDS` — `_label_for(pct)` fallback used by `/me/locations/<id>/risk-by-all-zones` and the alert cron.
4. `backend/services/email/renderer._risk_level_from_score` and `_risk_badge_color` — match the 5-tier scale for any template that ships through that module.
5. `frontend/src/components/GoogleRiskMap.labelColor` — 5-case switch keyed on the canonical labels.

Wired through every polygon overlay (`CountyRiskOverlay`, `ZipCodeRiskOverlay`, `NeighborhoodRiskOverlay`, `CensusTractRiskOverlay`, `research-page` UnifiedResearchOverlay) so the chip color on a clicked feature is always identical to the polygon underneath.

### Shelters & Evacuation page rebuild

- Smooth ref-based `GoogleMapsOverlay` (no more canvas flicker on zoom or layer toggle).
- Shelters filtered to **OPEN-only**, defensive CA bounding-box filter on top of the server-side `state=CA` filter.
- Three independent click popups (shelter / evac zone / fire perimeter), each with the matching info — fire clicks no longer surface evac-zone copy.
- Each popup is a centered card anchored at top-center of the map (same UX pattern as the dashboard's `GoogleRiskMap`), close on X / scrim / ESC.
- **0/N status banners** always rendered above the map (active evac orders + open shelters), with "Show on map" buttons that fit bounds to the matching layer.
- Shared `<ShelterEvacLegend />` floating top-right of the map + the canonical `<MapLegend />` rendered as a card directly below.

### Research-page shelter overlay

- New researcher-only toggle (default OFF) — literal red/green switch with ON/OFF labels rendered via inline styles so no UI library reset can repaint it white.
- When ON: all 8,014 CA shelters rendered as the same `🏃` / `🏠` / `🏛️` emoji-in-colored-circle icons the Shelters & Evac page uses. No FIRMS-style heatmap.
- Click a shelter pin → centered info card opens AND the "Selected shelter" block in the left sidebar populates with the full metadata (status, address, capacity, accessibility, generator, Open in Google Maps).
- New `<MapLegend />` card below the map, identical to the Shelters & Evac legend, plus the 5-tier risk-zone ladder.

### Alerts — county-match + fire-pickable + shelter-opened

- **Evac trigger** is now two-tier: polygon containment first (life-safety wording), county match second (heads-up wording). Saved location in LA County gets an alert when LA County has any active CalOES zone, even if the polygon doesn't overlap the saved point.
- **Shelter-opened sub-channel** folded into the 10-min evac cron — newly OPEN shelters in any county containing a saved location fire one batched email per (user × cron-tick), capped at 10 shelters per email so the first opt-in doesn't flood.
- **Fire perimeter popups** on the Shelters & Evac map are now clickable + open a fire-specific card (containment tier chip, acres, county, discovered date, cause, managing org, NIFC fire ID) — used to be `pickable:false`.
- **Cron self-call replaced** with `services.cache.get_cached_data(...)` — in-process read of the same 3-tier cache the public endpoints use, no HTTP hop, no gunicorn self-deadlock. Evac cron response dropped from 20–90s timeouts to 0.5–5s.
- **Alert emails** now lead with a 56px centered FireScope logo on its own line (was a 28px inline element), urgency copy + tier labels follow the 5-tier scale (`HIGH_RISK_THRESHOLD = 0.60` = Very High and above).

### Operations & hygiene

- **`scripts/refresh-zone-cache.sh`** — the SAFE way to re-warm the four zone caches. Hits each endpoint sequentially and bails on the first non-200. Runbook entry above the v2.8 verify block documents that direct `DELETE FROM zone_risk_cache` is forbidden (it caused a pool-exhaustion outage on 2026-05-25 — see commit `2ea9a44`).
- **DB pool bumped** to `pool_size=20, max_overflow=30, pool_pre_ping=True, pool_recycle=300` in `backend/config.py`. Worst-case cold-cache compute storm can no longer starve `/login` or `/health`.
- **Top nav z-index** bumped to `z-[100]`; research page's in-map navbar lowered to `zIndex:40` so users can always click through to Dashboard / News / etc even when the navbar is up.
- **About page** refresh: alerts system card, infrastructure card, custom-domain link, updated ML model copy.

### Files touched in v2.9

```
README.md
docs/SESSION_HANDOFF.md                            (this file)
backend/config.py                                  (DB pool 20+30 + pre_ping + recycle)
backend/ml/inference.py                            (5-tier risk_label)
backend/routes/locations.py                        (5-tier _TIER_THRESHOLDS)
backend/routes/internal_alerts.py                  (county match + shelter-opened + direct cache reads + fire pickable + logo + 5-tier subjects)
backend/routes/predict.py                          (no functional change)
backend/services/cache.py                          (NEW get_cached_data helper)
backend/services/email/renderer.py                 (5-tier templates)
frontend/src/lib/riskTiers.ts                      (NEW canonical 5-tier source of truth)
frontend/src/components/centered-info-card.tsx     (dashboard top-center anchor pattern)
frontend/src/components/map-legend.tsx             (NEW shared full legend)
frontend/src/components/shelter-evac-legend.tsx    (still here; floating top-right legend)
frontend/src/components/evacuation-routes.tsx      (smooth overlay, OPEN-only, 3 popups, 0/N banners)
frontend/src/components/research-page.tsx          (shelter toggle, sidebar info, legend, ZoomTracker removed)
frontend/src/components/GoogleRiskMap.tsx          (5-tier labelColor)
frontend/src/components/dashboard.tsx              (5-tier toRiskLevel)
frontend/src/components/my-locations.tsx           (5-tier colorForLabel)
frontend/src/components/saved-locations-widget.tsx (5-tier colorForLabel + dotForLabel)
frontend/src/components/notification-settings.tsx  (5-tier copy, 'Coming soon' badges dropped)
frontend/src/components/CountyRiskOverlay.tsx, ZipCodeRiskOverlay.tsx, NeighborhoodRiskOverlay.tsx, CensusTractRiskOverlay.tsx  (riskRgba)
frontend/src/components/risk-map.tsx               (5-tier in-page legend)
frontend/src/components/settings-page.tsx          (About page refresh)
frontend/src/App.tsx                               (top nav z-[100] + ?page= deep-link bootstrap)
scripts/refresh-zone-cache.sh                      (NEW safe cache refresh)
```

### Verify the v2.9 stack is healthy

```bash
# 1. Polygon color matches popup chip color
curl -s https://firescope-api.onrender.com/api/research/risk-by-county \
  | python3 -c "import json,sys; d=json.load(sys.stdin)['counties']; \
                print('LA:', d['Los Angeles']['risk_score'], '->', d['Los Angeles']['label'])"
# Same label should appear in /me/locations/<id>/risk-by-all-zones .county.label
# and in the chip rendered by GoogleRiskMap.labelColor — bit-identical hex.

# 2. Cron endpoints respond fast (direct cache reads, no HTTP hop)
TOKEN=$INTERNAL_CRON_TOKEN
for path in high-risk breaking-news evacuation; do
  curl -s -X POST "https://firescope-api.onrender.com/api/internal/alerts/$path" \
    -H "X-Internal-Token: $TOKEN" \
    -w "$path  HTTP=%{http_code}  %{time_total}s\n" -o /dev/null
done
# Expect <2s for high-risk and breaking-news, <5s for evacuation when warm.

# 3. Safe cache refresh path
bash scripts/refresh-zone-cache.sh
# Never DELETE FROM zone_risk_cache; — that's how we caused the
# 2026-05-25 outage.
```

---

## What v2.8-stable adds (on top of v2.7)

### Custom domain + production email pipeline

1. **`firescope.dev`** purchased on Porkbun, DNS pointed at Netlify (`ALIAS @ → apex-loadbalancer.netlify.com`, `CNAME www → firescope.netlify.app`). Both apex and `www` serve HTTPS via Let's Encrypt; `www` 301s to apex.
2. **Resend on the domain** — `alerts@firescope.dev` verified with DKIM TXT + SPF TXT + SPF MX records in Porkbun DNS. Render env now carries `RESEND_API_KEY`, `SENDER_EMAIL`, `SENDER_NAME`, `EMAIL_PROVIDER=resend`.
3. **`flask db upgrade` on every deploy** — Render's `preDeployCommand` runs it before traffic shifts. A `backend/__init__.py` sys-path shim makes `from models import db` resolve both when the gunicorn `startCommand` runs from `backend/` (uses `rootDir`) and when `flask db upgrade` runs from project root during preDeploy (where `rootDir` is ignored). Failed migrations roll the deploy back automatically.

### Alerts system — three pipelines end-to-end

| Channel | Endpoint | GHA cron | Cadence | Per-event behavior |
|---|---|---|---|---|
| **High Risk Zone** | `POST /api/internal/alerts/high-risk` | `alerts-high-risk.yml` | `*/30 * * * *` | Email when any of the user's saved locations crosses tier 0.70 (High) across any of the 4 zone types. Body lists county / ZIP / neighborhood / census tract risk per location. |
| **Breaking Fire News** | `POST /api/internal/alerts/breaking-news` | `alerts-breaking-news.yml` | `0 * * * *` | Up to 8 newest `is_breaking=true` articles since the user's last news send. Source: `news_articles` table (NWS Red Flag Warnings + GNews feed). |
| **Evacuation** | `POST /api/internal/alerts/evacuation` | `alerts-evacuation.yml` | `*/10 * * * *` | Ray-casting PIP of each saved location against CalOES active zones. One email per (user × zone). Body: zone name, county, `CRITICAL_INFO`, `PUBLIC_INFO`, plus the 3 nearest **open** shelters by haversine. Red banner for ORDER, amber for WARNING. |

Auth on all three: `X-Internal-Token` header compared against the `INTERNAL_CRON_TOKEN` env var (stored both on Render and as a GitHub Actions repo secret). Endpoints `401` on missing/wrong token.

**Dedup model.** `alert_activity.state_signature` is a SHA-256 hash of the alert state. The cron skips re-sending only when the signature is unchanged:

- High-risk: `(tier_bucket, sorted_at_risk_location_ids)` — a tier jump or a new at-risk location both produce a fresh hash and re-fire.
- Breaking news: sorted article IDs in the current batch — no new article = no email.
- Evacuation: `evac:{ZONE_ID}` — each new active zone triggers exactly one email per affected user, never repeats for the same zone.

**Perf short-circuit on quiet days.** When CalOES has zero active zones the evac cron returns immediately without scanning users or fetching the 8014-row shelters payload — drops the response from ~20 s to ~200 ms.

### Single source of truth for risk numbers

The map's cached zone-risk data (`/api/research/risk-by-county` + `/api/research/risk-by-zone/<type>`) is now the canonical risk for every surface on the site:

4. **`backend/data/zone_resolver.py`** — pure-Python ray-casting PIP against the boundary GeoJSON files; resolves (lat, lon) → county / ZIP / neighborhood / census tract. CA county polygons come from `backend/data/boundaries/counties.json` (TIGER-derived, 416 KB).
5. **`backend/routes/research.get_cached_zone_risk(zone_type, zone_id)`** — internal lookup that hits the same `_zone_risk_cache` chain the public endpoints serve from. Memory → Postgres → fresh compute fallback. Microseconds on hit.
6. **`GET /api/me/locations/<id>/risk-by-all-zones`** — for a saved location, returns the cached risk for all four zone types in one shot. Lazily resolves and persists the four zone IDs onto `user_locations` (`county_fips`, `zip_code`, `neighborhood_id`, `census_tract_id`).
7. **`GET /api/me/locations?include=risk`** — inlines the four-zone risk on every row, **eliminating the dashboard's risk-fetch waterfall** (badge + 'My Locations' widget + 7-day chart now render with the locations list, ~3× faster than the pre-1B parallel-per-location fetch).

### Frontend — alerts UI + zone-aware risk display

8. **`notification-settings.tsx` full rewrite** — strips the localStorage shim, slider, blackout / pause-until / phone fields. Down from 548 → 280 lines. Master switch + three channel toggles + contact-email override, wired to `GET/PUT /api/me/notifications`. The High Risk toggle is gated by saved-location count: enabling it with zero locations pops a Dialog with a clickable "location" link that switches the settings tab to Locations.
9. **`my-locations.tsx`** — zone-aware risk display. Pill selector (Counties / ZIP / Neighborhood / Census Tract) drives which zone's risk shows on every card; defaults to county.
10. **Dashboard widgets follow the map's zone selector.** Lifted `GoogleRiskMap`'s zone dropdown to Dashboard state — changing it now also re-renders the "Current Risk Level" badge, the "My Locations" sidebar widget, and the 7-Day Forecast baseline against whichever zone you picked. Contextual notes appear when you go off Counties (grey note for saved-location users, amber note for default-LA users since we can't resolve ZIP/neighborhood/tract without a saved point).
11. **`saved-locations-widget.tsx` + `risk-chart.tsx` + dashboard badge** all moved off `/predict` / `/predict/batch` and onto the cached zone data — the badges, the sidebar list, the chart's day-0 baseline, the side panel on the Locations page, and the alert email body all show **bit-identical numbers** for the same zone.

### Hygiene

12. **680 lines of orphan dead code removed.** `FirePerimetersLayer.tsx`, `map-placeholder.tsx`, `settings-panel.tsx`, `PredictionPanel.tsx`, `ui/PredictionConditionCard.tsx` — verified via grep + GitNexus audit (including dynamic imports). Build still green.

### Files touched in v2.8

```
README.md
docs/SESSION_HANDOFF.md            (this file)
render.yaml                        (preDeployCommand)
backend/__init__.py                (sys.path shim)
backend/models.py                  (NotificationPreference channel toggles, UserLocation zone IDs, AlertActivity.state_signature)
backend/data/zone_resolver.py      (NEW — pure-Python PIP)
backend/data/boundaries/counties.json  (NEW — CA county polygons)
backend/routes/research.py         (get_cached_zone_risk)
backend/routes/locations.py        (/risk-by-all-zones + ?include=risk)
backend/routes/notifications.py    (channel toggles in serialize/parse, opted_in handler)
backend/routes/internal_alerts.py  (NEW — the cron-triggered dispatcher for all 3 channels)
frontend/src/services/AuthService.ts  (NotificationPreference shape)
frontend/src/components/notification-settings.tsx  (full rewrite)
frontend/src/components/my-locations.tsx           (zone-aware)
frontend/src/components/saved-locations-widget.tsx (cached lookup, inlined risk)
frontend/src/components/risk-chart.tsx             (cached baseline, follows zoneKey)
frontend/src/components/GoogleRiskMap.tsx          (controlled zoneLevel)
frontend/src/components/dashboard.tsx              (lifted zone state, contextual notes)
.github/workflows/alerts-high-risk.yml      (NEW — every 30 min)
.github/workflows/alerts-breaking-news.yml  (NEW — hourly)
.github/workflows/alerts-evacuation.yml     (NEW — every 10 min)
migrations/versions/b9c0d1e2f3a4_alert_channels_and_location_zone_ids.py  (NEW)
migrations/versions/c0d1e2f3a4b5_alert_state_signature.py                 (NEW)
scripts/predeploy.sh                (helper for Render preDeploy)
```

### Runbook — DO NOT manually clear zone_risk_cache

**Forbidden:** `DELETE FROM zone_risk_cache;` or any psql/SQLA invalidation of those four rows. It causes a thundering-herd recompute storm that exhausts the SQLAlchemy pool and looks like a full outage from the user side (`/health` and `/login` block behind 30-second pool timeouts while gunicorn workers wait for free connections).

**Allowed instead:**

```bash
bash scripts/refresh-zone-cache.sh
```

That script hits each `/risk-by-*` endpoint sequentially (not in parallel), waits for each compute to finish before triggering the next, and bails on the first failure. Once it finishes the cache is warm; user requests serve from it instantly.

If you really need to drop the cached payloads (schema change, label scheme change), run the refresh script **first** so the new compute is already running, then invalidate — that way no user ever sees a cold-cache request.

The DB pool was bumped to `pool_size=20, max_overflow=30, pool_pre_ping=True, pool_recycle=300` in `backend/config.py` so a single cold zone won't starve everyone, but the script discipline is the durable fix — don't rely on the pool ceiling alone.

### Verify the v2.8 alerts stack is healthy

```bash
# 1. Domain + SSL
curl -sI https://firescope.dev | head -1
# → HTTP/2 200

# 2. Resend domain verified
# Visit https://resend.com/domains — firescope.dev should be green.

# 3. Cron endpoints respond (replace TOKEN with the INTERNAL_CRON_TOKEN secret)
for path in high-risk breaking-news evacuation; do
  curl -s -X POST "https://firescope-api.onrender.com/api/internal/alerts/$path" \
    -H "X-Internal-Token: $TOKEN" \
    -w "$path  HTTP=%{http_code}  %{time_total}s\n" -o /dev/null
done

# 4. GHA workflows scheduled + last runs
for wf in alerts-high-risk.yml alerts-breaking-news.yml alerts-evacuation.yml; do
  echo "--- $wf ---"
  gh run list --workflow=$wf --limit 2
done

# 5. Risk numbers consistent across map ↔ side panel ↔ alert email
curl -s https://firescope-api.onrender.com/api/research/risk-by-county \
  | python3 -c "import json,sys; d=json.load(sys.stdin)['counties']; print('LA:', d['Los Angeles']['risk_score'], d['Los Angeles']['label'])"
# Saved-location lookup for the same county should produce the same risk_score:
# curl -H "Authorization: Bearer $JWT" \
#   https://firescope-api.onrender.com/api/me/locations/<id>/risk-by-all-zones | jq '.county'
```

---

## What v2.7-stable adds (on top of v2.6)

### Site-wide performance overhaul

The single largest perf work in the project's history. After v2.7 every zone-risk endpoint returns in < 1 s, and 11 of 16 public endpoints clear 500 ms.

1. **Universal `endpoint_cache`** — DB-backed (Postgres) 3-tier cache (memory → Postgres → live), single-flight compute, ETag/304, and pre-compressed **Brotli** bodies. Survives Render redeploys, so a cold container still serves cached payloads at the first request instead of recomputing the 60–150 s zone-risk pipeline. Applied to 7 public endpoints (`fire-perimeters`, `evacuation-zones`, `shelters`, `calfire/incidents`, `news`, history endpoints, and the 4 zone-risk endpoints via the older `_zone_risk_cache` integration).
2. **Permanently warmed historical data** — `backfill-history.yml` is a one-time `workflow_dispatch` action that hydrates every year of `history/perimeters` and `history/dins` into `endpoint_cache`. The daily cron no longer wastes upstream quota re-warming immutable historical years (only fire-perimeters / evacuation-zones / shelters / news now get daily re-warmed).
3. **Single-flight compute** — concurrent requests for the same zone now share one computation instead of stampeding the slow path.
4. **Self-healing legacy cache entries** — `_serve_from_entry` detects the older `{data, expires}` cache format and rebuilds the new `body/etag` form in place (was 500ing on `KeyError: 'body'` for any cache row written before the format migration).
5. **Weak ETag matching** — survives Cloudflare/Render edge rewriting strong→weak with the `:br` suffix, so 304s actually fire instead of devolving to full 200s.
6. **orjson + per-endpoint `Cache-Control`** — large GeoJSON payloads serialize 2-3× faster.

### Frontend polish

7. **Air temperature in Fahrenheit** across all zone popups (Dashboard map, Risk Map, Research page sliders). The model still takes Kelvin internally; the UI converts at the display boundary.
8. **NaN fix in zone popups** (`.lst → .air_temp_encoded`) plus the v2.6 humidity and KBDI rows surface in the popup with correct labels.
9. **Zone-overlay flicker eliminated** — overlay create/update split + ref-stable click handlers on the Dashboard map.

### Operations

10. **GHA daily pre-warm cron** (`daily-prewarm.yml`, `0 6 * * *` UTC) hits the 4 zone endpoints + tile caches every morning so the first user after the Render cache rolls always gets the warm path.
11. **CI auto-sync** of `main → domain-deployment` runs on every push to main (`sync-domain-deployment.yml`). Never force-push to `domain-deployment` manually.
12. **`render.yaml` gunicorn timeout** bumped to 90 s so cold zone recomputes can complete (subsequent requests are served from cache).
13. **`data_quality` flag** on every zone payload + frontend "approx" badge when IDW fallbacks are in play.

### Files touched in v2.7

```
README.md
docs/SESSION_HANDOFF.md           (this file)
backend/models.py                  (endpoint_cache, feature_cache_kbdi tables)
backend/routes/research.py         (universal cache integration, single-flight, ETag)
backend/routes/predict.py          (calfire/incidents, fire-perimeters cache)
backend/routes/history.py          (one-shot backfill route, dins cache-key fix)
backend/routes/shelters.py         (10min DB / 5min memory freshness)
backend/routes/news.py             (endpoint_cache)
backend/ml/inference.py            (6-arg signature)
frontend/src/components/risk-map.tsx, GoogleRiskMap.tsx, research-page.tsx
frontend/src/components/dashboard.tsx
.github/workflows/daily-prewarm.yml, backfill-history.yml
migrations/versions/...endpoint_cache, feature_cache_kbdi
render.yaml
```

### Verify the v2.7 stack is healthy

```bash
# Health
curl -s https://firescope-api.onrender.com/health
# → {"status":"ok"}

# All 4 zone endpoints — should each return 200 in <1s when cache is warm
for path in "research/risk-by-county" "research/risk-by-zone/zip-codes" \
            "research/risk-by-zone/neighborhoods" "research/risk-by-zone/census-tracts"; do
  curl -s -o /dev/null -w "$path  HTTP=%{http_code}  %{time_total}s\n" \
       --max-time 30 "https://firescope-api.onrender.com/api/$path"
done

# DINS with year (was the cache-key-too-long endpoint pre-v2.7)
curl -s -o /dev/null -w "dins  HTTP=%{http_code}  size=%{size_download}B  %{time_total}s\n" \
     "https://firescope-api.onrender.com/api/history/dins?year=2024"

# Daily cron last run
gh run list --workflow=daily-prewarm.yml --limit 3
```

---

## Predecessor releases

| Tag | Date | Headline |
|---|---|---|
| **v3.0-stable** | 2026-05-28 | 4th alert channel (wildfires in your county) + universal one-click unsubscribe + breaking-news cleanup + fire-perimeter auto-retire + Gmail-bulletproof email shell |
| **v2.9-stable** | 2026-05-25 | NFDRS 5-tier risk model unified across map / popup / badge / legend / alert email + Shelters & Evac rebuild (smooth overlay, OPEN-only, centered popups, 3 click types) + research-page shelter overlay + county-match evac + shelter-opened sub-channel + direct in-process cache reads in the cron |
| **v3.0-stable** | 2026-05-28 | 4th alert channel (wildfires in your county, per-county bundling, change-driven dedup, final-contained-then-silent) + universal one-click unsubscribe (RFC 8058 + per-channel + token endpoint) + breaking-news cleanup (NWS title cleaning, per-user county filter, cross-source dedupe, live containment enrichment + summary override) + fire-perimeter map auto-retires 100%-contained fires + high-risk 20-location cap + history empty-year state + Gmail-bulletproof email shell (this section) |
| **v2.8-stable** | 2026-05-25 | Full alerts system (3 channels) + custom domain `firescope.dev` + Resend email + cached-zone single source of truth across map / badge / widget / email |
| **v2.7-stable** | 2026-05-21 | Site-wide perf overhaul — 16 endpoints under 1 s, 11 under 500 ms |
| **v2.6-v2-merged** | 2026-05-20 | Sania's calibrated KBDI random forest + KBDI slider + SHAP attribution charts + spatial-block CV |
| **v2.5-inputs-only** | 2026-05-20 | Real EVI (GEE) + real elevation (USGS 3DEP) + per-tile DB cache + IDW safety net for cold-tile fetches |
| **v2.4-stable** | 2026-05-20 | Self-healing `sync-domain-deployment` workflow + dropped news-sourced fire-perimeter circles (polygon-only) |
| **v2.3-stable** | 2026-05-09 | Real per-year DINS from CAL FIRE `POSTFIRE_MASTER_DATA_SHARE`, per-fire damage breakdown, About-page provenance honesty pass |
| **v2.2-stable** | 2026-05-09 | Shelters & Evacuation page rewrite (CalOES source) + active `CA_EVACUATIONS_PROD` zones with always-visible pins |

Older tag annotations (`git tag -l --format='%(refname:short)  %(subject)'`) carry the per-release detail.

---

## How to resume

Fresh-session prompt:

> "Let's continue working on FireScope at `~/geo_info_data_visualization`. Read `docs/SESSION_HANDOFF.md` for the v2.7-stable state and the next-up queue, then start on the top item."

### Local dev (one-line each)

```bash
# Backend
cd backend && source .venv/bin/activate && python app.py

# Frontend (separate terminal)
cd frontend && VITE_API_URL=http://localhost:5000/api npm run dev
```

### Production deploy

Push to `main`. CI auto-syncs `domain-deployment`, Netlify auto-builds. No manual deploys.

Force-rebuild Netlify (rare — clears edge cache):

```bash
netlify api createSiteBuild --data '{"site_id":"4d02944f-31ae-486b-a273-56dfe3d5016b","clear_cache":true}'
```

Manual Render redeploy (rare) — uses the authenticated API; `RENDER_API_KEY` is a repo secret / your
local env, never committed:

```bash
curl -X POST "https://api.render.com/v1/services/srv-d71dltgule4c73cqkbj0/deploys" \
  -H "Authorization: Bearer $RENDER_API_KEY" -H "Content-Type: application/json" -d '{}'
# add '{"clearCache":"clear"}' to force a clean build; or .../restart to swap workers in place
```

---

## Next up — queue (priority order)

### 1. Per-zone independent overrides (researcher page) — ✅ DONE in v3.1-stable
Shipped: per-user 24h-TTL saved overrides at all 4 zone levels, "Save for 24 hours" button, reset this/all zones, 20-zone shared total cap, EVI slider scale fix. See the v3.1 section above. (Email-digest real-risk join — orig step 13 — remains future work.)

<details><summary>original v2.2 spec (for reference)</summary>

- State: `zoneOverrides: Map<string, {evi, lst, wind, humidity, elevation, kbdi}>`
- Researcher clicks a zone → sliders show that zone's saved snapshot (or live defaults)
- Adjusting sliders only affects the selected zone's risk color
- Multiple zones may carry independent overrides simultaneously
- **Where:** `frontend/src/components/research-page.tsx`
</details>

### 2. FIRMS hotspots as polygon zones (not circles)
Convert each FIRMS point into a small polygon sized by FRP (fire radiative power). Use `GeoJsonLayer` with generated polygons instead of `ScatterplotLayer` dots.

- **Where:** `frontend/src/components/FIRMSMap.tsx`

### 3. Surface evacuation zones on the other maps
Zones currently render only on the Shelters & Evacuation page. Add an opt-in "Show evacuation zones" toggle on the Dashboard `GoogleRiskMap` and `risk-map` so users see active orders without leaving the page.

### 4. "Find shelters near me" geolocation flow
One-click "Show 10 nearest shelters to my current location":
- `navigator.geolocation` → coords
- Haversine sort over the 8,014 shelters (client-side is fine at this size)
- Highlight 10 nearest with a different icon / list view
- Each row keeps the Route / Open-in-Google-Maps actions

### 5. Persistent route memory
Last route target → `localStorage` so reload restores the polyline.

### 6. Delete dead static `POSTFIRE_MASTER_DATA_trimmed.geojson` (~8 MB)
`frontend/public/Data/POSTFIRE_MASTER_DATA_trimmed.geojson` is still in the tree but no longer referenced — the History page fetches DINS from `/api/history/dins?year=YYYY`. Removing it shaves 8 MB off every Netlify deploy.

```bash
grep -rn POSTFIRE_MASTER_DATA_trimmed frontend/src/ backend/   # verify empty
git rm frontend/public/Data/POSTFIRE_MASTER_DATA_trimmed.geojson
```

### 7. Fix `evacuationZones` mock array (cleanup)
`frontend/src/components/evacuation-routes.tsx` ~line 25 still has the Zone A / Zone B mock array inside a commented-out grid. Delete or repurpose.

### 8. Polygon click priority over centroid pin
At zoom 13+, both the polygon and the centroid pin are pickable. Either suppress the pin at high zoom or merge the click handlers so the same tooltip opens regardless.

### 9. Email digest real risk scores
`backend/services/email/sender.py:189` currently stubs `risk_score=0, risk_level="N/A"` per monitored area in daily/weekly digests. Replace with a `get_zone_risk(scope, zone_id)` helper that's the single source of truth used by both digest and Research page. (Tracked in the same local-only plan as item #1 above.)

---

## Architecture reminders (don't break these)

- **Single `GoogleMapsOverlay` per map.** Multiple overlays = multiple canvases = click blocking.
- **ML model** loads once at startup via `_ensure_loaded()` in `backend/ml/inference.py` — never per-prediction. Now a 6-arg signature; do not call with 5.
- **Push to main, CI auto-syncs `domain-deployment`.** The workflow `sync-domain-deployment.yml` handles this. Never force-push `domain-deployment`.
- **Shelters page bottom-up layer order:** zone polygons → fire perimeters → shelter clusters → zone centroid pins. Don't reorder without thinking through what gets hidden.
- **Cal OES feed is "active only".** Cleared zones drop off the upstream rather than persisting with "All Clear".
- **`endpoint_cache` payload format** is `{body, body_br, etag, content_type, computed_at}`. The older `{data, expires}` shape will be self-healed on first read after v2.7, but new writes must produce the new shape — never write a raw payload into `endpoint_cache` without going through `_build_cache_entry`.
- **Air temperature display unit** is Fahrenheit in the UI, Kelvin (via `air_temp_encoded = (°C + 273.15) / 0.02`) in the model. Convert at the render boundary, not anywhere else.

---

## Useful endpoints reference

| Endpoint | What |
|---|---|
| `GET /health` | Liveness — `{"status":"ok"}` |
| `GET /api/shelters?state=CA` | 8,014 CA shelters (CalOES mirror), 10 min DB / 5 min memory cache |
| `GET /api/evacuation-zones` | Active CA orders/warnings (Cal OES), 60 s cache |
| `GET /api/fire-perimeters` | NIFC + CAL FIRE active CA fire perimeters, 3 min cache |
| `GET /api/calfire/incidents` | CAL FIRE active-incident list, `endpoint_cache`-backed |
| `GET /api/history/perimeters?year=YYYY` | Per-year CAL FIRE historical perimeters, permanently warmed |
| `GET /api/history/perimeters/years` | Available year list |
| `GET /api/history/dins?year=YYYY` | CAL FIRE DINS structure damage 2013→present, permanently warmed |
| `GET /api/news` | Allowlisted fire news feed, daily-warmed |
| `POST /api/predict-custom` | Per-zone risk recompute with overrides (6 features) |
| `POST /api/predict` | Lat/lon risk lookup |
| `GET /api/research/risk-by-county` | County risk payload (cached) |
| `GET /api/research/risk-by-zone/<zone>` | `zip-codes` / `neighborhoods` / `census-tracts` risk payloads |
| `GET /api/research/boundaries/<name>` | Static boundary GeoJSON (no `counties` — counties geometry rides on `risk-by-county`) |
| `GET /api/research/fire-data` | (Researcher/Admin) FIRMS hotspots |
| `GET /api/research/risk-grid` | (Researcher/Admin) Grid risk recompute |
| `POST /api/login` / `POST /api/register` | JWT auth |
