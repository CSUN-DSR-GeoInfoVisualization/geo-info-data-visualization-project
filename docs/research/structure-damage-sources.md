# Structure-damage data on the History page: sources and coverage (2026-12-01)

What the History page and its 3D view use for buildings damaged or destroyed by California fires, how
each source was checked, and what is not covered.

## Building locations (2013 to present): CAL FIRE DINS

- Source: CAL FIRE Damage Inspection (DINS), `POSTFIRE_MASTER_DATA_SHARE` FeatureServer (public ArcGIS).
  Archived per year in `backend/data/dins/` (`data/dins_archive.py`, daily sync).
- Completeness check (2026-12-01): the live layer grouped by incident has 445 fire incidents; all 445 are
  in the archive's per-incident tallies (0 missing). The layer's only other records are 1 earthquake
  and 1 flood record, which are excluded as not fire.
- 3D: 334 fires with inspected buildings joined to Overture Maps footprints (`backend/data/footprints/`,
  release 2026-11-18.0). Two levels of detail: the year view loads `/api/history/footprints/year-points`
  (every building as a point); footprint polygons load per fire (`/api/history/footprints`) only for the
  selected fire and for fires in view at zoom 12+. `/footprints/year` (all polygons merged) is no longer used
  by the page.

| Year | Fires | Structures | Points (gzip) | All polygons merged (gzip) |
|---|---|---|---|---|
| 2017 | 38 | 12,757 | 78 KB | 864 KB |
| 2018 | 35 | 28,393 | 155 KB | 1,278 KB |
| 2020 | 48 | 28,635 | 171 KB | 1,569 KB |
| 2025 | 58 | 31,749 | 169 KB | 2,165 KB |

## Counts only (before 2013): no building locations exist

`backend/data/structure_counts/pre2013.json`, built by `python -m data.structure_counts build`, served at
`/api/history/structure-counts`. The fire card shows these counts, labelled with their source and as
"counts only".

1. **ICS-209-PLUS v3.** St. Denis, L. A., Short, K. C., McConnell, K., Cook, M. C., Mietkiewicz, N. P.,
   Buckland, M., Balch, J. K. (2023). *All-hazards dataset mined from the US National Incident Management
   System 1999–2020.* Scientific Data 10, 112. https://doi.org/10.1038/s41597-023-01955-0.
   Data: figshare https://doi.org/10.6084/m9.figshare.19858927.v3 (CC BY 4.0), file
   `ics209plus-wildfire.zip` → `ics209-plus-wf_incidents_1999to2020.csv`, fields `STR_DESTROYED_TOTAL`,
   `STR_DAMAGED_TOTAL`, `POO_LATITUDE/LONGITUDE`.
   Kept: `POO_STATE = CA`, `START_YEAR` 1999–2012, destroyed + damaged > 0 → **405 incidents, 14,736
   structures destroyed, 1,310 damaged.** These are totals from the incident situation reports, not inspections.
2. **CAL FIRE, "Top 20 Most Destructive California Wildfires"** (PDF dated 10/9/2025, "structures"
   = homes, outbuildings and commercial properties destroyed). The 5 rows before 2013 were transcribed:
   Tunnel 1991 (2,900), Cedar 2003 (2,820), Witch 2007 (1,650), Old 2003 (1,003), Jones 1999 (954).

Cross-check where both sources cover a fire: Cedar 2,820 vs 2,820 and Old 1,003 vs 1,003 agree. Witch is
1,650 (CAL FIRE) vs 1,680 (ICS-209-PLUS). Jones is 954 (CAL FIRE) vs 428 (ICS-209-PLUS); the two
disagree, so the card shows both, each with its source.

Matching to perimeters: same year, same normalised name (the page's `key3d`), and, when the report has an
origin point, that point within 0.25° of the perimeter's bounds.

Not covered: structure damage before 1999 other than the Tunnel Fire (1991); no open, verifiable
incident-level source was found for earlier California fires.
