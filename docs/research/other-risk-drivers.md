# What else drives wildfire risk? (research, 2026-11-30)

Owner's questions:
1. Does the warmth of coastal ocean water and lakes matter?
2. How do mudslides and rockslides affect wildfire?
3. What else affects the risk?

Each driver below is checked three ways:
- **Evidence:** what published research shows.
- **Coverage:** whether FireScope's 24 inputs already capture it.
- **Testability:** whether at least two free sources exist to test it on 20 years of fires.

Candidates are ranked by evidence strength per unit of cost.

## 1. Ocean and lake water temperature

**Coastal sea-surface temperature (SST): indirect, and mostly already measured.**
- **The proposed mechanism** runs through the marine layer: warm coastal water goes with weaker winds and less low cloud and fog over Southern California. Fewer clouds mean more sun and drier fuels ([NSF PAR](https://par.nsf.gov/servlets/purl/10575295); [Columbia Climate School](https://news.climate.columbia.edu/?p=69972)).
- **No study found** quantifies SST → fire risk directly. Fog trends are mixed, with warming not reducing fog everywhere ([NASA coastal fog paper](https://ntrs.nasa.gov/api/citations/20250008796/downloads/2025Sum_ARC_CaliforniaCoastEco_TechPaper_FD-final.pdf)).
- **What FireScope already sees:** the marine layer's effect on the tile itself (humidity, VPD, temperature), which is what fuels respond to. SST could add a coastal early signal: whether the marine layer will hold or break.
- **Data:** NOAA OISST daily 0.25°, 1981 onward, plus a second SST source. Use only for tiles within about 50 km of the coast.

**Pacific climate modes (ENSO, PDO): real, but at the scale of seasons and years.**
- **ENSO and PDO** are named as the main interannual-to-decadal influences on western US fire, through drought and VPD ([Westerling & Swetnam](https://www.ltrr.arizona.edu/~tswetnam/tws-pdf/westerling_swetnam.pdf); [Fire 2024](https://mdpi-res.com/d_attachment/fire/fire-07-00247/article_deploy/fire-07-00247.pdf)).
- **Prior-year ENSO** has been linked to later fire area and size ([Columbia thesis](https://academiccommons.columbia.edu/doi/10.7916/td5m-hf29/download)).
- **Other work** finds much of California's signal comes from a hemispheric wave pattern, with only weak tropical-Pacific links ([Columbia thesis](https://academiccommons.columbia.edu/doi/10.7916/ta8s-tc35)).
- **Why it matters for FireScope:** D16 found a year-level shift in probability levels, with 2024–25 over-predicted. A year-scale climate input is the natural candidate to explain such shifts.
- **Data:** NOAA ONI and MEI for ENSO, and NOAA PDO, all monthly and free.

**Lakes: no evidence of a fire-risk effect.**
- **Mechanism:** warmer lake water raises evaporation and could add a little local humidity, slightly lowering risk ([PNNL](https://www.pnnl.gov/news-media/lake-evaporation-patterns-will-shift-climate-change)).
- **Evidence:** nothing found quantifies it.
- **Coverage:** where it exists, it already shows up in the tile's measured humidity and VPD.
- **Verdict:** not a candidate.

## 2. Mudslides and rockslides

**Mostly a consequence of fire, not a cause.**
- **The causal link runs the other way:** fire strips vegetation, and the first heavy rain after a fire triggers debris flows. Small post-fire landslides now occur almost every year in Southern California, and major damaging debris flows every 10–13 years on average ([USGS](https://www.usgs.gov/news/post-wildfire-landslides-becoming-more-frequent-southern-california)).
- **Recovery:** susceptibility can return to unburned levels after about 5 years of regrowth ([USGS](https://pubs.usgs.gov/publication/70212555)).
- **No study found** shows that pre-fire slides change fuels or ignition risk.
- **Not a model input for fire starts.**

**A product opportunity: post-fire debris-flow risk.**
- California already maps the yearly chance of fire followed by a rain-triggered debris flow (CGS Map Sheet 69, [prefire modeling](https://www.conservation.ca.gov/cgs/bwg/prefire-modeling); [Rossi, IJWF](https://www.publish.csiro.au/WF/fulltext/WF24225)).
- FireScope could show it for burned zones before winter storms. That's a separate feature and needs the owner's call.

**The fire-history side does matter: time since last fire, covered below in §3.**

## 3. What else affects the risk (ranked candidates)

| # | Driver | Evidence | Already in FireScope? | Free sources (≥ 2) | Cost |
|---|---|---|---|---|---|
| 1 | **Time since last fire / burn history** (fuel age; recent burns cannot carry fire; very short intervals convert shrubland) | Southern California fire return interval cut to 30–35 years by human ignitions; chaparral is sensitive to reburns at 5–15 years ([FEIS](https://www.fs.usda.gov/database/feis/fire_regimes/CA_chaparral/all.html); [NPS](https://www.nps.gov/samo/learn/management/fireecology.htm)) | No | CAL FIRE FRAP perimeters (1878+) and NIFC InterAgency perimeter history, both already used for labels | Low: perimeters are cached |
| 2 | **Prior wet-season precipitation** (grass and shrub fuel crop) | Antecedent conditions back to the prior January correlate with July burned area ([Columbia](https://academiccommons.columbia.edu/doi/10.7916/ta8s-tc35)) | Partly (KBDI, soil, rain_7d are short-memory) | gridMET and PRISM (both already used) | Low |
| 3 | **Snowmelt timing / snowpack** (season length in mid-elevation forest) | Early-snowmelt years held 56 % of large fires and 72 % of area burned in western US forests ([Westerling 2006](https://pubs.usgs.gov/publication/70028174)) | No | ERA5-Land snow (already used) and NOAA SNODAS (2003+) | Low–medium |
| 4 | **ENSO / PDO state** (year-scale) | §1 | No | NOAA ONI/MEI, PDO | Very low |
| 5 | **Holidays and weekends** (human ignition timing) | Fireworks ignitions peak July 4–5; about 15,000 fires on that holiday 1992–2020 ([PLOS ONE](https://pmc.ncbi.nlm.nih.gov/articles/PMC10473470)); over 90 % of California ignitions are human ([MacDonald et al. 2023](https://connectsci.au/wf/article/32/7/1039/21926/Drivers-of-California-s-changing-wildfires-a-state)) | No | Federal holiday calendar; FPA FOD discovery dates (to verify) | Very low |
| 6 | **Tree mortality** (dead fuel; drives severity in mild weather) | Recently dead trees drove severity in the 2015 Rough and 2016 Cedar fires; weather dominated under extreme conditions ([UC Davis](https://www.ucdavis.edu/climate/news/dead-trees-fuel-wildfire-severity-in-sierra-nevada)) | Partly (veg_anom) | USFS Aerial Detection Survey (annual), Landsat/MODIS dieback | Medium |
| 7 | **Coastal SST / marine-layer outlook** | §1, indirect | Partly (humidity, VPD) | NOAA OISST and a second SST source | Medium |
| 8 | Lightning | In progress (D36) | Being added | GOES GLM and forecast CAPE / lifted index | — |
| — | Power lines, roads, people | Over 90 % of ignitions are human; power lines are a major source ([USGS causal analysis](https://pubs.usgs.gov/publication/70273298)) | Yes (power-line distance over-fitted, D14) | — | — |
| — | Lakes, mudslides / rockslides | §1, §2 | Not candidates for fire starts | — | — |

**Fit with the current plan:**
- **Candidates 1–5 are cheap,** because their sources are already in the pipeline or are tiny monthly or calendar tables.
- **They target the current gaps:**
  - Time since last fire and prior-winter precipitation address fuel state, which the model only sees through short-memory moisture.
  - ENSO addresses the year-level probability shifts found in D16.
  - Holidays address human ignition timing.
- **Testing:** each one is tested like every input since D14:
  - 20 years out of fold, both designs plus fires against random spots;
  - event-clustered intervals;
  - kept only if it earns its weight without costing another measure.

## 4. Further candidates from a second search (2026-11-30)

| # | Driver | Evidence | Free sources to check (≥ 2) |
|---|---|---|---|
| 9 | **Live fuel moisture** (observed water content of living plants) | Current moisture dominates fuel drying and antecedent moisture drives fuel build-up in California Random Forest studies; soil moisture and its lag were top predictors ([ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0048969722022483); [ResearchGate](https://www.researchgate.net/publication/359859954_High-resolution_mapping_of_wildfire_drivers_in_California_based_on_machine_learning)) | National Fuel Moisture Database site samples; satellite estimates of fuel moisture ([arXiv](https://arxiv.org/pdf/2305.11910)) |
| 10 | **Canopy and leaf moisture index (NDMI)** | Leading environmental driver in a California WUI susceptibility study ([ScienceDirect](https://www.sciencedirect.com/science/article/pii/S2212420926003201)) | MODIS and Landsat (Earth Engine) |
| 11 | **Fuel connectivity and biomass** (continuous vs patchy fuel) | Fuel connectivity and fire weather outrank local fuels for severity across 42 California fires ([Fire Ecology 2026](https://link.springer.com/article/10.1186/s42408-026-00610-4)); biomass cover was the top variable for the 2020 SCU Complex severity ([CDFW](https://nrm.dfg.ca.gov/FileHandler.ashx?DocumentID=202070&inline=)) | LANDFIRE fuel models and canopy cover; GEDI lidar |
| 12 | **Dew point extremes** | Seasonal maximum and mean dew point were critical factors in California models ([Atmosphere 2025](https://doi.org/10.3390/atmos16040441)) | ERA5 and RTMA (already ingested; a new derived input) |
| 13 | **Overnight humidity recovery** (fires grow when nights stay dry) | Standard fire-behaviour guidance; not found as a tested predictor in this search, so it needs our own test | Hourly RTMA and ERA5 (already ingested) |
| 14 | **Atmospheric instability (Haines-type)** (plume growth) | Not found as a tested predictor in this search; needs our own test | ERA5 pressure levels; forecast lifted index (already probed for D36) |

Candidates 12 and 13 reuse weather the pipeline already stores, so they are nearly free to test. Candidates 9–11
need new sources and come after the cheap ones.

