import { ModelComparison } from "./ModelComparison";
import { useEffect, useState, type CSSProperties, type ElementType, type ReactNode } from "react";
import { User, MapPin, BellRinging, Shield, CaretRight, Info, GlobeHemisphereWest, Buildings, Newspaper, MapTrifold, Brain, CloudSun } from "@phosphor-icons/react";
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

// Inline colors: src/index.css is a precompiled Tailwind snapshot without these -700 text utilities.
const TONES: Record<string, { bg: string; fg: string }> = {
  red: { bg: "#fee2e2", fg: "#b91c1c" },
  green: { bg: "#dcfce7", fg: "#15803d" },
  sky: { bg: "#e0f2fe", fg: "#0369a1" },
  amber: { bg: "#fef3c7", fg: "#b45309" },
  emerald: { bg: "#d1fae5", fg: "#047857" },
  stone: { bg: "#f5f5f4", fg: "#44403c" },
  orange: { bg: "#ffedd5", fg: "#c2410c" },
  blue: { bg: "#dbeafe", fg: "#1d4ed8" },
  purple: { bg: "#f3e8ff", fg: "#7e22ce" },
  gray: { bg: "#f3f4f6", fg: "#374151" },
  zinc: { bg: "#f4f4f5", fg: "#3f3f46" },
};

const ROLE_TONES: Record<string, string> = { Admin: "red", Researcher: "blue", Resident: "green" };

const ROLE_DESCRIPTIONS: Record<string, string> = {
  Admin: "Full access to all system features and user management.",
  Researcher: "Access to detailed prediction data and analytics.",
  Resident: "Access to risk predictions and alert notifications.",
};

const NAV_ITEMS: { id: Tab; label: string; icon: ElementType; description: string }[] = [
  { id: "profile", label: "Profile", icon: User, description: "Your account details" },
  { id: "locations", label: "My Locations", icon: MapPin, description: "Saved places & risk" },
  { id: "notifications", label: "Alert Preferences", icon: BellRinging, description: "Notification settings" },
  { id: "about", label: "About", icon: Info, description: "Data sources & credits" },
];

const FIELD_LABEL: CSSProperties = { textTransform: "uppercase", letterSpacing: "0.05em" };

// Layout rules the precompiled Tailwind CSS lacks (responsive nav, focus ring, dividers, padding).
const STYLES = `
.fs-set-layout{display:flex;flex-direction:column;gap:16px}
.fs-set-nav{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.fs-set-tab{display:flex;align-items:center;gap:10px;width:100%;min-height:44px;padding:8px 12px;text-align:left;border-radius:8px;border:1px solid var(--border);background:#fff;color:#4b5563;cursor:pointer;transition:background-color .15s ease-out,color .15s ease-out}
.fs-set-tab:hover{background:var(--muted);color:var(--foreground)}
.fs-set-tab[aria-current="page"]{background:#fef2f2;border-color:#fecaca;color:#b91c1c}
.fs-set-tab[aria-current="page"] .fs-set-desc{color:#991b1b}
.fs-set-tab:focus-visible,.fs-set-focus:focus-visible{outline:2px solid #b91c1c;outline-offset:2px}
.fs-set-desc,.fs-set-chev{display:none}
.fs-set-head,.fs-set-pad{padding:14px 16px}
.fs-set-divide>*+*{border-top:1px solid var(--border)}
/* About sections as dropdowns (owner 2026-12-09): native details/summary, so keyboard + screen readers work as-is */
.fs-set-sum{list-style:none;cursor:pointer;min-height:44px;display:flex;align-items:center;justify-content:space-between;gap:12px;transition:background-color .15s ease-out}
.fs-set-sum::-webkit-details-marker{display:none}
.fs-set-sum:hover{background:var(--muted)}
.fs-set-sum:focus-visible{outline:2px solid #b91c1c;outline-offset:-2px}
.fs-set-caret{flex-shrink:0;color:#6b7280;transition:transform .2s cubic-bezier(.25,1,.5,1)}
details[open]>.fs-set-sum{border-bottom:1px solid var(--border)}
details[open]>.fs-set-sum .fs-set-caret{transform:rotate(90deg)}
@media (prefers-reduced-motion:reduce){.fs-set-caret,.fs-set-sum{transition:none}}
@media (min-width:640px){
  .fs-set-layout{flex-direction:row;align-items:flex-start;gap:24px}
  .fs-set-aside{width:13rem;flex-shrink:0;position:sticky;top:5rem}
  .fs-set-nav{display:flex;flex-direction:column;gap:4px}
  .fs-set-tab{border-color:transparent;background:transparent}
  .fs-set-desc,.fs-set-chev{display:block}
  .fs-set-head,.fs-set-pad{padding:16px 24px}
}
`;

export function SettingsPage({ defaultTab = "profile" }: SettingsPageProps) {
  const [activeTab, setActiveTab] = useState<Tab>(defaultTab ?? "profile");
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const isGuest = !localStorage.getItem("token");
  const [loadingProfile, setLoadingProfile] = useState(!isGuest);

  useEffect(() => {
    if (isGuest) return; // guests have no server account; /me would only 401
    apiFetch("/me")
      .then(async (r) => { if (r.ok) setProfile(await r.json()); })
      .catch(() => {})
      .finally(() => setLoadingProfile(false));
  }, [isGuest]);

  const roleTone = TONES[ROLE_TONES[profile?.role ?? ""] ?? "gray"];

  return (
    <div>
      <style>{STYLES}</style>
      <div style={{ marginBottom: 24 }}>
        <h1 className="text-2xl font-bold tracking-tight">Settings</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Manage your account, saved locations and alert preferences, and see where FireScope's data comes from
        </p>
      </div>

      <div className="fs-set-layout">
        <aside className="fs-set-aside">
          <nav className="fs-set-nav" aria-label="Settings sections">
            {NAV_ITEMS.map(({ id, label, icon: Icon, description }) => (
              <button
                key={id}
                type="button"
                onClick={() => setActiveTab(id)}
                aria-current={activeTab === id ? "page" : undefined}
                className="fs-set-tab"
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-medium">{label}</span>
                  <span className="fs-set-desc text-xs text-muted-foreground">{description}</span>
                </span>
                {activeTab === id && <CaretRight className="fs-set-chev h-4 w-4 shrink-0" aria-hidden="true" />}
              </button>
            ))}
          </nav>
        </aside>

        {/* Content */}
        <div className="flex-1 min-w-0 w-full">

          {/* Profile */}
          {activeTab === "profile" && (
            <Panel level={2} title="Account Information" subtitle="Your registered account details">
              {loadingProfile ? (
                <div className="fs-set-pad" aria-busy="true" aria-label="Loading profile" style={{ display: "grid", gap: 12 }}>
                  <Skeleton className="h-4 w-24" />
                  <Skeleton className="h-5 w-40" />
                  <Skeleton className="h-4 w-24" />
                  <Skeleton className="h-5 w-40" />
                </div>
              ) : profile ? (
                <>
                  <div className="fs-set-pad">
                    <p className="text-xs text-muted-foreground font-medium mb-1" style={FIELD_LABEL}>User ID</p>
                    <p className="text-sm text-foreground" style={{ fontFamily: "ui-monospace, monospace" }}>#{profile.id}</p>
                  </div>
                  <div className="fs-set-pad">
                    <p className="text-xs text-muted-foreground font-medium mb-1" style={FIELD_LABEL}>Email</p>
                    <p className="text-sm text-foreground" style={{ overflowWrap: "anywhere" }}>{profile.email}</p>
                  </div>
                  <div className="fs-set-pad">
                    <p className="text-xs text-muted-foreground font-medium mb-2" style={FIELD_LABEL}>Role</p>
                    <div className="flex flex-wrap items-center gap-2">
                      <Shield className="h-4 w-4 text-muted-foreground shrink-0" aria-hidden="true" />
                      <span className="text-xs rounded-full" style={{ fontWeight: 600, padding: "2px 10px", background: roleTone.bg, color: roleTone.fg }}>
                        {profile.role}
                      </span>
                      <span className="text-xs text-muted-foreground">
                        {ROLE_DESCRIPTIONS[profile.role]}
                      </span>
                    </div>
                  </div>
                </>
              ) : (
                <p className="fs-set-pad text-sm text-muted-foreground">
                  {isGuest
                    ? "You are browsing as a guest, so there is no account to show. Sign in to see your account, save locations and get email alerts."
                    : "Could not load your profile. Check your connection and reload the page."}
                </p>
              )}
            </Panel>
          )}

          {/* My Locations — the component brings its own heading and card */}
          {activeTab === "locations" && <MyLocations />}

          {/* Alert Preferences — reuses the full NotificationSettings component */}
          {activeTab === "notifications" && (
            <NotificationSettings
              token={localStorage.getItem("token") || ""}
              onNavigateToLocations={() => setActiveTab("locations")}
            />
          )}

          {/* About — Data Sources & Credits */}
          {activeTab === "about" && (
            <div style={{ display: "grid", gap: 24 }}>
              <Panel
                level={2}
                title="About FireScope"
                subtitle="FireScope aggregates open-source data from government agencies, satellite systems, and news providers to deliver real-time wildfire risk intelligence for California — visualizations, ML risk prediction, and an opt-in email alerts system."
              >
                <div className="fs-set-pad text-sm text-muted-foreground" style={{ display: "grid", gap: 12 }}>
                  <p className="text-foreground">
                    In short: every day FireScope estimates the chance that a wildfire which grows past 1,000 acres starts in each part of
                    California, and shows it as a risk level from Low to Extreme. The sections below list every data source and how the
                    model is tested, for anyone who wants the details.
                  </p>
                  <p>
                    All data is sourced from publicly available APIs and open datasets. FireScope does not generate fire reports — it visualizes and analyzes data from the sources listed below. Risk labels follow the National Fire Danger Rating System (NFDRS) 5-tier scale: Low / Moderate / High / Very High / Extreme.
                  </p>
                  <div className="pt-4 border-t" style={{ display: "grid", gap: 6 }}>
                    <p className="text-foreground" style={{ fontSize: "1rem", fontWeight: 600 }}>
                      Ido Cohen, project lead and lead researcher
                    </p>
                    <p>
                      Ido Cohen pioneered FireScope and leads its research, risk model development and engineering.
                    </p>
                    <p>
                      <span className="text-foreground" style={{ fontWeight: 600 }}>Project: </span>
                      Wildfire Prediction Senior Research Project, California State University, Northridge.
                      <br />
                      <span className="text-foreground" style={{ fontWeight: 600 }}>Team: </span>
                      Alex Hernandez-Abrego, Sannia Jean, Ivan Lopez, Tony Song.
                    </p>
                  </div>
                  <div className="flex flex-wrap text-xs pt-4 border-t" style={{ columnGap: 24, rowGap: 4 }}>
                    <div>
                      <span className="text-foreground" style={{ fontWeight: 600 }}>Website: </span>
                      <a
                        href="https://firescope.dev"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="fs-set-focus text-blue-600 hover:underline"
                        style={{ display: "inline-block", padding: "12px 0" }}
                      >
                        firescope.dev
                      </a>
                    </div>
                    <div>
                      <span className="text-foreground" style={{ fontWeight: 600 }}>Alerts: </span>
                      <a href="mailto:alerts@firescope.dev" className="fs-set-focus text-blue-600 hover:underline" style={{ display: "inline-block", padding: "12px 0" }}>alerts@firescope.dev</a>
                    </div>
                    <div>
                      <span className="text-foreground" style={{ fontWeight: 600 }}>Source: </span>
                      <a
                        href="https://github.com/CSUN-DSR-GeoInfoVisualization/geo-info-data-visualization-project"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="fs-set-focus text-blue-600 hover:underline"
                        style={{ display: "inline-block", padding: "12px 0" }}
                      >
                        GitHub repository
                      </a>
                    </div>
                  </div>
                </div>
              </Panel>

              {/* Satellite Data */}
              <Panel collapsible icon={GlobeHemisphereWest} iconColor="#3b82f6" title="Satellite Data">
                  <AboutItem
                    name="NASA FIRMS (VIIRS NOAA-20 + archive)"
                    description="Real-time satellite fire detection: active fire hotspots with latitude, longitude, confidence level, and Fire Radiative Power (FRP), updated multiple times daily. Training labels come from the FIRMS standard-processing archive, vegetation fires only: MODIS (1 km) for 2001–2011, VIIRS S-NPP and NOAA-20 (375 m) from 2012."
                    badge="Real-time"
                    tone="red"
                  />
                  <AboutItem
                    name="MODIS MOD13Q1 EVI — Google Earth Engine (NASA ORNL DAAC backup)"
                    description="Enhanced Vegetation Index (EVI), the model's measure of fuel greenness and dryness. Read from the MODIS 16-day composites in Google Earth Engine (the live map uses the newest valid composite per pixel); the Oak Ridge National Laboratory DAAC web service serves the same product as a backup."
                    badge="250m resolution"
                    tone="green"
                  />
              </Panel>

              {/* Weather, Stations & Terrain */}
              <Panel collapsible icon={CloudSun} iconColor="#0ea5e9" title="Weather, Stations & Terrain">
                  <AboutItem
                    name="NOAA RTMA (via Google Earth Engine)"
                    description="The National Weather Service's Real-Time Mesoscale Analysis: a 2.5 km hourly analysis built from surface weather-station observations. The most accurate of the three training weather sources (2011 onward); its gust field starts in February 2014."
                    badge="2.5 km hourly"
                    tone="sky"
                  />
                  <AboutItem
                    name="ERA5 reanalysis (Open-Meteo historical API)"
                    description="ECMWF's global reanalysis, read through Open-Meteo's historical weather API. A training weather source for every year from 2001, and the backup for the drought index."
                    badge="Reanalysis"
                    tone="sky"
                  />
                  <AboutItem
                    name="NASA POWER (MERRA-2)"
                    description="NASA's MERRA-2 reanalysis via the POWER daily API. An independent third weather source for training, and the temperature and rainfall history behind the Keetch-Byram Drought Index."
                    badge="Reanalysis"
                    tone="sky"
                  />
                  <AboutItem
                    name="gridMET (University of Idaho, via Google Earth Engine)"
                    description="Daily 4 km fire-weather data for the U.S.: 100- and 1000-hour dead fuel moisture, the official USFS Energy Release Component and Burning Index, and rainfall. A model input source and the official indices FireScope is benchmarked against."
                    badge="4 km daily"
                    tone="sky"
                  />
                  <AboutItem
                    name="PRISM 1991–2020 normals + ERA5-Land"
                    description="Monthly climate normals (PRISM 800 m, ERA5-Land 9 km) behind 'temperature and humidity versus normal', and ERA5-Land soil moisture."
                    badge="Normals"
                    tone="sky"
                  />
                  <AboutItem
                    name="NASA SMAP L4 + GLDAS-2.1 soil moisture"
                    description="Satellite-based surface soil moisture (SMAP, 2015 onward) and the GLDAS land model (2000 onward), so soil moisture has two sources for every year."
                    badge="Soil"
                    tone="sky"
                  />
                  <AboutItem
                    name="USFS Fire Program Analysis fire-occurrence database (FPA FOD)"
                    description="Every reported U.S. wildfire, 1992–2024, with discovery date, point and final size (283,285 in California). The confirmed-wildfire labels for training and the historical start rate behind each tile's real-world chance."
                    badge="Fire records"
                    tone="sky"
                  />
                  <AboutItem
                    name="Human footprint: GHSL, NLCD, WorldPop, MODIS land cover"
                    description="Built-up area (JRC GHSL + NLCD impervious surface), people within 1 km (WorldPop + GHSL population) and wildland share (NLCD + MODIS MCD12Q1 land cover). Each uses only editions dated before the day being scored, so a fire's own burn scar can never leak into its prediction."
                    badge="Human"
                    tone="sky"
                  />
                  <AboutItem
                    name="Roads (U.S. Census TIGER + GRIP4) and transmission lines (CEC + HIFLD)"
                    description="Distance to the nearest road and to the nearest transmission line, two independent sources each. Power lines come from the California Energy Commission and DHS HIFLD (archived copy, DOI 10.3886/E240591V1); a daily job checks both for edits and keeps every changed snapshot."
                    badge="Infrastructure"
                    tone="sky"
                  />
                  <AboutItem
                    name="NWS Red Flag Warnings (Iowa Environmental Mesonet archive, 2006+)"
                    description="Every Red Flag Warning that covered each map tile since 2006. Used only as a benchmark FireScope is measured against, never as a model input."
                    badge="Benchmark"
                    tone="amber"
                  />
                  <AboutItem
                    name="Open-Meteo (live weather)"
                    description="Current temperature, humidity and wind for the live risk map, as daily values in the same definitions the model trains on."
                    badge="Live"
                    tone="red"
                  />
                  <AboutItem
                    name="Iowa Environmental Mesonet — ASOS/AWOS airport stations"
                    description="Hourly observations from California's airport weather stations (161 in the archive, 2001 to present), quality-controlled (range, spike and stuck-sensor checks). The ground truth each weather source is scored against; those scores set how much each source counts."
                    badge="Weather stations"
                    tone="emerald"
                  />
                  <AboutItem
                    name="Daily station archive (every California network)"
                    description="Since November 15, 2026, every day's observations from about 4,700 California stations are saved in FireScope's daily definitions: Iowa Environmental Mesonet hydro and climate gauges (HADS, about 3,800), airports (ASOS, about 150), cooperative observers (COOP, about 250), road-weather sensors (RWIS, about 40) and USFS fire-weather stations (RAWS, about 424 of 436). Each value passes range, spike, stuck-sensor and neighbour checks; failed values are blanked and flagged, never guessed. RAWS history is only public for 14 days, so pulling daily is what builds it."
                    badge="Daily stations"
                    tone="emerald"
                  />
                  <AboutItem
                    name="Daily tile log (every input, every tile)"
                    description="Every grid build (06:00 and 14:00 PST) saves all 24 model inputs and the risk for all 4,142 California tiles. This is the record a weekly retrain will learn from (being built), so the model trains on exactly what it saw live."
                    badge="Daily inputs"
                    tone="emerald"
                  />
                  <AboutItem
                    name="NOAA U.S. Climate Reference Network (USCRN)"
                    description="Seven reference-grade climate stations in California, independent of the airport network, used as a second check on temperature and humidity skill."
                    badge="Reference stations"
                    tone="emerald"
                  />
                  <AboutItem
                    name="USGS 3DEP elevation (Open-Elevation backup)"
                    description="Terrain elevation from the USGS 3D Elevation Program's point query service, with Open-Elevation as the backup."
                    badge="Terrain"
                    tone="stone"
                  />
              </Panel>

              {/* Fire Agencies */}
              <Panel collapsible icon={Buildings} iconColor="#f97316" title="Fire Agencies">
                  <AboutItem
                    name="CAL FIRE Incidents API"
                    description="California Department of Forestry and Fire Protection active incident data — fire name, county, acres, percent contained, latitude/longitude. Powers three things: (1) the Active Fires list, (2) containment-enrichment when NIFC perimeters report null containment, and (3) circle-polygon fallbacks on every fire map (dashboard, risk map, evacuation routes, research) for incidents from the alerts/news feed that don't yet have a WFIGS perimeter — radius is computed from AcresBurned (equal-area circle, 400 m floor)."
                    badge="State agency"
                    tone="orange"
                  />
                  <AboutItem
                    name="NIFC WFIGS Interagency Perimeters (YearToDate)"
                    description="National Interagency Fire Center year-to-date California fire perimeter polygons with incident names, acreage, and containment status. The Active Fires map only renders perimeters where containment is below 100% — fully contained fires are hidden."
                    badge="Federal"
                    tone="amber"
                  />
                  <AboutItem
                    name="NIFC WFIGS Incident Locations (YearToDate)"
                    description="Point-level WFIGS incident records with IRWIN IDs and PercentContained. Used to backfill containment percentages onto perimeter polygons that the perimeter layer reports as null, so the 4-tier color coding can actually kick in."
                    badge="Federal"
                    tone="amber"
                  />
                  <AboutItem
                    name="CAL FIRE Historic Fire Perimeters (1878–present)"
                    description="California's authoritative fire-perimeter archive — 23k+ polygons back to 1878, every recorded fire of any size. Powers the History page's year-by-year selector (server-side via /api/history/perimeters, cached), and gives each training fire its final size."
                    badge="State agency"
                    tone="orange"
                  />
                  <AboutItem
                    name="NIFC InterAgency Fire Perimeter History"
                    description="The federal interagency perimeter archive. Adds 2,475 California wildfires missing from CAL FIRE's archive and recovers the year of 63 undated fires, after removing prescribed burns, out-of-state fires and duplicates. Refreshed weekly."
                    badge="Federal agency"
                    tone="orange"
                  />
                  <AboutItem
                    name="CAL FIRE DINS (Damage Inspection) — 2013 to present"
                    description="Fire-damaged structures from CAL FIRE's Damage Inspection (DINS) program: 77,500+ structures recorded Destroyed, Major, Minor or Affected by wildfire, 2013 to the latest published inspections (CAL FIRE's inspections begin in 2013). Each structure is assigned to the year its fire started, and each record shows the fire that damaged it, the fire's cause, how damaged it was and, where inspectors recorded it, how the fire reached it. Undamaged inspections are counted in each fire's summary but not drawn on the map. FireScope keeps a validated copy of every year and refreshes it daily."
                    badge="State agency · 2013→present"
                    tone="orange"
                  />
                  <AboutItem
                    name="Emergency shelters: FEMA ESF#6 Shelter System + American Red Cross"
                    description="Two live public sources. The FEMA ESF#6 Shelter System (formerly the National Shelter System) lists every California shelter site, about 6,900, with whether each is open or closed. The American Red Cross National Sheltering System lists the Red Cross shelters open right now and updates about every minute. A shelter found in both (same name within 250 m) is shown once. If either source goes down, the Shelters & Evacuation page says which one and the maintainers are alerted."
                    badge="Federal + Red Cross"
                    tone="amber"
                  />
                  <AboutItem
                    name="Cal OES CA_EVACUATIONS_PROD (active evacuation zones)"
                    description="Backend /api/evacuation-zones proxies the Cal OES statewide evacuation feature service on services3.arcgis.com — the same source Watch Duty consumes. It aggregates Genasys PROTECT (formerly Zonehaven) zone polygons plus county sheriff / EOC publication feeds into one statewide layer. Filtered to active statuses only: Evacuation Order, Warning, Advisory, Shelter in Place. Cleared zones drop off the upstream layer rather than persisting with an 'All Clear' status. Powers the live red banner + always-visible centroid pins on the Shelters & Evacuation page; auto-refresh every 60 s."
                    badge="State agency"
                    tone="orange"
                  />
              </Panel>

              {/* News & Weather */}
              <Panel collapsible icon={Newspaper} iconColor="#a855f7" title="News & Weather">
                  <AboutItem
                    name="National Weather Service (NWS)"
                    description="NOAA weather alerts for California including Red Flag Warnings, Fire Weather Watches, and other hazardous weather advisories delivered via the ATOM feed."
                    badge="Government"
                    tone="blue"
                  />
                  <AboutItem
                    name="GNews API"
                    description="Aggregated news articles from major outlets covering California wildfires, fire prevention, and emergency response. Used to power the news feed and breaking alerts."
                    badge="News aggregator"
                    tone="purple"
                  />
              </Panel>

              {/* Mapping & Visualization */}
              <Panel collapsible icon={MapTrifold} iconColor="#10b981" title="Mapping & Visualization">
                  <AboutItem
                    name="Google Maps Platform"
                    description="Interactive base maps, geocoding, and satellite imagery powering all map views throughout the application."
                    badge="Mapping"
                    tone="emerald"
                  />
                  <AboutItem
                    name="deck.gl (v9)"
                    description="Open-source WebGL-powered geospatial visualization framework by Vis.gl. Renders fire hotspots, zone polygons, and fire perimeter overlays with high-performance GPU acceleration."
                    badge="Open source"
                    tone="gray"
                  />
              </Panel>

              {/* Risk Map operations layers */}
              <Panel collapsible icon={MapTrifold} iconColor="#dc2626" title="Risk Map operations layers">
                  <AboutItem
                    name="Fire activity"
                    description="Satellite heat detections: NASA FIRMS (VIIRS and MODIS, about 4 to 6 passes a day; a detection is unusual heat, not a confirmed fire). Lightning: NOAA GOES-18 Geostationary Lightning Mapper, last 1 to 6 hours. Active fire outlines: NIFC WFIGS. Spread outlook: FireScope guidance from the hourly HRRR wind, no acreage forecast."
                    badge="Live"
                    tone="red"
                  />
                  <AboutItem
                    name="Fire weather"
                    description="Wind, gusts and the fire danger field: NOAA HRRR hourly forecast via Open-Meteo, with Hot-Dry-Windy (Srock et al. 2018) and the FireScope risk tier; the danger classes are FireScope's, not an official product. Red Flag Warnings and Fire Weather Watches: National Weather Service. Live weather stations: RAWS, ASOS and road sensors via the Iowa Environmental Mesonet. Smoke: NOAA Hazard Mapping System."
                    badge="Live"
                    tone="sky"
                  />
                  <AboutItem
                    name="People, resources and power"
                    description="Fire stations: USGS National Structures Dataset (public domain); air attack and helitack bases: CAL FIRE. Power outages: Cal OES statewide outages (all causes) and PG&E's public outage map, which marks Public Safety Power Shutoffs; Southern California Edison PSPS areas from SCE. Transmission lines: California Energy Commission (non-commercial use) and DHS HIFLD. Evacuation zones: Cal OES / Genasys; shelters: FEMA and the American Red Cross."
                    badge="Live"
                    tone="sky"
                  />
              </Panel>

              {/* Machine Learning */}
              <Panel collapsible icon={Brain} iconColor="#ef4444" title="Machine Learning">
                  <AboutItem
                    name="FireScope v4.0 Risk Model (active)"
                    description="v4.0 (live since 2026-12-06) keeps v3.18's design (which places burn, which day at a place, whether a start grows past 1,000 acres, plus a lightning part trained only on lightning-caused large fires) and adds three things known before 6 AM: thunder reported overnight at airport stations within 50 and 150 km, the share of grass and shrub fuel at each place, and a separate level for nights when thunder covers most of a region, because those nights start many fires at once. On 2008 to 2014, years held back and scored once at the end, it wins all 35 comparisons against ERC, Burning Index, 100- and 1000-hour fuel moisture, Fosberg, Hot-Dry-Windy and NWS Red Flag Warnings. At 6 AM, scored against each index as known then (the previous day's), it also beats ERC, 100- and 1000-hour fuel moisture, Fosberg and Hot-Dry-Windy (2,393 large fires, 2001 to 2025). With the same number of alarms and every Red Flag Warning published by 6 AM counted, v4.0 catches 27.7% of large fires and Red Flag Warnings 19.1% (2,009 large fires, 2006 to 2025: a win; over 2015 to 2025 alone, 23.0% vs 22.2%, a tie). On random places and days it beats all seven systems. Still open: against the Burning Index a forecaster has at 6 AM, ranking the rare large fires is a statistical tie with the index's estimate higher, though v4.0's precision at the riskiest 1% is 5.4 times the index's; and on 2008 to 2014 its probabilities ran about 25% above the observed rate. Each day's map keeps v3.18's values beside v4.0's as the rollback."
                    badge="ML model"
                    tone="red"
                  />
                  <AboutItem
                    name="FireScope v3.18 Risk Model (rollback)"
                    description="v3.18 (live since 2026-12-02) is v3.17 with every probability multiplied by 0.882, one constant fitted on the development years so its predictions match the observed fire rate; rankings and map tiers are unchanged. It came out of an independent audit: probability accuracy had been judged on fires against random spots, rows that carry a fire rate 9.2 times the real one, which rewarded over-prediction. Judged at the real tile-day rate, v3.15 and v3.16 would not have passed (the lightning part predicts too high) and v3.17 lost to v3.10 on 2026 probability accuracy; v3.18 beats v3.10 on 20-year ranking, Brier and log loss and loses nothing on the 2026 season. The model asks which places burn, which day at a place and whether a start grows past 1,000 acres (v3.10's three-part model, mapped to v3.7's probability level and averaged 50/50 with v3.7), plus a separate lightning part trained only on lightning-caused large fires, with lightning risk known by 6 AM (NOAA's morning thunderstorm and fire-weather outlooks plus thunder at nearby airport stations) and no heat family, which over-fitted. It reads 27 inputs, each from at least two sources, and wins 34 of 35 comparisons against ERC, Burning Index, 100- and 1000-hour fuel moisture, Fosberg, Hot-Dry-Windy and NWS Red Flag Warnings. Still open: raw PR-AUC against the Burning Index is a tie, Red Flag Warnings before 6 AM are a tie, and the 2026 season has now judged several candidates, so a fresh season will confirm. v3.17 and v3.10 stay on the server as rollbacks."
                    badge="ML model"
                    tone="red"
                  />
                  <AboutItem
                    name="v3.4 Risk Model (fallback)"
                    description="A monotonicity-constrained gradient-boosted classifier (scikit-learn HistGradientBoosting) with 5-fold isotonic probability calibration, trained over 6 live inputs: EVI (vegetation greenness), air temperature, wind speed, relative humidity, elevation, and the KBDI drought index. It was the live model from 2026-11-26 (trained on every fire and matched control from 2001 on, 29,000+ rows) until the case-crossover models replaced it. It now serves only as the fallback when the day's live-model scoring is missing or stale; its output then maps to the 5-tier scale (Low, Moderate, High, Very High, Extreme) in equal 20% bands. Everything else on the site, including the researcher sliders, scores with the live model."
                    badge="ML model"
                    tone="red"
                  />
                  <AboutItem
                    name="How a risk score is computed"
                    description="Twice a day (06:00 and 14:00 PT) the server scores every California land tile (4,142 tiles of 0.1°) with the same data readers used for training. The live model's place, day and growth models rank each tile; that rank is mapped to v3.7's probability level and averaged with v3.7, and the separate lightning part adds the chance of a lightning start (1 - (1 - main)(1 - lightning)), so it is a real-world probability (shown in the popup as '1 in N'). That chance is then ranked against ordinary days in the same region: Low below the 60th percentile, Moderate 60–80, High 80–90, Very High 90–97, Extreme 97 and up (the NFDRS percentile convention). The '% risk' shown on the map is that rank placed on the site's five 20 % bands, so the color, the label and the alert threshold always agree. Counties, ZIP codes, census tracts and cities & neighborhoods take the score of the tile under their center. If a day's scoring is missing or older than 36 hours, the previous model (v3.4) serves instead, so the map is never blank."
                    badge="Scoring"
                    tone="red"
                  />
                  <AboutItem
                    name="Researcher what-if sliders"
                    description="On the Research page, researchers can change any of the 31 inputs the live model uses, by slider or by typing an exact value in everyday units (°F, people, %), and see the zone re-scored by the live model. Inputs are grouped by factor (wind, moisture and drought, lightning, vegetation, terrain, people and infrastructure), each with a one-line reason it matters. Values are checked against physical ranges, and a researcher's changes can be saved for 24 hours (up to 20 zones)."
                    badge="Research"
                    tone="red"
                  />
                  <AboutItem
                    name="Live data inputs & where they come from"
                    description="Fire-day weather: NOAA RTMA (Google Earth Engine) and the Open-Meteo forecast (corrected toward ERA5), weighted by measured skill at weather stations. Fuel moisture, the official ERC and Burning Index, and 7-day rain: gridMET. Our own NFDRS fuel moisture: from Open-Meteo's 90-day history. Soil moisture: ERA5-Land and NASA SMAP, each at its newest published day. Normals: ERA5-Land and PRISM. Vegetation: MODIS EVI. Terrain: USGS 3DEP. Drought: KBDI from NASA POWER. Human footprint and power lines: precomputed per tile from GHSL, NLCD, WorldPop, MODIS land cover, TIGER and GRIP4 roads, and California Energy Commission + HIFLD transmission lines (refreshed daily). Overnight thunder: airport stations (NOAA ASOS via the Iowa Environmental Mesonet). Grass and shrub fuel share: NLCD and LANDFIRE EVC, averaged. Server use of Open-Meteo runs on a paid plan and is capped per purpose."
                    badge="Data inputs"
                    tone="sky"
                  />
                  <AboutItem
                    name="Daily training ingest (NASA FIRMS)"
                    description="Every day a GitHub Actions workflow (.github/workflows/daily-retrain.yml) pulls NASA FIRMS satellite fire detections from 6 days earlier, so every feature is measured weather rather than a forecast. Each detection is paired with a matched control: the same location on the same date one year earlier. The model therefore learns which conditions lead to fire, not where fires tend to happen. Rows that pass the data-quality checks are appended to the committed training set (backend/ml/training_data/weather_app_plan/california_weatherapp.csv), which holds every fire and control from 2001 to the present (29,000+ rows: MODIS satellite labels before 2012, VIIRS after). It runs all year, so winter conditions accumulate alongside summer fires."
                    badge="Cron · daily"
                    tone="amber"
                  />
                  <AboutItem
                    name="Data-quality safeguards (every row is vetted)"
                    description="Before a row can train the model it must clear several checks: physical-range and missing-value sanity; a low-confidence filter on FIRMS fire labels (drops likely false positives); a California-land mask; and weather combined from three sources (NOAA RTMA, built from weather-station observations, plus the ERA5 and MERRA-2 reanalyses), each weighted by how accurately it matched real weather stations, with any source that grossly disagrees with the other two set aside. Every feature has a backup source that measures the same quantity (weather, vegetation, drought, elevation); if no source is available the point is skipped, never filled with an estimate. Rejected rows are quarantined for review and every failure or fallback is emailed to the maintainers."
                    badge="Data quality"
                    tone="sky"
                  />
                  <AboutItem
                    name="Weekly monitoring & gated promotion"
                    description="Every check, the autopilot reads the server failure log and fixes problems at the root. Candidate models are judged on fires they never saw (5-year held-out blocks, the 2008–2014 block scored once, and the untouched 2026 season) against every official fire-danger system. A weekly job trains and checks a candidate, but automatic promotion has been on hold since 2026-11-20: each release is reviewed and shipped by hand. After each release a post-deploy check verifies the live map, and the previous model stays on disk as the rollback. The live model is v4.0 (released 2026-12-06)."
                    badge="Weekly check"
                    tone="red"
                  />
              </Panel>

              {/* How FireScope compares */}
              <Panel collapsible icon={Brain} iconColor="#ef4444" title="How FireScope compares (live model)">
                <div className="fs-set-pad">
                  <ModelComparison />
                </div>
              </Panel>

              {/* Alerts System */}
              <Panel collapsible icon={BellRinging} iconColor="#d97706" title="Alerts System">
                  <AboutItem
                    name="Resend (transactional email)"
                    description="All alert emails are sent from alerts@firescope.dev through Resend, with DKIM + SPF + MX records published on the firescope.dev domain (Porkbun DNS). Free tier covers up to 3,000 sends/month — well above our current volume. Subjects and bodies are rendered server-side from backend/routes/internal_alerts.py templates."
                    badge="Email provider"
                    tone="amber"
                  />
                  <AboutItem
                    name="High-Risk Zone Alerts (every 30 min)"
                    description="GitHub Actions workflow .github/workflows/alerts-high-risk.yml hits POST /api/internal/alerts/high-risk on a */30 * * * * schedule. For every opted-in user with high_risk_enabled, the cron scores each saved location across all four zone types (county / ZIP / neighborhood / census tract) and emails when any zone reaches the High (40%+) threshold or above. Body lists every zone's 5-tier label and percentage; state-driven dedup so users only get re-emailed when the picture actually changes."
                    badge="Cron · 30 min"
                    tone="red"
                  />
                  <AboutItem
                    name="Breaking Fire News Alerts (hourly)"
                    description="Workflow alerts-breaking-news.yml runs 0 * * * *. For each opted-in user with breaking_news_enabled the cron pulls news_articles where is_breaking=true and published_at > the user's last news send (24h floor), capped at 8 per email. Links route through firescope.dev/?page=news#article-<id> so recipients land on our summary instead of a raw upstream JSON page."
                    badge="Cron · hourly"
                    tone="amber"
                  />
                  <AboutItem
                    name="Evacuation & Shelter Alerts (every 10 min)"
                    description="Workflow alerts-evacuation.yml runs */10 * * * *. Two sub-channels share the same cron: (1) per-zone evac alerts — ray-casting PIP of each saved location against active CalOES zones, county-match fallback so users in the affected county also get notified, body includes the 3 nearest OPEN shelters by haversine; (2) shelter-opened alerts — newly OPEN shelters in the same county as a saved location, batched per cron tick. Per-(user,zone) and per-(user,shelter) dedup so each event fires exactly once."
                    badge="Cron · 10 min"
                    tone="orange"
                  />
              </Panel>

              {/* Infrastructure */}
              <Panel collapsible icon={Buildings} iconColor="#71717a" title="Infrastructure">
                  <AboutItem
                    name="Custom domain — firescope.dev"
                    description="Domain purchased on Porkbun, DNS points at Netlify (ALIAS apex + CNAME www). HTTPS via Let's Encrypt; .dev is HSTS-preloaded so all traffic is forced over TLS."
                    badge="Porkbun + Netlify"
                    tone="zinc"
                  />
                  <AboutItem
                    name="Frontend — React + Vite + Netlify"
                    description="React 18 + TypeScript + Vite, deployed to Netlify with auto-build on every push to the domain-deployment branch (auto-synced from main by a GitHub Actions workflow). Map rendering via @vis.gl/react-google-maps + deck.gl v9."
                    badge="Hosting"
                    tone="zinc"
                  />
                  <AboutItem
                    name="Backend — Flask + Render"
                    description="Flask 3 + SQLAlchemy + gunicorn on Render's Standard plan, fronted by a Postgres database (Basic-256MB) for endpoint caching and user/notification state. preDeployCommand runs flask db upgrade on every deploy; pool sized 20 + 30 overflow + 5-minute recycle to survive cold-cache compute storms."
                    badge="Hosting"
                    tone="zinc"
                  />
                  <AboutItem
                    name="Failure log and data-source budgets"
                    description="Every failure or fallback the server logs is kept for 30 days in a private, signed log and emailed as an hourly digest; credentials, emails and tokens are stripped first. Open-Meteo's free tier is shared by purpose (live map first, then the daily grid, the ingest, then fallbacks) with warnings at 70 % and 90 % of the daily cap. A source that refuses access (for example Cal OES News, whose firewall intermittently blocks our server) is never worked around: it is paused and retried after 3 hours."
                    badge="Reliability"
                    tone="gray"
                  />
                  <AboutItem
                    name="Three-tier cache (memory → Postgres → live)"
                    description="services/cache.py implements a shared 3-tier cache for every heavy endpoint (risk-by-county, risk-by-zone/*, shelters, evac-zones, fire-perimeters, news, history). Memory expires fast (60s–15min depending on freshness needs), Postgres survives redeploys, live recompute is single-flight so concurrent requests share one upstream call. Brotli pre-compressed bodies + weak ETag matching keep the wire small."
                    badge="Perf"
                    tone="zinc"
                  />
              </Panel>

              {/* Zone Data */}
              <Panel collapsible icon={MapPin} iconColor="#6366f1" title="Geographic Boundaries">
                <div className="fs-set-pad text-sm text-muted-foreground">
                  Risk zones are available at four levels: 58 counties, 1,769 ZIP codes, 8,041 census tracts, and 2,834 cities &amp; neighborhoods. That last level merges every California city and town (U.S. Census places, latest TIGER) with real neighborhoods: 25 cities are split into their 1,212 neighborhoods (official San Jose and San Francisco layers, Zillow neighborhoods under CC BY-SA 3.0 elsewhere; more cities being added), each clipped to its city so no two zones overlap. Every zone shows the same full breakdown of model inputs.
                </div>
              </Panel>
            </div>
          )}

        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Card and About helpers                                             */
/* ------------------------------------------------------------------ */
function Panel({ title, subtitle, icon: Icon, iconColor, level = 3, collapsible = false, children }: {
  title: string;
  collapsible?: boolean; // About sections: closed by default, so the tab is a short list instead of a long scroll
  subtitle?: string;
  icon?: ElementType;
  iconColor?: string;
  level?: 2 | 3;
  children?: ReactNode; // optional only because this repo's tsc does not infer JSX children
}) {
  const H = level === 2 ? "h2" : "h3";
  if (collapsible) {
    return (
      <details className="border rounded-xl bg-white overflow-hidden">
        <summary className="fs-set-head fs-set-sum bg-muted/30">
          <span className="flex items-center gap-2">
            {Icon && <Icon className="h-4 w-4 shrink-0" style={{ color: iconColor }} aria-hidden="true" />}
            <H className={level === 2 ? "text-base" : "text-sm"} style={{ fontWeight: 600 }}>{title}</H>
          </span>
          <CaretRight className="fs-set-caret h-4 w-4" aria-hidden="true" />
        </summary>
        <div className="fs-set-divide">{children}</div>
      </details>
    );
  }
  return (
    <section className="border rounded-xl bg-white overflow-hidden">
      <div className="fs-set-head border-b bg-muted/30">
        <div className="flex items-center gap-2">
          {Icon && <Icon className="h-4 w-4 shrink-0" style={{ color: iconColor }} aria-hidden="true" />}
          <H className={level === 2 ? "text-base" : "text-sm"} style={{ fontWeight: 600 }}>{title}</H>
        </div>
        {subtitle && <p className="text-xs text-muted-foreground mt-1">{subtitle}</p>}
      </div>
      <div className="fs-set-divide">{children}</div>
    </section>
  );
}

function AboutItem({ name, description, badge, tone }: {
  name: string;
  description: string;
  badge: string;
  tone: keyof typeof TONES;
}) {
  const t = TONES[tone] ?? TONES.gray;  // 2026-12-02: a card that lost its tone crashed the whole About tab
  return (
    <div className="fs-set-pad">
      <div className="flex flex-wrap items-center gap-2 mb-1">
        <p className="text-sm font-medium">{name}</p>
        <span className="rounded-md" style={{ fontSize: 11, fontWeight: 500, lineHeight: "16px", padding: "1px 6px", whiteSpace: "nowrap", background: t.bg, color: t.fg }}>
          {badge}
        </span>
      </div>
      <p className="text-xs text-muted-foreground leading-relaxed" style={{ maxWidth: "75ch" }}>{description}</p>
    </div>
  );
}
