# Operations layers API (`/api/ops/*`)

Firefighter layers for the Risk Map. Every source is free, public and key-less. Code: `backend/routes/ops.py` (routes) and `backend/services/ops_layers.py` (fetchers).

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
| `lightning?hours=1..6` (default 3) | NOAA GOES-18 GLM L2 LCFA, NOAA open data on AWS S3 | NOAA open data, public domain | 20 s files; cached 5 min |
| `stations` | Iowa Environmental Mesonet currents: `CA_ASOS`, `CA_DCP` (NOAA HADS, includes RAWS), `CA_RWIS` | IEM open data | 5-60 min per station; cached 10 min |
| `smoke` | NOAA NESDIS Hazard Mapping System smoke polygons (KML) | US Government, public domain | several analyses a day; cached 15 min |
| `facilities` | USGS National Structures Dataset "Fire Stations/EMS Stations", plus CAL FIRE "Facilities for Wildland Fire Protection" (active air attack and helitack bases) | USGS: public domain. CAL FIRE: public dataset with a no-warranty disclaimer | static file `backend/data/ops/facilities_ca.json`, rebuilt by hand with `scripts/build_ops_facilities.py` |
| `psps` | SCE "PSPS Monitor and Planned Outage Areas (Active)" public ArcGIS layer | public, unauthenticated, no stated license | live during events; cached 5 min |
| `sources` | the catalog above, with each layer's last cached status (no upstream calls) | | not cached |

### Feature fields

- **hotspots**: `lat, lon, acq_utc, acq_pacific, satellite (N/N20/N21, or T/A for MODIS), instrument, frp (MW), confidence (VIIRS: low/nominal/high; MODIS: 0-100), daynight, age_h`. Newest first.
- **fire-weather-alerts**: `id, event, headline, severity, onset, expires, ends, areas, sender, zones, zones_unresolved, geometry`. Events kept: Red Flag Warning, Fire Weather Watch, Extreme Fire Behavior. When NWS sends no polygon, the geometry is built from the affected zones.
- **lightning**: one feature per 0.1° cell: `lat, lon` (cell center), `count` (flashes), `latest_utc`. Also `coverage: {files_read, files_expected}`.
- **stations**: `id, name, network, raws, lat, lon, time_utc, temp_f, rh, wind_mph, wind_dir, gust_mph`. `raws` is true when a `CA_DCP` station is within 1.5 km of a RAWS station listed in `backend/data/stations/ca_raws.csv`.
- **smoke**: `density (heavy/medium/light), start_utc, end_utc, satellite, geometry`. Also `analysis_date`. Heaviest first.
- **facilities**: `kind (fire_station / air_attack_base / helitack_base), name, address, city, unit, lat, lon, source`. Also `built` and `datasets`.
- **psps**: `utility, county, customers_psps, customers_total, start, end, est_restore, geometry`.

## Caveats

- **California bounding box, not the border.** Hotspots and smoke are filtered or clipped to lon -124.5 to -114.1, lat 32.5 to 42.05. That box also takes in edges of Nevada, Oregon and Baja California.
- **FIRMS**: uses the public active-fire files, which need no key, so this layer never spends the server's FIRMS API quota. The S-NPP NRT feed has returned header-only files since Nov 2026, so its count is 0 even while NOAA-20/21 report fires. Detections are satellite thermal anomalies, not confirmed fires.
- **Lightning**: cells are 0.1° (about 11 km). Each request reads at most 40 s of new files. Files read once are kept in memory, so the first request after a restart for a long window can return `degraded` with partial `coverage` until the backlog is read. A file that fails to download counts as unknown, never as zero flashes.
- **Stations**: only observations from the last 3 h that have humidity or wind (most HADS hydro gauges report only temperature, so they are dropped). Wind is converted from knots. The FEMS RAWS API used for daily training data runs about one day behind, so it is not used for current observations.
- **Smoke**: HMS publishes the current day's file during the UTC day. Until it appears (Pacific evenings), the layer serves yesterday's analysis as `degraded`. Polygons are analyst-drawn from satellite imagery and say nothing about surface air quality.
- **Geometry** is rounded for display (about 1 km for NWS zones, about 100 m for alert polygons, smoke and PSPS) and is not suitable for legal or boundary use.
- **PSPS**: SCE is the only California utility found with an open, unauthenticated current PSPS layer. PG&E and SDG&E publish PSPS information only on their own websites and maps, with no open feed. The Cal OES statewide outage layer does not label PSPS outages, so it is not used. An empty `psps` list with `status: ok` means no active SCE PSPS areas. It says nothing about PG&E or SDG&E.
- **Facilities**: HIFLD Open, the usual fire-station source, was retired in 2025. Its fire stations came from the USGS dataset used here. The CAL FIRE layer has no explicit open license; it is published publicly under CAL FIRE's disclaimer that it makes no warranty about accuracy.
