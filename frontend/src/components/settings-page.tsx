import { ModelComparison } from "./ModelComparison";
import { useEffect, useState } from "react";
import { User, MapPin, Bell, Shield, ChevronRight, Info, Satellite, Building2, Newspaper, Map, Brain, CloudSun } from "lucide-react";
import { Badge } from "./ui/badge";
import { Skeleton } from "./ui/skeleton";
import { MyLocations } from "./my-locations";
import { NotificationSettings } from "./notification-settings";
import { apiFetch } from "../services/api";

interface UserProfile {
  id: number;
  email: string;
  role: string;
}

type Tab = "profile" | "locations" | "notifications" | "about";

interface SettingsPageProps {
  defaultTab?: Tab;
}

const ROLE_COLORS: Record<string, string> = {
  Admin: "bg-red-100 text-red-700 border-red-200",
  Researcher: "bg-blue-100 text-blue-700 border-blue-200",
  Resident: "bg-green-100 text-green-700 border-green-200",
};

const ROLE_DESCRIPTIONS: Record<string, string> = {
  Admin: "Full access to all system features and user management.",
  Researcher: "Access to detailed prediction data and analytics.",
  Resident: "Access to risk predictions and alert notifications.",
};

const NAV_ITEMS: { id: Tab; label: string; icon: React.ElementType; description: string }[] = [
  { id: "profile", label: "Profile", icon: User, description: "Your account details" },
  { id: "locations", label: "My Locations", icon: MapPin, description: "Saved places & risk" },
  { id: "notifications", label: "Alert Preferences", icon: Bell, description: "Notification settings" },
  { id: "about", label: "About", icon: Info, description: "Data sources & credits" },
];

export function SettingsPage({ defaultTab = "profile" }: SettingsPageProps) {
  const [activeTab, setActiveTab] = useState<Tab>(defaultTab ?? "profile");
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [loadingProfile, setLoadingProfile] = useState(true);

  useEffect(() => {
    apiFetch("/me")
      .then(async (r) => { if (r.ok) setProfile(await r.json()); })
      .catch(() => {})
      .finally(() => setLoadingProfile(false));
  }, []);

  return (
    <div className="space-y-2">
      <div className="mb-6">
        <h1 className="text-2xl font-bold tracking-tight">Settings</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Manage your account, saved locations, and alert preferences
        </p>
      </div>

      <div className="flex gap-6 items-start">
        {/* Sidebar nav */}
        <aside className="w-52 shrink-0 hidden sm:block">
          <nav className="flex flex-col gap-1">
            {NAV_ITEMS.map(({ id, label, icon: Icon, description }) => (
              <button
                key={id}
                onClick={() => setActiveTab(id)}
                className={`flex items-center gap-3 w-full text-left px-3 py-2.5 rounded-lg transition-colors group ${
                  activeTab === id
                    ? "bg-red-50 text-red-600"
                    : "hover:bg-muted text-muted-foreground hover:text-foreground"
                }`}
              >
                <Icon className={`h-4 w-4 shrink-0 ${activeTab === id ? "text-red-500" : ""}`} />
                <div className="min-w-0 flex-1">
                  <p className={`text-sm font-medium truncate ${activeTab === id ? "text-red-600" : ""}`}>
                    {label}
                  </p>
                  <p className="text-xs text-muted-foreground truncate">{description}</p>
                </div>
                {activeTab === id && <ChevronRight className="h-3.5 w-3.5 text-red-400 shrink-0" />}
              </button>
            ))}
          </nav>
        </aside>

        {/* Content */}
        <div className="flex-1 min-w-0">

          {/* Profile */}
          {activeTab === "profile" && (
            <div className="border rounded-xl bg-white overflow-hidden">
              <div className="px-6 py-4 border-b bg-muted/30">
                <h2 className="font-semibold text-base">Account Information</h2>
                <p className="text-xs text-muted-foreground mt-0.5">Your registered account details</p>
              </div>
              <div className="divide-y">
                {loadingProfile ? (
                  <div className="px-6 py-6 space-y-4">
                    <Skeleton className="h-4 w-24" />
                    <Skeleton className="h-5 w-40" />
                    <Skeleton className="h-4 w-24" />
                    <Skeleton className="h-5 w-56" />
                  </div>
                ) : profile ? (
                  <>
                    <div className="px-6 py-4 flex items-center justify-between">
                      <div>
                        <p className="text-xs text-muted-foreground font-medium uppercase tracking-wide mb-1">User ID</p>
                        <p className="text-sm font-mono text-foreground">#{profile.id}</p>
                      </div>
                    </div>
                    <div className="px-6 py-4 flex items-center justify-between">
                      <div>
                        <p className="text-xs text-muted-foreground font-medium uppercase tracking-wide mb-1">Email</p>
                        <p className="text-sm text-foreground">{profile.email}</p>
                      </div>
                    </div>
                    <div className="px-6 py-4">
                      <p className="text-xs text-muted-foreground font-medium uppercase tracking-wide mb-2">Role</p>
                      <div className="flex items-center gap-3">
                        <Shield className="h-4 w-4 text-muted-foreground shrink-0" />
                        <span className={`text-xs font-semibold px-2.5 py-1 rounded-full border ${ROLE_COLORS[profile.role] ?? "bg-gray-100 text-gray-700 border-gray-200"}`}>
                          {profile.role}
                        </span>
                        <span className="text-xs text-muted-foreground">
                          {ROLE_DESCRIPTIONS[profile.role]}
                        </span>
                      </div>
                    </div>
                  </>
                ) : (
                  <div className="px-6 py-6 text-sm text-muted-foreground">Could not load profile.</div>
                )}
              </div>
            </div>
          )}

          {/* My Locations */}
          {activeTab === "locations" && (
            <div className="border rounded-xl bg-white overflow-hidden">
              <div className="px-6 py-4 border-b bg-muted/30">
                <h2 className="font-semibold text-base">My Locations</h2>
                <p className="text-xs text-muted-foreground mt-0.5">Save places and check their wildfire risk</p>
              </div>
              <div className="px-6 py-6">
                <MyLocations />
              </div>
            </div>
          )}

          {/* Alert Preferences — reuses the full NotificationSettings component */}
          {activeTab === "notifications" && (
            <NotificationSettings
              token={localStorage.getItem("token") || ""}
              onNavigateToLocations={() => setActiveTab("locations")}
            />
          )}

          {/* About — Data Sources & Credits */}
          {activeTab === "about" && (
            <div className="space-y-6">
              <div className="border rounded-xl bg-white overflow-hidden">
                <div className="px-6 py-4 border-b bg-muted/30">
                  <h2 className="font-semibold text-base">About FireScope</h2>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    FireScope aggregates open-source data from government agencies, satellite systems, and news providers to deliver real-time wildfire risk intelligence for California — visualizations, ML risk prediction, and an opt-in email alerts system.
                  </p>
                </div>
                <div className="px-6 py-5 text-sm text-muted-foreground space-y-3">
                  <p>
                    All data is sourced from publicly available APIs and open datasets. FireScope does not generate fire reports — it visualizes and analyzes data from the sources listed below. Risk labels follow the National Fire Danger Rating System (NFDRS) 5-tier scale: Low / Moderate / High / Very High / Extreme.
                  </p>
                  <div className="flex flex-wrap gap-x-6 gap-y-2 text-xs pt-2 border-t">
                    <div>
                      <span className="font-semibold text-foreground">Website: </span>
                      <a
                        href="https://firescope.dev"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-blue-600 hover:underline"
                      >
                        firescope.dev
                      </a>
                    </div>
                    <div>
                      <span className="font-semibold text-foreground">Alerts: </span>
                      <a href="mailto:alerts@firescope.dev" className="text-blue-600 hover:underline">alerts@firescope.dev</a>
                    </div>
                    <div>
                      <span className="font-semibold text-foreground">Source: </span>
                      <a
                        href="https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-blue-600 hover:underline"
                      >
                        GitHub repository
                      </a>
                    </div>
                  </div>
                </div>
              </div>

              {/* Satellite Data */}
              <div className="border rounded-xl bg-white overflow-hidden">
                <div className="px-6 py-4 border-b bg-muted/30 flex items-center gap-2">
                  <Satellite className="h-4 w-4 text-blue-500" />
                  <h3 className="font-semibold text-sm">Satellite Data</h3>
                </div>
                <div className="divide-y">
                  <AboutItem
                    name="NASA FIRMS (VIIRS NOAA-20 + archive)"
                    description="Real-time satellite fire detection: active fire hotspots with latitude, longitude, confidence level, and Fire Radiative Power (FRP), updated multiple times daily. Training labels come from the FIRMS standard-processing archive, vegetation fires only: MODIS (1 km) for 2001–2011, VIIRS S-NPP and NOAA-20 (375 m) from 2012."
                    badge="Real-time"
                    badgeColor="bg-red-100 text-red-700"
                  />
                  <AboutItem
                    name="MODIS MOD13Q1 EVI — Google Earth Engine (NASA ORNL DAAC backup)"
                    description="Enhanced Vegetation Index (EVI), the model's measure of fuel greenness and dryness. Read from the MODIS 16-day composites in Google Earth Engine (the live map uses the newest valid composite per pixel); the Oak Ridge National Laboratory DAAC web service serves the same product as a backup."
                    badge="250m resolution"
                    badgeColor="bg-green-100 text-green-700"
                  />
                </div>
              </div>

              {/* Weather, Stations & Terrain */}
              <div className="border rounded-xl bg-white overflow-hidden">
                <div className="px-6 py-4 border-b bg-muted/30 flex items-center gap-2">
                  <CloudSun className="h-4 w-4 text-sky-500" />
                  <h3 className="font-semibold text-sm">Weather, Stations & Terrain</h3>
                </div>
                <div className="divide-y">
                  <AboutItem
                    name="NOAA RTMA (via Google Earth Engine)"
                    description="The National Weather Service's Real-Time Mesoscale Analysis: a 2.5 km hourly analysis built from surface weather-station observations. The most accurate of the three training weather sources (2011 onward); its gust field starts in February 2014."
                    badge="2.5 km hourly"
                    badgeColor="bg-sky-100 text-sky-700"
                  />
                  <AboutItem
                    name="ERA5 reanalysis (Open-Meteo historical API)"
                    description="ECMWF's global reanalysis, read through Open-Meteo's historical weather API. A training weather source for every year from 2001, and the backup for the drought index."
                    badge="Reanalysis"
                    badgeColor="bg-sky-100 text-sky-700"
                  />
                  <AboutItem
                    name="NASA POWER (MERRA-2)"
                    description="NASA's MERRA-2 reanalysis via the POWER daily API. An independent third weather source for training, and the temperature and rainfall history behind the Keetch-Byram Drought Index."
                    badge="Reanalysis"
                    badgeColor="bg-sky-100 text-sky-700"
                  />
                  <AboutItem
                    name="gridMET (University of Idaho, via Google Earth Engine)"
                    description="Daily 4 km fire-weather data for the U.S.: 100- and 1000-hour dead fuel moisture, the official USFS Energy Release Component and Burning Index, and rainfall. A model input source and the official indices FireScope is benchmarked against."
                    badge="4 km daily"
                    badgeColor="bg-sky-100 text-sky-700"
                  />
                  <AboutItem
                    name="PRISM 1991–2020 normals + ERA5-Land"
                    description="Monthly climate normals (PRISM 800 m, ERA5-Land 9 km) behind 'temperature and humidity versus normal', and ERA5-Land soil moisture."
                    badge="Normals"
                    badgeColor="bg-sky-100 text-sky-700"
                  />
                  <AboutItem
                    name="NASA SMAP L4 + GLDAS-2.1 soil moisture"
                    description="Satellite-based surface soil moisture (SMAP, 2015 onward) and the GLDAS land model (2000 onward), so soil moisture has two sources for every year."
                    badge="Soil"
                    badgeColor="bg-sky-100 text-sky-700"
                  />
                  <AboutItem
                    name="USFS Fire Program Analysis fire-occurrence database (FPA FOD)"
                    description="Every reported U.S. wildfire, 1992–2024, with discovery date, point and final size (283,285 in California). The confirmed-wildfire labels for training and the historical start rate behind each tile's real-world chance."
                    badge="Fire records"
                    badgeColor="bg-sky-100 text-sky-700"
                  />
                  <AboutItem
                    name="Human footprint: GHSL, NLCD, WorldPop, MODIS land cover"
                    description="Built-up area (JRC GHSL + NLCD impervious surface), people within 1 km (WorldPop + GHSL population) and wildland share (NLCD + MODIS MCD12Q1 land cover). Each uses only editions dated before the day being scored, so a fire's own burn scar can never leak into its prediction."
                    badge="Human"
                    badgeColor="bg-sky-100 text-sky-700"
                  />
                  <AboutItem
                    name="Roads (U.S. Census TIGER + GRIP4) and transmission lines (CEC + HIFLD)"
                    description="Distance to the nearest road and to the nearest transmission line, two independent sources each. Power lines come from the California Energy Commission and DHS HIFLD (archived copy, DOI 10.3886/E240591V1); a daily job checks both for edits and keeps every changed snapshot."
                    badge="Infrastructure"
                    badgeColor="bg-sky-100 text-sky-700"
                  />
                  <AboutItem
                    name="NWS Red Flag Warnings (Iowa Environmental Mesonet archive, 2006+)"
                    description="Every Red Flag Warning that covered each map tile since 2006. Used only as a benchmark FireScope is measured against, never as a model input."
                    badge="Benchmark"
                    badgeColor="bg-amber-100 text-amber-700"
                  />
                  <AboutItem
                    name="Open-Meteo (live weather)"
                    description="Current temperature, humidity and wind for the live risk map, as daily values in the same definitions the model trains on."
                    badge="Live"
                    badgeColor="bg-red-100 text-red-700"
                  />
                  <AboutItem
                    name="Iowa Environmental Mesonet — ASOS/AWOS airport stations"
                    description="Hourly observations from California's airport weather stations (161 in the archive, 2001 to present), quality-controlled (range, spike and stuck-sensor checks). The ground truth each weather source is scored against; those scores set how much each source counts."
                    badge="Weather stations"
                    badgeColor="bg-emerald-100 text-emerald-700"
                  />
                  <AboutItem
                    name="Daily station archive (every California network)"
                    description="Since November 15, 2026, every day's observations from about 4,700 California stations are saved in FireScope's daily definitions: Iowa Environmental Mesonet hydro and climate gauges (HADS, about 3,800), airports (ASOS, about 150), cooperative observers (COOP, about 250), road-weather sensors (RWIS, about 40) and USFS fire-weather stations (RAWS, about 424 of 436). Each value passes range, spike, stuck-sensor and neighbour checks; failed values are blanked and flagged, never guessed. RAWS history is only public for 14 days, so pulling daily is what builds it."
                    badge="Daily stations"
                    badgeColor="bg-emerald-100 text-emerald-700"
                  />
                  <AboutItem
                    name="Daily tile log (every input, every tile)"
                    description="Every grid build (06:00 and 14:00 PST) saves all 24 model inputs and the risk for all 4,142 California tiles. This is the record a weekly retrain will learn from (being built), so the model trains on exactly what it saw live."
                    badge="Daily inputs"
                    badgeColor="bg-emerald-100 text-emerald-700"
                  />
                  <AboutItem
                    name="NOAA U.S. Climate Reference Network (USCRN)"
                    description="Seven reference-grade climate stations in California, independent of the airport network, used as a second check on temperature and humidity skill."
                    badge="Reference stations"
                    badgeColor="bg-emerald-100 text-emerald-700"
                  />
                  <AboutItem
                    name="USGS 3DEP elevation (Open-Elevation backup)"
                    description="Terrain elevation from the USGS 3D Elevation Program's point query service, with Open-Elevation as the backup."
                    badge="Terrain"
                    badgeColor="bg-stone-100 text-stone-700"
                  />
                </div>
              </div>

              {/* Fire Agencies */}
              <div className="border rounded-xl bg-white overflow-hidden">
                <div className="px-6 py-4 border-b bg-muted/30 flex items-center gap-2">
                  <Building2 className="h-4 w-4 text-orange-500" />
                  <h3 className="font-semibold text-sm">Fire Agencies</h3>
                </div>
                <div className="divide-y">
                  <AboutItem
                    name="CAL FIRE Incidents API"
                    description="California Department of Forestry and Fire Protection active incident data — fire name, county, acres, percent contained, latitude/longitude. Powers three things: (1) the Active Fires list, (2) containment-enrichment when NIFC perimeters report null containment, and (3) circle-polygon fallbacks on every fire map (dashboard, risk map, evacuation routes, research) for incidents from the alerts/news feed that don't yet have a WFIGS perimeter — radius is computed from AcresBurned (equal-area circle, 400 m floor)."
                    badge="State agency"
                    badgeColor="bg-orange-100 text-orange-700"
                  />
                  <AboutItem
                    name="NIFC WFIGS Interagency Perimeters (YearToDate)"
                    description="National Interagency Fire Center year-to-date California fire perimeter polygons with incident names, acreage, and containment status. The Active Fires map only renders perimeters where containment is below 100% — fully contained fires are hidden."
                    badge="Federal"
                    badgeColor="bg-amber-100 text-amber-700"
                  />
                  <AboutItem
                    name="NIFC WFIGS Incident Locations (YearToDate)"
                    description="Point-level WFIGS incident records with IRWIN IDs and PercentContained. Used to backfill containment percentages onto perimeter polygons that the perimeter layer reports as null, so the 4-tier color coding can actually kick in."
                    badge="Federal"
                    badgeColor="bg-amber-100 text-amber-700"
                  />
                  <AboutItem
                    name="CAL FIRE Historic Fire Perimeters (1878–present)"
                    description="California's authoritative fire-perimeter archive — 23k+ polygons back to 1878, every recorded fire of any size. Powers the History page's year-by-year selector (server-side via /api/history/perimeters, cached), and gives each training fire its final size."
                    badge="State agency"
                    badgeColor="bg-orange-100 text-orange-700"
                  />
                  <AboutItem
                    name="NIFC InterAgency Fire Perimeter History"
                    description="The federal interagency perimeter archive. Adds 2,475 California wildfires missing from CAL FIRE's archive and recovers the year of 63 undated fires, after removing prescribed burns, out-of-state fires and duplicates. Refreshed weekly."
                    badge="Federal agency"
                    badgeColor="bg-orange-100 text-orange-700"
                  />
                  <AboutItem
                    name="CAL FIRE DINS (Damage Inspection) — 2013 to present"
                    description="Fire-damaged structures from CAL FIRE's Damage Inspection (DINS) program: 77,500+ structures recorded Destroyed, Major, Minor or Affected by wildfire, 2013 to the latest published inspections (CAL FIRE's inspections begin in 2013). Each structure is assigned to the year its fire started, and each record shows the fire that damaged it, the fire's cause, how damaged it was and, where inspectors recorded it, how the fire reached it. Undamaged inspections are counted in each fire's summary but not drawn on the map. FireScope keeps a validated copy of every year and refreshes it daily."
                    badge="State agency · 2013→present"
                    badgeColor="bg-orange-100 text-orange-700"
                  />
                  <AboutItem
                    name="CalOES CA_Shelter_system (replaces FEMA NSS)"
                    description="Backend /api/shelters queries the CalOES-published CA_Shelter_system feature service on services2.arcgis.com — a statewide mirror of the legacy FEMA National Shelter System California subset, with 8,014 pre-staged emergency facilities (5,096 dual-purpose, 2,218 evacuation, 699 post-impact). We migrated off FEMA's own public NSS endpoint after CAL FIRE / FEMA reduced it to currently-open shelters only (~10 features nationwide, zero in CA). Field names are 10-char ArcGIS-shapefile style upstream and remapped server-side to the original FEMA NSS schema (shelter_name, address_1, evacuation_capacity, etc.) so the Shelters & Evacuation page consumes them directly. Refreshes every 6 h; treat as a slow-moving inventory snapshot."
                    badge="State agency"
                    badgeColor="bg-orange-100 text-orange-700"
                  />
                  <AboutItem
                    name="Cal OES CA_EVACUATIONS_PROD (active evacuation zones)"
                    description="Backend /api/evacuation-zones proxies the Cal OES statewide evacuation feature service on services3.arcgis.com — the same source Watch Duty consumes. It aggregates Genasys PROTECT (formerly Zonehaven) zone polygons plus county sheriff / EOC publication feeds into one statewide layer. Filtered to active statuses only: Evacuation Order, Warning, Advisory, Shelter in Place. Cleared zones drop off the upstream layer rather than persisting with an 'All Clear' status. Powers the live red banner + always-visible centroid pins on the Shelters & Evacuation page; auto-refresh every 60 s."
                    badge="State agency"
                    badgeColor="bg-orange-100 text-orange-700"
                  />
                </div>
              </div>

              {/* News & Weather */}
              <div className="border rounded-xl bg-white overflow-hidden">
                <div className="px-6 py-4 border-b bg-muted/30 flex items-center gap-2">
                  <Newspaper className="h-4 w-4 text-purple-500" />
                  <h3 className="font-semibold text-sm">News & Weather</h3>
                </div>
                <div className="divide-y">
                  <AboutItem
                    name="National Weather Service (NWS)"
                    description="NOAA weather alerts for California including Red Flag Warnings, Fire Weather Watches, and other hazardous weather advisories delivered via the ATOM feed."
                    badge="Government"
                    badgeColor="bg-blue-100 text-blue-700"
                  />
                  <AboutItem
                    name="GNews API"
                    description="Aggregated news articles from major outlets covering California wildfires, fire prevention, and emergency response. Used to power the news feed and breaking alerts."
                    badge="News aggregator"
                    badgeColor="bg-purple-100 text-purple-700"
                  />
                </div>
              </div>

              {/* Mapping & Visualization */}
              <div className="border rounded-xl bg-white overflow-hidden">
                <div className="px-6 py-4 border-b bg-muted/30 flex items-center gap-2">
                  <Map className="h-4 w-4 text-emerald-500" />
                  <h3 className="font-semibold text-sm">Mapping & Visualization</h3>
                </div>
                <div className="divide-y">
                  <AboutItem
                    name="Google Maps Platform"
                    description="Interactive base maps, geocoding, and satellite imagery powering all map views throughout the application."
                    badge="Mapping"
                    badgeColor="bg-emerald-100 text-emerald-700"
                  />
                  <AboutItem
                    name="deck.gl (v9)"
                    description="Open-source WebGL-powered geospatial visualization framework by Vis.gl. Renders fire hotspots, zone polygons, and fire perimeter overlays with high-performance GPU acceleration."
                    badge="Open source"
                    badgeColor="bg-gray-100 text-gray-700"
                  />
                </div>
              </div>

              {/* Machine Learning */}
              <div className="border rounded-xl bg-white overflow-hidden">
                <div className="px-6 py-4 border-b bg-muted/30 flex items-center gap-2">
                  <Brain className="h-4 w-4 text-red-500" />
                  <h3 className="font-semibold text-sm">Machine Learning</h3>
                </div>
                <div className="divide-y">
                  <AboutItem
                    name="FireScope v3.7 Risk Model (active)"
                    description="Two monotonic gradient-boosted models multiplied together: Model A estimates the chance a wildfire starts in a 0.1° tile today, Model B the chance it grows past 1,000 acres. They read 24 inputs, each blended from at least two sources: today's weather (temperature, wind, humidity), fire-day peak gust, offshore wind push, lowest humidity and drying power, 7-day rain, 100- and 1000-hour fuel moisture, drought (KBDI), soil moisture, temperature and humidity versus normal, vegetation greenness and greenness versus normal (new in v3.7, its strongest single input), elevation, slope and sun exposure, plus the human footprint: built-up area, people within 1 km, nearest road, nearest transmission line and wildland share. A final calibration step (fitted on scores neither model trained on) keeps the stated probabilities honest without changing the ranking. Trained on 12,969 confirmed wildfires from the USFS Fire Program Analysis database and matched no-fire days, 2001 to 2024. On the 2024–25 locked test it scored AUROC 0.643 and caught 21.2 % of large fire starts in its riskiest 10 % of tiles (7.7 % in the riskiest 3 %), more than ERC, Burning Index, 100- and 1000-hour fuel moisture, Fosberg and Hot-Dry-Windy. Across 20 years of fires it never trained on, its probabilities also beat every one of those indices (Brier and log loss). NWS Red Flag Warnings still catch more large fires at morning time (11.7 % vs 6.2 % in 2024–25); that is the open target."
                    badge="ML model"
                    badgeColor="bg-red-100 text-red-700"
                  />
                  <AboutItem
                    name="v3.4 Risk Model (fallback)"
                    description="A monotonicity-constrained gradient-boosted classifier (scikit-learn HistGradientBoosting) with 5-fold isotonic probability calibration, trained over 6 live inputs: EVI (vegetation greenness), air temperature, wind speed, relative humidity, elevation, and the KBDI drought index. The live model was promoted on 2026-11-26 after training on every fire and matched control from 2001 to the present (29,000+ rows). Output is mapped to the canonical 5-tier NFDRS scale (Low / Moderate / High / Very High / Extreme — equal 20% bands) that drives every polygon color, popup chip, side-panel badge, and alert email subject on the site. It now serves only as the fallback when the day's v3.7 scoring is missing; the researcher sliders score with the live v3.7 model."
                    badge="ML model"
                    badgeColor="bg-red-100 text-red-700"
                  />
                  <AboutItem
                    name="How a risk score is computed"
                    description="Twice a day (06:00 and 14:00 PT) the server scores every California land tile (4,142 tiles of 0.1°) with the same data readers used for training. Model A × Model B gives a chance, calibrated with King & Zeng's method and each region's historical start rate for the month, so it is a real-world probability (shown in the popup as '1 in N'). That chance is then ranked against ordinary days in the same region: Low below the 60th percentile, Moderate 60–80, High 80–90, Very High 90–97, Extreme 97 and up (the NFDRS percentile convention). The '% risk' shown on the map is that rank placed on the site's five 20 % bands, so the color, the label and the alert threshold always agree. Counties, ZIP codes, census tracts and cities & neighborhoods take the score of the tile under their center. If a day's scoring is missing or older than 36 hours, the previous model (v3.4) serves instead, so the map is never blank."
                    badge="Scoring"
                    badgeColor="bg-red-100 text-red-700"
                  />
                  <AboutItem
                    name="Researcher what-if sliders"
                    description="On the Research page, researchers can change any of the 24 inputs the live model uses, by slider or by typing an exact value in everyday units (°F, people, %), and see the zone re-scored by the live v3.7 model. Inputs are grouped by factor (wind, heat, moisture and drought, vegetation, terrain, people and infrastructure), each with a one-line reason it matters. Values are checked against physical ranges, and a researcher's changes can be saved for 24 hours (up to 20 zones)."
                    badge="Research"
                    badgeColor="bg-red-100 text-red-700"
                  />
                  <AboutItem
                    name="Live data inputs & where they come from"
                    description="Fire-day weather: NOAA RTMA (Google Earth Engine) and the Open-Meteo forecast (corrected toward ERA5), weighted by measured skill at weather stations. Fuel moisture, the official ERC and Burning Index, and 7-day rain: gridMET. Our own NFDRS fuel moisture: from Open-Meteo's 90-day history. Soil moisture: ERA5-Land and NASA SMAP, each at its newest published day. Normals: ERA5-Land and PRISM. Vegetation: MODIS EVI. Terrain: USGS 3DEP. Drought: KBDI from NASA POWER. Human footprint and power lines: precomputed per tile from GHSL, NLCD, WorldPop, MODIS land cover, TIGER and GRIP4 roads, and California Energy Commission + HIFLD transmission lines (refreshed daily). Server use of Open-Meteo's free tier is budgeted and capped per purpose."
                    badge="Data inputs"
                    badgeColor="bg-sky-100 text-sky-700"
                  />
                  <AboutItem
                    name="Daily training ingest (NASA FIRMS)"
                    description="Every day a GitHub Actions workflow (.github/workflows/daily-retrain.yml) pulls NASA FIRMS satellite fire detections from 6 days earlier, so every feature is measured weather rather than a forecast. Each detection is paired with a matched control: the same location on the same date one year earlier. The model therefore learns which conditions lead to fire, not where fires tend to happen. Rows that pass the data-quality checks are appended to the committed training set (backend/ml/training_data/weather_app_plan/california_weatherapp.csv), which holds every fire and control from 2001 to the present (29,000+ rows: MODIS satellite labels before 2012, VIIRS after). It runs all year, so winter conditions accumulate alongside summer fires."
                    badge="Cron · daily"
                    badgeColor="bg-amber-100 text-amber-700"
                  />
                  <AboutItem
                    name="Data-quality safeguards (every row is vetted)"
                    description="Before a row can train the model it must clear several checks: physical-range and missing-value sanity; a low-confidence filter on FIRMS fire labels (drops likely false positives); a California-land mask; and weather combined from three sources (NOAA RTMA, built from weather-station observations, plus the ERA5 and MERRA-2 reanalyses), each weighted by how accurately it matched real weather stations, with any source that grossly disagrees with the other two set aside. Every feature has a backup source that measures the same quantity (weather, vegetation, drought, elevation); if no source is available the point is skipped, never filled with an estimate. Rejected rows are quarantined for review and every failure or fallback is emailed to the maintainers."
                    badge="Data quality"
                    badgeColor="bg-sky-100 text-sky-700"
                  />
                  <AboutItem
                    name="Weekly monitoring & gated auto-promotion"
                    description="Every check, the autopilot reads the server failure log and fixes problems at the root. Candidate models are judged by the gates on fires they never saw (held-out years, places and a locked 2024–25 test) against every official fire-danger system. A candidate goes live automatically only when gates 1–9 pass and it beats the live model; after the first model beats every official system, all gates are required. After each release a post-deploy check verifies the live map, and the previous model stays on disk as the rollback. The live model is v3.7 (released 2026-11-29)."
                    badge="Auto · weekly"
                    badgeColor="bg-red-100 text-red-700"
                  />
                </div>
              </div>

              {/* How FireScope compares */}
              <div className="border rounded-xl bg-white overflow-hidden">
                <div className="px-6 py-4 border-b bg-muted/30 flex items-center gap-2">
                  <Brain className="h-4 w-4 text-red-500" />
                  <h3 className="font-semibold text-sm">How FireScope compares (live model)</h3>
                </div>
                <div className="px-6 py-5">
                  <ModelComparison />
                </div>
              </div>

              {/* Alerts System */}
              <div className="border rounded-xl bg-white overflow-hidden">
                <div className="px-6 py-4 border-b bg-muted/30 flex items-center gap-2">
                  <Brain className="h-4 w-4 text-amber-600" />
                  <h3 className="font-semibold text-sm">Alerts System</h3>
                </div>
                <div className="divide-y">
                  <AboutItem
                    name="Resend (transactional email)"
                    description="All alert emails are sent from alerts@firescope.dev through Resend, with DKIM + SPF + MX records published on the firescope.dev domain (Porkbun DNS). Free tier covers up to 3,000 sends/month — well above our current volume. Subjects and bodies are rendered server-side from backend/routes/internal_alerts.py templates."
                    badge="Email provider"
                    badgeColor="bg-amber-100 text-amber-700"
                  />
                  <AboutItem
                    name="High-Risk Zone Alerts (every 30 min)"
                    description="GitHub Actions workflow .github/workflows/alerts-high-risk.yml hits POST /api/internal/alerts/high-risk on a */30 * * * * schedule. For every opted-in user with high_risk_enabled, the cron scores each saved location across all four zone types (county / ZIP / neighborhood / census tract) and emails when any zone crosses the Very High (60%+) threshold. Body lists every zone's 5-tier label and percentage; state-driven dedup so users only get re-emailed when the picture actually changes."
                    badge="Cron · 30 min"
                    badgeColor="bg-red-100 text-red-700"
                  />
                  <AboutItem
                    name="Breaking Fire News Alerts (hourly)"
                    description="Workflow alerts-breaking-news.yml runs 0 * * * *. For each opted-in user with breaking_news_enabled the cron pulls news_articles where is_breaking=true and published_at > the user's last news send (24h floor), capped at 8 per email. Links route through firescope.dev/?page=news#article-<id> so recipients land on our summary instead of a raw upstream JSON page."
                    badge="Cron · hourly"
                    badgeColor="bg-amber-100 text-amber-700"
                  />
                  <AboutItem
                    name="Evacuation & Shelter Alerts (every 10 min)"
                    description="Workflow alerts-evacuation.yml runs */10 * * * *. Two sub-channels share the same cron: (1) per-zone evac alerts — ray-casting PIP of each saved location against active CalOES zones, county-match fallback so users in the affected county also get notified, body includes the 3 nearest OPEN shelters by haversine; (2) shelter-opened alerts — newly OPEN shelters in the same county as a saved location, batched per cron tick. Per-(user,zone) and per-(user,shelter) dedup so each event fires exactly once."
                    badge="Cron · 10 min"
                    badgeColor="bg-orange-100 text-orange-700"
                  />
                </div>
              </div>

              {/* Infrastructure */}
              <div className="border rounded-xl bg-white overflow-hidden">
                <div className="px-6 py-4 border-b bg-muted/30 flex items-center gap-2">
                  <Building2 className="h-4 w-4 text-zinc-500" />
                  <h3 className="font-semibold text-sm">Infrastructure</h3>
                </div>
                <div className="divide-y">
                  <AboutItem
                    name="Custom domain — firescope.dev"
                    description="Domain purchased on Porkbun, DNS points at Netlify (ALIAS apex + CNAME www). HTTPS via Let's Encrypt; .dev is HSTS-preloaded so all traffic is forced over TLS."
                    badge="Porkbun + Netlify"
                    badgeColor="bg-zinc-100 text-zinc-700"
                  />
                  <AboutItem
                    name="Frontend — React + Vite + Netlify"
                    description="React 18 + TypeScript + Vite, deployed to Netlify with auto-build on every push to the domain-deployment branch (auto-synced from main by a GitHub Actions workflow). Map rendering via @vis.gl/react-google-maps + deck.gl v9."
                    badge="Hosting"
                    badgeColor="bg-zinc-100 text-zinc-700"
                  />
                  <AboutItem
                    name="Backend — Flask + Render"
                    description="Flask 3 + SQLAlchemy + gunicorn on Render's Standard plan, fronted by a Postgres database (Basic-256MB) for endpoint caching and user/notification state. preDeployCommand runs flask db upgrade on every deploy; pool sized 20 + 30 overflow + 5-minute recycle to survive cold-cache compute storms."
                    badge="Hosting"
                    badgeColor="bg-zinc-100 text-zinc-700"
                  />
                  <AboutItem
                    name="Failure log and data-source budgets"
                    description="Every failure or fallback the server logs is kept for 30 days in a private, signed log and emailed as an hourly digest; credentials, emails and tokens are stripped first. Open-Meteo's free tier is shared by purpose (live map first, then the daily grid, the ingest, then fallbacks) with warnings at 70 % and 90 % of the daily cap. A source that refuses access (for example Cal OES News, whose firewall intermittently blocks our server) is never worked around: it is paused and retried after 3 hours."
                    badge="Reliability"
                    badgeColor="bg-gray-100 text-gray-700"
                  />
                  <AboutItem
                    name="Three-tier cache (memory → Postgres → live)"
                    description="services/cache.py implements a shared 3-tier cache for every heavy endpoint (risk-by-county, risk-by-zone/*, shelters, evac-zones, fire-perimeters, news, history). Memory expires fast (60s–15min depending on freshness needs), Postgres survives redeploys, live recompute is single-flight so concurrent requests share one upstream call. Brotli pre-compressed bodies + weak ETag matching keep the wire small."
                    badge="Perf"
                    badgeColor="bg-zinc-100 text-zinc-700"
                  />
                </div>
              </div>

              {/* Zone Data */}
              <div className="border rounded-xl bg-white overflow-hidden">
                <div className="px-6 py-4 border-b bg-muted/30 flex items-center gap-2">
                  <MapPin className="h-4 w-4 text-indigo-500" />
                  <h3 className="font-semibold text-sm">Geographic Boundaries</h3>
                </div>
                <div className="px-6 py-4 text-sm text-muted-foreground">
                  Risk zones are available at four levels: 58 counties, 1,769 ZIP codes, 8,041 census tracts, and 2,834 cities &amp; neighborhoods. That last level merges every California city and town (U.S. Census places, latest TIGER) with real neighborhoods: 25 cities are split into their 1,212 neighborhoods (official San Jose and San Francisco layers, Zillow neighborhoods under CC BY-SA 3.0 elsewhere; more cities being added), each clipped to its city so no two zones overlap. Every zone shows the same full breakdown of model inputs.
                </div>
              </div>
            </div>
          )}

        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  About section helper                                               */
/* ------------------------------------------------------------------ */
function AboutItem({ name, description, badge, badgeColor }: {
  name: string;
  description: string;
  badge: string;
  badgeColor: string;
}) {
  return (
    <div className="px-6 py-4">
      <div className="flex items-center gap-2 mb-1">
        <p className="text-sm font-medium">{name}</p>
        <Badge variant="outline" className={`text-[10px] px-1.5 py-0 ${badgeColor}`}>{badge}</Badge>
      </div>
      <p className="text-xs text-muted-foreground leading-relaxed">{description}</p>
    </div>
  );
}
