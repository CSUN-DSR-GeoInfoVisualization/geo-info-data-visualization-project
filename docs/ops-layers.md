# Operations layers API (`/api/ops/*`)

Firefighter layers for the Risk Map. Every source is free, public and key-less. Code: `backend/routes/ops.py` (routes), `backend/services/ops_layers.py` and `backend/services/ops_power.py` (fetchers).

## Response envelope

```json
{"status": "ok | degraded | down", "fetched_at": "2026-12-01T19:40:00+00:00", "source": "...",
 "sources": [{"name": "viirs_noaa20", "label": "VIIRS NOAA-20", "ok": true, "count": 9, "error": null}],
 "features": [ ... ]}
```

- `ok`: every source answered. An empty `features` list then really means "nothing there".
- `degraded`: at least one source failed, the window is only partly read (lightning), a zone shape is missing (alerts), the data is yesterday's (smoke), or the payload was cut to fit the size cap (`truncated: {kept, total}`).
- `down`: every source failed. `features` is empty, and that does **not** mean "nothing there".

A down source is logged WARNING (ERROR when every source of a layer is down), so it reaches the failure digest. Bad query parameters return HTTP 400 `{"status": "error", "error": ...}`. Each payload is capped at 900 kB. Features are sorted so the most important ones come first and survive a cut.

## Layers

| Endpoint | Source | License | Update cadence / cache |
|---|---|---|---|
| `hotspots?hours=6\|24\|48` (default 24) | NASA FIRMS active fire files: VIIRS NOAA-20, NOAA-21, S-NPP; MODIS | NASA open data (cite FIRMS) | per overpass; cached 10 min |
| `fire-weather-alerts` | NWS `api.weather.gov/alerts/active?area=CA`, plus zone shapes from `api.weather.gov/zones/...` | US Government, public domain | as issued; cached 5 min, zone shapes 7 days |
| `lightning?hours=1..6` (default 3) | NOAA GOES-18 GLM L2 LCFA, NOAA open data on AWS S3 | NOAA open data, public domain | 20 s files, cached 1 min |
| `stations` | Iowa Environmental Mesonet currents: `CA_ASOS`, `CA_DCP` (NOAA HADS, includes RAWS), `CA_RWIS` | IEM open data | 5-60 min per station; cached 10 min |
| `smoke` | NOAA NESDIS Hazard Mapping System smoke polygons (KML) | US Government, public domain | several analyses a day; cached 15 min |
| `facilities` | USGS National Structures Dataset "Fire Stations/EMS Stations", plus CAL FIRE "Facilities for Wildland Fire Protection" (active air attack and helitack bases) | USGS: public domain. CAL FIRE: public dataset with a no-warranty disclaimer | static file `backend/data/ops/facilities_ca.json`, rebuilt by hand with `scripts/build_ops_facilities.py` |
| `psps` | SCE "PSPS Monitor and Planned Outage Areas (Active)" public ArcGIS layer | public, unauthenticated, no stated license | live during events; cached 5 min |
| `transmission-lines` | California Energy Commission "California Electric Transmission Lines" (state), plus DHS HIFLD "Electric Power Transmission Lines" (federal). These are the two sources behind the model's power-line distance input | CEC: free public use with credit, commercial use prohibited ([conditions of use](https://www.energy.ca.gov/conditions-of-use)). HIFLD: US Government, public domain | static file `backend/data/ops/transmission_ca.json`, rebuilt by hand with `scripts/build_ops_transmission.py` |
| `power-outages` | Cal OES "Statewide Power Outages (Public View)" (PG&E, SCE, SDG&E, SMUD; all causes), plus PG&E's public outage-map service (`ags.pge.esriemcs.com`, separate PSPS layers) | Cal OES: "Public Use", data not verified by Cal OES. PG&E: public, unauthenticated map service with no stated license | Cal OES refreshes every 15 min, PG&E live; cached 5 min |
| `forecast` | Open-Meteo forecast API, model `gfs_hrrr` (NOAA HRRR blended with GFS): the Risk Map's 172-cell 0.5° California grid, 6 hourly variables, 13 hours | Open-Meteo data, CC BY 4.0. Paid customer API when `OPEN_METEO_API_KEY` is set | fetched at most once per clock hour, shared by every visitor |
| `sources` | the catalog above, with each layer's last cached status (no upstream calls) | | not cached |

### Feature fields

- **hotspots**: `lat, lon, acq_utc, acq_pacific, satellite (N/N20/N21, or T/A for MODIS), instrument, frp (MW), confidence (VIIRS: low/nominal/high; MODIS: 0-100), daynight, age_h`. Newest first.
- **fire-weather-alerts**: `id, event, headline, severity, onset, expires, ends, areas, sender, zones, zones_unresolved, geometry`. Events kept: Red Flag Warning, Fire Weather Watch, Extreme Fire Behavior. When NWS sends no polygon, the geometry is built from the affected zones.
- **lightning**: one feature per 0.1° cell: `lat, lon` (cell center), `count` (flashes), `latest_utc`. Also `coverage: {files_read, files_expected}`.
- **stations**: `id, name, network, raws, lat, lon, time_utc, temp_f, rh, wind_mph, wind_dir, gust_mph`. `raws` is true when a `CA_DCP` station is within 1.5 km of a RAWS station listed in `backend/data/stations/ca_raws.csv`.
- **smoke**: `density (heavy/medium/light), start_utc, end_utc, satellite, geometry`. Also `analysis_date`. Heaviest first.
- **facilities**: `kind (fire_station / air_attack_base / helitack_base), name, address, city, unit, lat, lon, source`. Also `built` and `datasets`.
- **psps**: `utility, county, customers_psps, customers_total, start, end, est_restore, geometry`.
- **transmission-lines**: `name (CEC only), owner, kv, volt_class, status, type, source (cec/hifld), geometry`. Voltage classes follow HIFLD: UNDER 100, 100-161, 220-287, 345, 500, 735 AND ABOVE, DC, NOT AVAILABLE. Also `built`, `datasets` and `simplify_deg`.
- **power-outages**: `utility, id, lat, lon, customers, cause, type, status, county, start, est_restore, is_psps, source`. Largest outages come first. Also `customers_total`. `is_psps` is true or false where the utility marks PSPS outages (PG&E), and null where the source does not say (Cal OES rows for SCE, SDG&E and SMUD).

- **forecast**: not the feature envelope. It is the frontend's `OpsForecast` shape (`frontend/src/lib/opsWeather.ts`): `cells [{lat, lon}]`, `times` (local Pacific ISO hours), and `temp` (°F), `rh` (%), `vpd` (kPa), `wind` and `gust` (mph), `dir` (degrees the wind blows from), each indexed `[cell][hour]`. Missing values are sent as 0, as the browser path does. Also `status`, `hour` (the UTC clock hour it belongs to), `fetched_at`, `fetchedAt` (epoch ms), `model` and `mode` (`free` or `paid`). When the forecast cannot be served, the endpoint returns HTTP 503 `{status: "down", error}`. That happens when the Open-Meteo budget refuses the fetch, or when Open-Meteo fails (the server then backs off for 2 minutes). On a 503, the browser calls Open-Meteo directly with the same grid and keeps its existing stale-forecast handling.

## Caveats

- **California bounding box, not the border.** Hotspots and smoke are filtered or clipped to lon -124.5 to -114.1, lat 32.5 to 42.05. That box also takes in edges of Nevada, Oregon and Baja California.
- **FIRMS**: uses the public active-fire files, which need no key, so this layer never spends the server's FIRMS API quota. The S-NPP NRT feed has returned header-only files since Nov 2026, so its count is 0 even while NOAA-20/21 report fires. Detections are satellite thermal anomalies, not confirmed fires.
- **Lightning**: cells are 0.1° (about 11 km). Each request reads at most 40 s of new files. Files read once are kept in memory, so the first request after a restart for a long window can return `degraded` with partial `coverage` until the backlog is read. A file that fails to download counts as unknown, never as zero flashes.
- **Stations**: only observations from the last 3 h that have humidity or wind (most HADS hydro gauges report only temperature, so they are dropped). Wind is converted from knots. The FEMS RAWS API used for daily training data runs about one day behind, so it is not used for current observations.
- **Smoke**: HMS publishes the current day's file during the UTC day. Until it appears (Pacific evenings), the layer serves yesterday's analysis as `degraded`. Polygons are analyst-drawn from satellite imagery and say nothing about surface air quality.
- **Geometry** is rounded for display (about 1 km for NWS zones, about 100 m for alert polygons, smoke and PSPS) and is not suitable for legal or boundary use.
- **PSPS**: `psps` serves SCE's PSPS outage-area polygons only. An empty list with `status: ok` means no active SCE PSPS areas, and says nothing about PG&E or SDG&E. PG&E's PSPS outages appear as points in `power-outages` with `is_psps: true`. SDG&E publishes no open PSPS feed.
- **Power outages**: all causes. When PG&E's own map service responds, Cal OES's copy of PG&E outages is dropped, because PG&E's is fresher and marks PSPS. If PG&E's service is down, Cal OES's PG&E rows are served instead and the status is `degraded`. The Cal OES layer is never empty statewide, so an empty result from it counts as down. SCE and SDG&E data comes only through Cal OES: their own outage maps run on a third-party vendor platform with no documented public API, so it is not used.
- **Transmission lines**: geometry is generalized to about 110 m and rounded to 4 decimals, for display only. CEC and HIFLD overlap, so most lines appear once per source; filter on `source`. HIFLD's area includes lines just across the Nevada, Oregon and Mexico borders. The payload is about 2.7 MB of raw JSON, sent precompressed (about 0.3 MB brotli, 0.35 MB gzip) and held in memory only, never in Postgres.
- **Facilities**: HIFLD Open, the usual fire-station source, was retired in 2025. Its fire stations came from the USGS dataset used here. The CAL FIRE layer has no explicit open license; it is published publicly under CAL FIRE's disclaimer that it makes no warranty about accuracy.
- **Forecast**: the grid cells are a copy of the frontend's `caGrid()` output, stored in `backend/data/ops/ops_grid_cells.json`. If the frontend grid changes, regenerate that file. One fetch costs 172 weighted Open-Meteo calls (172 locations, 6 variables, 13 hours).

## Open-Meteo budget

All server and backfill Open-Meteo traffic goes through `backend/data/open_meteo.py`. When `OPEN_METEO_API_KEY` is set, `prepare()` sends every request to the matching `customer-*` host with the key: `customer-api` (forecast and elevation), `customer-archive-api`, `customer-historical-forecast-api` and `customer-previous-runs-api`. Each call is charged its Open-Meteo weight: 1 per location, multiplied by days/14 beyond two weeks and by variables/10 beyond ten variables.

| Pool | Monthly weighted calls | Enforced by |
|---|---|---|
| Paid plan total | 5,000,000 | Open-Meteo |
| Server (Render) | 1,000,000 (`OM_PAID_MONTHLY`) | `charge()`, with per-priority ceilings: live 100%, grid 90%, ingest 80%, fallback 60%. Warnings at 70% and 90%. The count is kept in the DB, so it survives restarts and resets each UTC month |
| Backfill machine | 3,500,000 (`OM_MONTHLY_CAP`) | the shared ledger set by `OM_LEDGER=/path`: a file-locked JSONL log plus a month-totals file, shared across processes. Check it with `python -m data.open_meteo --ledger-summary` |
| Spare | 500,000 | not allocated |

Estimated server use per month:

| Use | Weighted calls per month |
|---|---|
| Ops forecast | ~124k (172 per hourly fetch × 24 × 30) |
| Risk grids | ~52k |
| Nightly ingest | ~130k |

Without a key, the free tier's daily budget is unchanged: 10,000 a day per IP, with daily ceilings of live 9,500, grid 8,500, ingest 7,500 and fallback 6,000. The ops forecast alone uses about 4,128 a day of the live allowance. `snapshot()`, shown on `/api/research/admin/v35-status`, reports `mode`, today's usage and this month's usage.

## Checking freshness

`GET /api/ops/sources` reads this worker's most recent cached status per layer. It does not refresh providers.
`expired` is true when the fetch falls outside the advertised lifetime, false for a recent fetch and null
for static layers or unavailable timestamps. An expired catalog record can simply mean nobody requested
the layer recently. Check the layer endpoint for the requested time window to trigger its normal refresh.
For smoke, compare `analysis_date` with the UTC day. A fresh download of yesterday's analysis stays degraded.

During lightning startup, a cache miss can return HTTP 202 with `warming: true`, `Cache-Control: no-store`
and `Retry-After: 5`. The browser tries three short retries, then checks once per minute.
The background reader fetches the files. A partial read or a listing older than two refresh intervals
is degraded. Only a complete window with an empty feature list can indicate no detected flashes.
The digest distinguishes refreshes confirmed by a successful fetch and database write from pending
reads, degraded results and failed refreshes.
