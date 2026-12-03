<div align="center">

# FireScope

**See California wildfire risk before it's news.** An interactive platform that fuses satellite, fire-agency, weather, and evacuation feeds into one live map — with a physically-correct risk model and four opt-in email alert channels.

[**Live site → firescope.dev**](https://firescope.dev) · [Architecture](docs/ARCHITECTURE.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

![live](https://img.shields.io/badge/live-firescope.dev-2d6cdf) ![release](https://img.shields.io/badge/release-v3.7--stable-2e8b57) ![risk model](https://img.shields.io/badge/risk_model-monotonic_HGB_+_physics_gate-b45309) ![license](https://img.shields.io/badge/license-MIT-555) ![CSUN](https://img.shields.io/badge/CSUN-ARCS_senior_project-c8102e)

</div>

---

FireScope aggregates open-source wildfire data from government agencies, satellite systems, and news
providers into a single interactive dashboard for California — risk zones, live and historical fire
perimeters, evacuation orders, and emergency shelters on one deck.gl map. A two-stage machine-learning model
(v3.7) scores the chance of a large wildfire start from 24 live weather, fuel, terrain and human inputs, and four opt-in email channels notify users
when the situation around their saved locations actually changes.

In the app you can:

- **Read risk at a glance** — county / ZIP / census-tract / city & neighborhood risk zones on a 5-tier NFDRS
  scale, beside a live active-fire perimeter map with containment coloring.
- **Probe the model** — on the Research page, change any of the 24 inputs the live model uses (drag a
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
| **Research page** | What-if controls for all **24 live-model inputs**, grouped by factor (slider or typed value, everyday units), re-scored by v3.7; save a zone for 24h; 20-zone shared cap; researcher shelter overlay. |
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

**Live model: v3.18** (released 2026-12-02, [`v3.18-stable`](https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project/releases/tag/v3.18-stable)): v3.17 with every probability multiplied by 0.882 (one constant fitted on development years so predictions match the observed fire rate; rankings and map tiers unchanged). v3.17 is v3.16 plus two **dry-thunderstorm** inputs in its
lightning part (the NOAA SPC morning fire-weather outlook's dry-thunderstorm areas, from 2014, and our own
signal: a morning thunderstorm forecast on a dry day). Like v3.16 it has no heat family (air temperature,
temperature vs normal, peak drying power), which over-fitted when measured as a family.
It asks which places burn, which day at a place and whether a start grows past 1,000 acres (v3.10's
three-part case-crossover model, mapped to v3.7's probability level and averaged 50/50 with v3.7), plus a
separate **lightning part** trained only on lightning-caused large fires: P = 1 - (1 - P_main)(1 - P_lightning).
Every tile is ranked against ordinary days in its region to give the NFDRS-style tiers (Low < 60th
percentile, Moderate 60–80, High 80–90, Very High 90–97, Extreme ≥ 97).

The model reads **27 inputs**, each from at least two sources:

| Factor | Inputs |
|---|---|
| Wind | fire-day peak gust, offshore wind push, 7-day wind |
| Moisture and drought | lowest humidity, overnight humidity recovery, 7-day humidity, humidity vs normal, 100 h / 1000 h fuel moisture, KBDI, soil moisture, 7-day rain, last winter's rain vs normal |
| Vegetation | greenness (EVI), greenness vs normal (NDVI anomaly), stressed or dying trees |
| Fire history | years since the place last burned |
| Terrain | elevation, slope, sun exposure |
| People and infrastructure | built-up area, people within 1 km, nearest transmission line, wildland share |
| Lightning | lightning risk today (NOAA SPC thunderstorm outlook + airport-station thunder in the 3 days before, calibrated to GOES GLM), **dry thunderstorms forecast** (SPC fire-weather outlook, 2014+), **thunder on a dry day** (outlook x lowest humidity); all known by 6 AM |

**What earns its weight** (each family removed together, 20 years out of fold, Bonferroni-corrected over 8
families): fuel moisture and drought (+0.016 AUROC), vegetation (+0.014), lightning (+0.010), terrain
(+0.005), fire history (+0.002). Wind, humidity and people/infrastructure are not yet proven as families;
heat was over-fitted and is removed in v3.16.

**How it was judged:** ranking on every comparison row; probability accuracy (Brier skill, log loss) on
fires against random spots; and a fresh locked test, the **2026 season**.

**Results:** against the live v3.16 on the same rows, v3.17 won PR-AUC across 20 years of unseen fires
(2014 on) and Brier skill and log loss on the 2026 season, and lost nothing; the dry-thunder pair itself is
not yet proven on ranking. Against the seven official systems it wins **34 of 35** comparisons (ERC,
Burning Index, 100 h / 1000 h fuel moisture, Fosberg, Hot-Dry-Windy, NWS Red Flag Warnings), and at Red
Flag Warnings' own alarm rate in 2026 it caught 9.1 % of large fires vs 6.8 %. **Open targets:** raw PR-AUC
against the Burning Index is a tie; before 6 AM, Red Flag Warnings are a tie (2021–23: 3.5 % vs 7.7 %, was a
loss; 2024–25: 14.0 % vs 11.7 %). Every test, result and decision is recorded in
[docs/research/lessons-and-test-registry.md](docs/research/lessons-and-test-registry.md).

**Independent audit (2026-12-02, Codex):** no leakage found, comparisons line up row for row, and the
ranking gains hold. Two caveats: the probability rule used for v3.15–v3.17 (Brier and log loss on fires
vs random spots) rewards over-prediction, so their probability "wins" are tentative; and the 2026 window
judged four candidates in one day, so its results are exploratory. That check was then built (AUDIT-1): the fires-vs-random-spots rows carried
a fire rate 9.2x the real one. Judged at the real tile-day rate, v3.15 and v3.16 would not have passed
(the lightning part predicts too high) and v3.17 lost to v3.10 on 2026 probability; v3.18 (v3.17 x 0.882)
beats v3.10 on 20-year AUROC, Brier and log loss and loses nothing on 2026. Against the seven systems
under the corrected rule it still wins 34 of 35.

v3.17 and v3.10 stay on the server as rollbacks; v3.7 remains half of the blend.

The model **loads once at startup** and is kept current by a **GitHub-Actions pipeline** with no
database cost-risk (the dataset lives in-repo):

- **Daily ingest** appends FIRMS (NOAA-20 VIIRS) detections from 6 days back, each paired with a
  **matched control**: the same point on the same date one year earlier, so the model learns fire
  *conditions* rather than fire *locations*. Every feature is observed (never forecast or
  interpolated) and has a backup source measuring the same quantity; weather combines **three
  sources weighted by their measured accuracy** against weather stations, the way the NWS National
  Blend weights models: NOAA RTMA (station-based analysis), ERA5 and MERRA-2. A source that grossly
  disagrees with the other two is dropped. Rows that fail the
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
  v3.4 fallback current. The two-model live line (v3.5 → v3.7) is promoted by the gate ratchet: a
  candidate goes live when gates 1–9 pass on the locked test and it beats the live model, then a
  post-deploy check verifies the live map with the previous model kept for rollback.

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
- **Daily tile log** (`tiles-YYYY-MM` releases) — all 24 model inputs and the risk for all 4,142 tiles
  at every grid build (06:00 and 14:00 PST): the record a weekly retrain will learn from (being built)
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
production serves. Everything time-based — four alert channels, the daily retrain, cache
pre-warming — runs as **GitHub-Actions crons**, so there is no always-on worker. Roles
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

    subgraph JOBS[" GitHub Actions crons "]
        direction TB
        AL["alert crons ×4<br/>high-risk · news · evac · county-fire"]
        RTR["daily retrain + gate"]
        PW["prewarm · backfill"]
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
  ml/            monotonic risk model, inference, train + retrain-and-gate pipeline
  services/      caching, email render/send
  data/          boundary GeoJSON + live-source adapters
  tests/         pytest suite
migrations/    Alembic database migrations
docs/          ARCHITECTURE.md · SESSION_HANDOFF.md · GIT_WORKFLOW.md
.github/       9 GitHub-Actions workflows (alerts ×4, retrain, prewarm, backfill, restart, sync)
```

## Stack

React · TypeScript · Vite · deck.gl · Google Maps Platform · Flask · gunicorn · SQLAlchemy ·
Alembic · scikit-learn · PostgreSQL · Resend / SMTP · Docker · Render · Netlify · GitHub Actions.

## Documentation

- [Architecture](docs/ARCHITECTURE.md) — system design, data flow, components, deploy topology
- [Session handoff](docs/SESSION_HANDOFF.md) — authoritative working notes + per-release detail
- [Model research: v3.6 / v3.7 findings](docs/research/v3.6-v3.7-findings.md) — input weights, heat over-fitting, Red Flag gap, wind-regime tests, with raw results
- [Risk model](backend/ml/README.md) · [Backend](backend/README.md) · [Email setup](backend/SETUP_EMAIL.md)
- [Software requirements spec](software-requirements-specification.md)
- [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Code of Conduct](CODE_OF_CONDUCT.md) · [Changelog](CHANGELOG.md)

## Team

**Ido Cohen** (project lead and lead researcher; pioneered FireScope) · Alex Hernandez-Abergo · Ivan Lopez · Tony Song · Sannia Jean

## License

[MIT](LICENSE) © 2025–2026 FireScope Team — CSUN ARCS GeoInfo Visualization
