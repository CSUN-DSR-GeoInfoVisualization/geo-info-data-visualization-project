<div align="center">

# FireScope

**See California wildfire risk before it's news.** An interactive platform that fuses satellite, fire-agency, weather, and evacuation feeds into one live map — with a regional wildfire risk model and four opt-in email alert channels.

[**Live site → firescope.dev**](https://firescope.dev) · [Architecture](docs/ARCHITECTURE.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

![live](https://img.shields.io/badge/live-firescope.dev-2d6cdf) [![app](https://img.shields.io/badge/app-4.1_development-2e8b57)](CHANGELOG.md) ![risk model](https://img.shields.io/badge/live_model-v4.0-b45309) ![license](https://img.shields.io/badge/license-MIT-555) ![CSUN](https://img.shields.io/badge/CSUN-ARCS_senior_project-c8102e)

</div>

---

FireScope aggregates open-source wildfire data from government agencies, satellite systems, and news
providers into a single interactive dashboard for California — risk zones, live and historical fire
perimeters, evacuation orders, and emergency shelters on one deck.gl map. The **v4.0** grid ranks local wildfire risk using weather, vegetation,
terrain, human activity and lightning. Four opt-in email channels cover changes near saved locations.

### App 4.1 development

The [4.1 research plan](docs/research/app-4.1.md) asks which locations to prioritize each morning and
whether weather improves on historical fire reports. In a July 2025 replay, adding terrain and hourly
lightning gained 11 discovery matches with one archive and lost five with another. The live model stays
at v4.0. The next tests focus on places without previous reports, fuel observation timing and satellite coverage.

- [Experiment registry](docs/research/lessons-and-test-registry.md) covers the December experiments through D.spatial158.
- [Changelog](CHANGELOG.md) and [Git workflow](docs/GIT_WORKFLOW.md) track app milestones separately from model promotions.
- [Source status](https://firescope-api.onrender.com/api/ops/sources) reports the last fetch and whether it has expired.
  A fresh download can still contain an older observation. See [operations layers](docs/ops-layers.md).

In the app you can:

- **Read risk at a glance** — county / ZIP / census-tract / city & neighborhood risk zones on a 5-tier NFDRS
  scale, beside a live active-fire perimeter map with containment coloring.
- **Probe the model** — on the Research page, change a supported input (drag a
  slider or type an exact value) and watch the zone re-score; save a zone's changes for 24 hours.
- **Look back** — every CAL FIRE perimeter on record (23,000+, 1878 → present, every size) plus 2,475 California wildfires found only in NIFC's interagency fire history, with per-year CAL FIRE DINS structure-damage
  overlays so a 0-structure wildland burn reads differently from an urban-interface catastrophe, and a
  **3D view** of every inspected building colored by damage (334 fires with inspections).
- **Find safety** — live open shelters from two sources (FEMA National Shelter System + American Red
  Cross) with click-to-route, plus live statewide evacuation orders and warnings (the same Cal OES source
  Watch Duty consumes).
- **Get alerted** — opt into high-risk-zone, breaking-news, evacuation, or wildfire-in-your-county
  emails; state-driven dedup means you're only re-emailed when something changes.

## Live site

**[firescope.dev](https://firescope.dev)** (custom domain) · [firescope.netlify.app](https://firescope.netlify.app)
· API at [`firescope-api.onrender.com/api`](https://firescope-api.onrender.com/api).

Senior research project at **California State University, Northridge** (ARCS, 2025–2026).

## Features

| Surface | What it does |
|---|---|
| **Dashboard** | Split view — risk-zone map (county / ZIP / tract / neighborhood) + active-fire perimeter map with 4-tier containment coloring and a live active-fire count. |
| **Research page** | What-if controls for supported inputs, grouped by factor (slider or typed value, everyday units), with interactive scoring; save a zone for 24h; 20-zone shared cap; researcher shelter overlay. |
| **History** | All 23k+ CAL FIRE perimeters back to 1878 (every recorded size) + 2,475 NIFC-only fires (validated, de-duplicated, source-tagged; weekly sync), year + fire search, decoded CAUSE codes, and per-year **DINS structure-damage** (2013→present): fire-damaged structures only (Destroyed/Major/Minor/Affected; undamaged
inspections are counted per fire, not mapped), each with the fire that damaged it and its cause,
served from a validated per-year archive refreshed dailys. **3D view:** every CAL FIRE-inspected building
(Overture Maps footprints joined to DINS, 334 fires) extruded and colored by damage class on MapLibre, with
the year's fire perimeters, the California border, and zoomed-out damage dots. |
| **Shelters & Evacuation** | Live shelters from **FEMA ESF#6 + American Red Cross** (deduplicated; a source that goes down is flagged in the page, logs and failure emails) with in-map routing + Open-in-Google-Maps; live Cal OES evacuation **orders / warnings / advisories / shelter-in-place**; 60s auto-refresh. On this map only shelters, evacuation zones and fires are clickable, and business icons are hidden. |
| **Alerts** | Per-user master switch + four channel toggles (high-risk zones / breaking news / evacuation / wildfire-in-your-county); RFC 8058 one-click unsubscribe. |
| **Admin** | User management, refresh schedules, model configuration. |

## User roles

FireScope has three account roles (seeded as `Resident`, `Researcher`, `Admin` in
`backend/seed.py`), enforced server-side — not just hidden in the UI.

| Role | Who they are | What they can do |
|---|---|---|
| **Public** (`Resident`) | The default role for anyone who signs up | Dashboard, history, shelters & evacuation, and active-fire views; save locations; opt into all four email alert channels (high-risk zones, breaking news, evacuation, wildfire-in-your-county) |
| **Researcher** | A user granted access via an **admin-approved in-app role request** | Everything a public user can, **plus the Research page** — per-zone slider overrides with live risk recompute, FIRMS hotspots, the risk grid, and the 8,014-shelter overlay (`/api/research/fire-data` and `/api/research/risk-grid` are gated to Researcher + Admin) |
| **Admin** | Seeded administrators and promoted users | Everything, **plus** user management, approving/denying role requests, model configuration, manual alert triggers and digests, and platform stats (every `/api/admin/*` route is `require_admin`) |

A signed-in user requests Researcher access from the Research page; an admin approves it from the
admin console (the `role_requests` table tracks pending/approved/denied).

## Risk model

**Live model: v4.0** (released 2026-12-06, [`v4.0`](https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v4.0)).
v4.0 keeps v3.18's design: it asks which places burn, which day at a place and whether a start grows past 1,000 acres
(a three-part case-crossover model, mapped to v3.7's probability level and blended with it), plus a separate
**lightning part** trained only on lightning-caused large fires: P = 1 - (1 - P_main)(1 - P_lightning). It adds three
things known before 6 AM:

- **Overnight thunder**: the share of thunder-capable airport stations within 50 km and within 150 km that reported
  thunder in the 24 hours ending 4 AM (NOAA ASOS via the Iowa Environmental Mesonet). Earlier versions only used
  lightning from previous days.
- **Outbreak nights**: when half or more of the stations within 150 km heard thunder, the night gets its own level
  constant, because those nights start many fires at once. The 150 km share also enters the growth part.
- **Fuel type**: the share of grass and of shrub cover at each place (NLCD and LANDFIRE, averaged).

Every tile is ranked against ordinary days in its region to give the NFDRS-style tiers (Low < 60th percentile,
Moderate 60–80, High 80–90, Very High 90–97, Extreme ≥ 97).

The model reads **31 inputs**:

| Factor | Inputs |
|---|---|
| Wind | fire-day peak gust, offshore wind push, 7-day wind |
| Moisture and drought | lowest humidity, overnight humidity recovery, 7-day humidity, humidity vs normal, 100 h / 1000 h fuel moisture, KBDI, soil moisture, 7-day rain, last winter's rain vs normal |
| Vegetation and fuel | greenness (EVI), greenness vs normal (NDVI anomaly), stressed or dying trees, **grass share**, **shrub share** |
| Fire history | years since the place last burned |
| Terrain | elevation, slope, sun exposure |
| People and infrastructure | built-up area, people within 1 km, nearest transmission line, wildland share |
| Lightning | lightning risk today (NOAA SPC thunderstorm outlook + airport-station thunder in the 3 days before, calibrated to GOES GLM), dry thunderstorms forecast (SPC fire-weather outlook, 2014+), thunder on a dry day, **thunder overnight within 50 km and 150 km** |

Every input comes from at least two sources except overnight thunder, which uses airport stations only.

**How it was built and judged.** Development ran as an automated research loop over every California large fire
from FPA FOD, scored in 5-year blocks so each block is predicted by a model that never saw it. One block,
**2008–2014, was held back for the whole of development and scored once** at the end. Every attempt, kept or
discarded, is recorded in [docs/research/lessons-and-test-registry.md](docs/research/lessons-and-test-registry.md).

**Results against the seven official systems** (ERC, Burning Index, 100 h / 1000 h fuel moisture, Fosberg,
Hot-Dry-Windy, NWS Red Flag Warnings; AUROC, PR-AUC, precision at the riskiest 1 %, Brier skill, log loss):

- Held-out blocks (2001-2025 except 2008-2014, in 5-year blocks, 2,508 large fires): AUROC 0.846 against
  0.707 for the best official system; 33 of 35 comparisons won, with PR-AUC against the
  Burning Index and Fosberg statistical ties (FireScope's precision at the riskiest 1 % wins both).
- The 2008–2014 block, scored once (388 large fires): **35 of 35 comparisons won**, AUROC 0.870 (re-run on
  2026-12-06 with California-only station data; see the data correction below).
- NWS Red Flag Warnings at 6 AM, with the same number of alarms and every warning published by 6 am counted
  (2006-09, 2015-17, 2018-20, 2021-23 and 2024-25 pooled, 2,009 large fires): **FireScope caught 27.7 % and Red Flag
  Warnings 19.1 %** (90 % CI of the difference +4.7 to +12.6 points): a win. Publication times come from the IEM
  archive for every year from 2006; about 80 % of warning checks match one, the rest count if in effect by 6 am. Over 2015-2025 alone it is a tie (23.0 % vs 22.2 %, CI -2.4 to +4.0), and on
  2018-20 Red Flag is ahead (29.3 % vs 24.0 %, also a tie).
- USFS Burning Index at 6 AM, against the index a forecaster has then (the previous day's), 2001-2025 (2,393 large
  fires): PR-AUC is a statistical tie with the index's estimate higher (0.0008 vs 0.0015), while FireScope's precision
  at the riskiest 1 % is 5.4 times the index's. The index's PR-AUC rests on a few top-ranked rows.
- The other five indices at 6 AM (each as known then, the previous day's), 2001-2025: **FireScope wins against all
  five** (ERC, 100 h, 1000 h, Fosberg, Hot-Dry-Windy), pooled.
- A second check on random places and days (2015-2025): every large fire against 15,881 randomly drawn tile-days,
  the question the map answers each morning. At 6 AM, FireScope beats the Burning Index (precision at the riskiest
  1 % about 14 times higher, PR-AUC a tie with FireScope's estimate higher) and the other five indices. Over the full
  day, **FireScope wins all seven systems**: 34 of 35 comparisons outright, and the PR-AUC tie with Fosberg is won on
  precision at the riskiest 1 %. Against Red Flag Warnings, precision at the riskiest 1 % is 0.082 % for FireScope vs
  0.067 % for the warnings, a win.

**Data correction (2026-12-10):** the random place-day rows had been scored without FireScope's fuel-type inputs
(grass and shrub share), which were fetched only for the training rows. With them filled from the same sources, the
Red Flag comparison above moved from a tie (0.058 % vs 0.067 %) to a win; the 6 AM verdicts did not change.

**Data correction (2026-12-06):** Oregon and Nevada thunder station files from the West pilot had been written into
California's station folders on 2026-12-05. The audit, the live model and the live station list were redone with
California stations only (the audit still wins 35 of 35; its PR-AUC fell from 0.0084 to 0.0058, still above every
official system). Station data is now kept in one folder per state.

**Open:** against every large fire 2001-2025 at 6 AM, the Burning Index PR-AUC is a tie with the index's estimate higher, so it is not yet won (on random places and days the same comparison is won); on 2008–2014 its probabilities ran about 25 %
above the observed rate (the other blocks are close to 1.0). The four new inputs each passed a one-by-one removal
test (2026-12-10): taking out any one of them makes the model worse. The map logs v4.0's score next to each day's Red Flag record, so the morning test keeps
running on new seasons. v3.18 still scores every tile and serves automatically if v4.0's scoring fails.

The model **loads once at startup** and is kept current by a **GitHub-Actions pipeline** with no
database cost-risk (the dataset lives in-repo):

- **Daily ingest** starts six UTC days back to allow time for observed weather to arrive. It pairs a
  FIRMS detection with the same location one year earlier. A scheduled run can recover up to two
  queued dates and stops catch-up on the first incomplete retry. When a retry times out,
  both files keep complete pairs that passed quality checks. The unfinished fire date stays
  queued and later runs skip duplicate rows. The watchdog checks file growth.
  A second check looks for a common matched pair in both files within the lag plus two days.
  For a read-only check, run `python scripts/daily_ingest.py --freshness` from the repository root.
  Historical EVI uses Aqua for fires after December 19, 2026 and the same satellite for each control.
  This is separate from the two-satellite greenness anomaly. Rows that fail the
  data-quality gate (physical ranges, low-confidence labels, CA-land mask, cross-source agreement)
  are quarantined, never trained on. Daily rows are appended to both the original matched set and
  the **Weather App Plan** set (`backend/ml/training_data/weather_app_plan/california_weatherapp.csv`),
  which the model trains on: **2001 → present, 29,000+ rows**, built the same way (MODIS 1 km fire
  labels before 2012, VIIRS 375 m after). The trainer refuses any row whose weather is not the
  skill-weighted blend of at least two sources, and each source's raw reading is kept so blends can
  be re-derived as new sources and stations are added.
- **Every failure is emailed to the owner**: an hourly digest of each data-source failure, fallback
  and error the API logs; any failed workflow run; an ingest that returns only one class; and
  training data that stops growing for 2 days.
- **Weekly** the data is scanned for outliers + distribution drift (PSI), the live model is
  back-tested against recent real fires, and cached terrain is cross-checked — with email alerts.
- **Weekly gated retraining** evaluates a candidate against the physics-hard + AUROC/Brier
  non-regression gate on a leak-free holdout (rows newer than the live model). This pipeline keeps the
  v3.4 fallback current. Automatic promotion has been on hold since 2026-11-20 (the job runs as a dry run);
  live-model releases (v4.0 since 2026-12-06) are reviewed and shipped by hand, then a post-deploy check
  verifies the live map with the previous model kept for rollback.

Details in [`backend/ml/README.md`](backend/ml/README.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Data sources

- **Satellite** — NASA FIRMS (VIIRS NOAA-20 live; the S-NPP feed went dark Nov 2026). Training labels
  from the FIRMS standard-processing archive: MODIS for 2001–2011, VIIRS S-NPP / NOAA-20 from 2012.
  MODIS MOD13Q1 EVI via Google Earth Engine with NASA ORNL DAAC as backup
- **Weather (training)** — NOAA RTMA via Earth Engine, Open-Meteo archive (ERA5) and NASA POWER
  (MERRA-2), skill-weighted per feature;
  drought (KBDI) from NASA POWER with Open-Meteo as backup
- **Weather stations (skill scoring)** — Iowa Environmental Mesonet ASOS/AWOS (161 California airport
  stations, 2001 → present, quality-controlled) and NOAA USCRN (7 reference sites): the ground truth
  each weather source is scored against
- **Daily station archive** (since 2026-11-15, `stations-YYYY-MM` releases) — about 4,700 California
  stations a day (e.g. 2026-11-24: 4,688): IEM HADS (3,825), ASOS (150), COOP (249), RWIS (40) and USFS
  FEMS RAWS (424 of 436), reduced to the model's daily definitions and quality-controlled (range, spike,
  stuck-sensor and gross neighbour checks; failures blanked and flagged)
- **Daily tile log** (`tiles-YYYY-MM` releases) covers 4,142 tiles per build. Starting with grids
  built on app 4.1 dev.5, v4 tiles retain the 35 inputs used by the current model at scoring
  precision. Each row identifies its serving model. Earlier logs can differ on replay.
  To check one v4 archive offline with the matching artifact, run
  `PYTHONPATH=backend python scripts/replay_v4_grid.py tiles.csv.gz` from the repository root.
  The command reports differences and exits nonzero for mismatches or mixed models.
- **Terrain** — USGS 3DEP elevation, Open-Elevation backup
- **Fire agencies** — CAL FIRE Incidents & Historic Perimeters, NIFC WFIGS, NIFC InterAgency Fire
  Perimeter History (2,475 fires CAL FIRE lacks), CAL FIRE DINS damage
  (77,500+ fire-damaged structures, 2013→present; archived in `backend/data/dins/`)
- **Emergency management** — Cal OES `CA_EVACUATIONS_PROD` (Genasys PROTECT + county feeds);
  shelters from the FEMA ESF#6 National Shelter System and the American Red Cross open-shelter layer
  (the CalOES shelter mirror layer was removed from ArcGIS in 2026)
- **3D building damage** — Overture Maps building footprints (release 2026-11-18.0) joined to CAL FIRE
  DINS; basemap OpenFreeMap / OpenMapTiles / OpenStreetMap contributors
- **Weather & news** — Open-Meteo + NASA POWER (weather), NOAA NWS ATOM feed, GNews + Google
  Programmable Search and agency RSS feeds including Cal OES News (wildfire news)
  - *Known limitation:* Cal OES's website firewall intermittently refuses our server's cloud IP
    (HTTP 403). FireScope never works around a source's block: a refusing feed is paused and retried
    after 3 hours, so Cal OES items can arrive up to ~3 hours late while the other news sources
    continue.
- **Boundaries** — U.S. Census TIGER/Line (58 counties · 1,769 ZIPs · 8,041 tracts · 1,521 neighborhoods)
- **Mapping** — Google Maps Platform, deck.gl v9

The in-app **Settings → About** page lists every source with badges.

## Architecture

A dozen open feeds are proxied by a **Flask API of 56 routes across 14 modules**, scored by a
monotonic risk model loaded once at startup, and served through a **three-tier Postgres cache** —
per-tile `FeatureCache` (EVI / elevation / KBDI) → `ZoneRiskCache` → lock-guarded, brotli-compressed
`EndpointCache` — to a **React + deck.gl** frontend. A single feature spine
(`data/features.py:get_feature`, with USGS 3DEP falling back to open-elevation) computes the inputs
for **both** live inference and the retrain ingest, so the model trains on exactly the features
production serves. The four alert channels and the daily cache pre-warm run on **timers inside the
API** (since 2026-12-09: GitHub's scheduler was dropping most 10-minute runs), as does a backstop that
builds the 06:00 / 14:00 risk grid if its GitHub run is late; the daily retrain, backfills and data
syncs run as **GitHub-Actions crons**. Roles
(user / researcher / admin) gate the API; alert dedup is ledgered in `AlertActivity` so users are
only re-emailed when the situation changes.

```mermaid
%%{init: {'themeVariables': {'edgeLabelBackground': '#ffffff'}, 'themeCSS': '.edgeLabel rect{opacity:1 !important;fill:#ffffff !important;} .edgeLabel,.edgeLabel p,.edgeLabel span,.edgeLabel div{background-color:#ffffff !important;color:#16181d !important;}'}}%%
flowchart TB
    subgraph SRC[" External data sources "]
        direction LR
        SAT["NASA FIRMS · MODIS EVI<br/>Earth Engine · POWER"]
        FIRE["CAL FIRE · NIFC WFIGS · DINS<br/>ArcGIS feature services"]
        WX["Open-Meteo · NOAA NWS"]
        EMS["Cal OES — evac zones + shelters"]
        CEN["U.S. Census · USGS 3DEP"]
    end

    subgraph BE[" Flask API · Render / gunicorn "]
        direction TB
        ING["56 routes · 14 modules<br/>predict · research · history · shelters · news · alerts"]
        AUTHN["auth · JWT · roles<br/>resident / researcher / admin"]
        FEAT["feature spine · data/features.py<br/>EVI · USGS 3DEP→open-elev · KBDI · weather"]
        INF["risk model · monotonic HGB + isotonic<br/>loaded once · 6 features → Risk_label"]
    end

    subgraph CA[" Postgres cache tiers "]
        direction TB
        FCA[("FeatureCache<br/>per-tile EVI · elevation · KBDI")]
        ZRC[("ZoneRiskCache")]
        EC[("EndpointCache<br/>brotli + ETag · lock-guarded")]
    end

    subgraph ST[" Postgres · app state "]
        direction LR
        USR[("users · roles · locations<br/>prefs · overrides")]
        ACT[("AlertActivity<br/>dedup ledger")]
    end

    subgraph FE[" React + Vite · Netlify "]
        direction TB
        OV["deck.gl overlays<br/>county · ZIP · tract · neighborhood · FIRMS"]
        PG["dashboard · research · history<br/>shelters & evac · alerts · admin"]
        TI["riskTiers.ts · 5-tier NFDRS SSOT"]
    end

    subgraph JOBS[" Scheduled jobs "]
        direction TB
        AL["alert checks ×4 + daily prewarm<br/>timers inside the API"]
        RTR["daily retrain + gate<br/>GitHub Actions"]
        PW["backfill · grid · data syncs<br/>GitHub Actions"]
    end

    subgraph MAILP[" Email "]
        direction LR
        RN["renderer"]
        PV["Resend / SMTP"]
    end

    SAT & FIRE & WX & EMS & CEN --> ING
    ING --> FEAT --> INF
    FEAT <--> FCA
    INF --> ZRC
    ING <--> EC
    AUTHN --> USR
    ING --> ST
    ING -->|"cached JSON"| OV
    OV --- TI
    AL --> ING
    AL --> ACT
    AL --> MAILP --> SUB(["subscribers"])
    RTR --> INF
    PW --> CA
```

**Continuous retraining** runs entirely in GitHub — the dataset is committed in-repo (zero DB
cost-risk) and a candidate only ships if it survives a physics-direction gate:

```mermaid
%%{init: {'themeVariables': {'edgeLabelBackground': '#ffffff'}, 'themeCSS': '.edgeLabel rect{opacity:1 !important;fill:#ffffff !important;} .edgeLabel,.edgeLabel p,.edgeLabel span,.edgeLabel div{background-color:#ffffff !important;color:#16181d !important;}'}}%%
flowchart LR
    F["FIRMS detections (6 days back)<br/>+ same-point controls 1 year earlier"] --> EN["observed features<br/>backup source per feature<br/>RTMA + ERA5 + MERRA-2 skill-weighted"]
    EN --> DS["append to in-repo dataset<br/>weather_app_plan/california_weatherapp.csv"]
    DS --> TR["train monotonic candidate"]
    TR --> G{"physics + metric gate"}
    G -->|pass| PR["archive old · promote .pkl"]
    G -->|fail| KEEP["keep current model<br/>log rejection"]
    PR --> INF["inference loads new model"]
```

Full component breakdown, request lifecycle, and deploy topology in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Getting started

### Option 1 — Docker (recommended)

Requires [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
cp .env.example .env        # fill DB creds, SECRET_KEY, JWT_SECRET_KEY, VITE_GOOGLE_MAPS_API_KEY
docker-compose up --build   # frontend → http://localhost · API → http://localhost:5000/api
```

| Variable | Description |
|---|---|
| `DB_USER` / `DB_PASSWORD` / `DB_NAME` | Postgres credentials |
| `SECRET_KEY` | Flask session secret (long random string) |
| `JWT_SECRET_KEY` | JWT signing secret (a *different* long random string) |
| `INITIAL_ADMIN_EMAIL` / `INITIAL_ADMIN_PASSWORD` | Seeded admin account — change before deploying |
| `VITE_GOOGLE_MAPS_API_KEY` | Google Maps JavaScript API key |

**Never commit `.env`.** It is gitignored. Generate fresh secrets per environment. Subsequent starts:
`docker-compose up`; stop: `docker-compose down`; reset data: `docker-compose down -v`.

### Option 2 — Manual setup

Requirements: Node.js 18+, Python 3.10+ (3.12 in production), PostgreSQL 14+ (or `DATABASE_URL=sqlite:///dev.db`).

```bash
# Backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
flask --app app.py db upgrade && python seed.py
python app.py                 # http://localhost:5000

# Frontend
cd frontend
npm install
cp .env.example .env          # VITE_GOOGLE_MAPS_API_KEY, VITE_API_URL
npm run dev                   # http://localhost:3000
```

## Email alerts

Pick one provider and set the matching env vars on the host.

**Gmail SMTP** (no domain needed; ~500 recipients/day, may land in Spam while developing):

```env
EMAIL_PROVIDER=smtp
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=your-gmail@gmail.com
SMTP_PASSWORD=<16-char Gmail app password>
SENDER_EMAIL=your-gmail@gmail.com
SENDER_NAME=FireScope Alerts
```

**Resend** (requires a verified domain): `EMAIL_PROVIDER=resend`, `RESEND_API_KEY=re_...`,
`SENDER_EMAIL=alerts@your-domain.com`. Full guide in [`backend/SETUP_EMAIL.md`](backend/SETUP_EMAIL.md).

## Deployment

- **Frontend** → Netlify, built from `domain-deployment` (CI keeps it synced from `main`).
- **Backend** → Render (`firescope-api`), gunicorn on Python 3.12, with a Render-managed Postgres.
- **Push to `main` is the whole deploy** — `sync-domain-deployment.yml` merges `main →
  domain-deployment` (Netlify builds), and backend pushes auto-restart Render via
  `restart-after-backend-deploy.yml`. **Never force-push `domain-deployment`.**

Secrets live only in Netlify/Render environment variables — never in the repo. See
[SECURITY.md](SECURITY.md).

## Project structure

```
frontend/      React + TypeScript + Vite (deck.gl v9, @vis.gl/react-google-maps)
backend/       Flask API
  routes/        auth · predict · research · history · shelters · notifications · admin · internal alerts
  ml/            risk model, live scoring and research scripts (see backend/ml/INDEX.md)
  services/      caching, email render/send
  data/          boundary GeoJSON + live-source adapters
  tests/         pytest suite
migrations/    Alembic database migrations
docs/          ARCHITECTURE.md · SESSION_HANDOFF.md · GIT_WORKFLOW.md · research/ (test registry + results)
scripts/       repo utilities (scripts/ml_index.py rebuilds backend/ml/INDEX.md)
.github/       GitHub-Actions workflows (alerts, retrain, prewarm, backfill, restart, sync)
```

## Stack

React · TypeScript · Vite · deck.gl · Google Maps Platform · Flask · gunicorn · SQLAlchemy ·
Alembic · scikit-learn · PostgreSQL · Resend / SMTP · Docker · Render · Netlify · GitHub Actions.

## Documentation

- [Architecture](docs/ARCHITECTURE.md) — system design, data flow, components, deploy topology
- [Session handoff](docs/SESSION_HANDOFF.md) — authoritative working notes + per-release detail
- [Research registry](docs/research/lessons-and-test-registry.md) — every v4.0 test, kept or discarded, with pre-registration times and results
- [ML module index](backend/ml/INDEX.md) — every model file grouped into live, research candidates and scripts (generated)
- [Git workflow](docs/GIT_WORKFLOW.md) — branches, deploys, and how finished branches are archived as tags
- [Model research: v3.6 / v3.7 findings](docs/research/v3.6-v3.7-findings.md) — input weights, heat over-fitting, Red Flag gap, wind-regime tests, with raw results
- [Risk model](backend/ml/README.md) · [Backend](backend/README.md) · [Email setup](backend/SETUP_EMAIL.md)
- [Software requirements spec](software-requirements-specification.md)
- [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Code of Conduct](CODE_OF_CONDUCT.md) · [Changelog](CHANGELOG.md)

## Team

**Ido Cohen** (project lead and lead researcher; pioneered FireScope) · Alex Hernandez-Abergo · Ivan Lopez · Tony Song · Sannia Jean

## License

[MIT](LICENSE) © 2025–2026 FireScope Team — CSUN ARCS GeoInfo Visualization
