import { useEffect, useState } from "react";
import { ThermometerHot, Drop, Wind, Eye, MapPin, Info } from "@phosphor-icons/react";
import { RiskLevelBadge, RiskLevel } from "./risk-level-badge";
import { ConditionCard } from "./condition-card";
import { RiskChart } from "./risk-chart";
import { ActiveAlerts } from "./active-alerts";
import { GoogleRiskMap, ActiveFiresMap } from "./GoogleRiskMap";
import { SavedLocationsWidget } from "./saved-locations-widget";
import { NewsTicker } from "./news-ticker";
import { apiFetch } from "../services/api";

interface DashboardProps {
  onAddLocation?: () => void;
}

interface ZoneRisk {
  id: string;
  name: string;
  risk_pct: number | null;
  label: string | null;
}

interface AllZones {
  county: ZoneRisk | null;
  zip: ZoneRisk | null;
  neighborhood: ZoneRisk | null;
  census_tract: ZoneRisk | null;
}

interface SavedLocation {
  id: number;
  name: string;
  address: string | null;
  lat: number;
  lon: number;
  risk?: AllZones;
}

interface WeatherData {
  temperature: string;
  humidity: string;
  windSpeed: string;
  windGusts: string;
  visibility: string;
  observedAt: string; // "HH:MM", location-local (Pacific for California)
}

import { fetchOpenMeteo } from "../lib/openMeteoCache";

// Instant first paint (2026-12-01, owner: conditions loaded slower than the maps). The last saved locations and the
// last conditions per place are kept in this browser and shown at once, then refreshed; the card always shows the
// observation time, so a stale value is labelled as such. Storage can be unavailable (private mode): never fatal.
const LOC_KEY = "fs.dash.locations";
const wxKey = (lat: number, lon: number) => `fs.wx.${lat.toFixed(3)},${lon.toFixed(3)}`;
const WX_MAX_AGE_MS = 3 * 60 * 60 * 1000;  // older than 3 h: wait for fresh data instead of showing it
const readStore = <T,>(k: string): T | null => { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) as T : null; } catch { return null; } };
const writeStore = (k: string, v: unknown) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* storage full or blocked */ } };

async function fetchWeather(lat: number, lng: number): Promise<WeatherData> {
  const url =
    `https://api.open-meteo.com/v1/forecast` +
    `?latitude=${lat}&longitude=${lng}` +
    `&current=temperature_2m,relative_humidity_2m,wind_speed_10m,wind_gusts_10m` +
    `&hourly=visibility` +
    `&temperature_unit=fahrenheit&wind_speed_unit=mph` +
    `&timezone=auto&forecast_days=1`;

  // Bounded wait: a hung Open-Meteo request would otherwise leave the cards on "Loading…" forever.
  const data = await Promise.race([
    fetchOpenMeteo<any>(url),
    new Promise<never>((_, reject) => setTimeout(() => reject(new Error("Open-Meteo timeout")), 15000)),
  ]);
  const c = data.current;
  // Use the hour that matches "now"; index 0 is local midnight, not the current hour.
  const hourIdx = (data.hourly.time as string[]).indexOf(`${String(c.time).slice(0, 13)}:00`);
  const visibilityMeters: number = data.hourly.visibility[hourIdx >= 0 ? hourIdx : 0] ?? 0;

  return {
    temperature: Math.round(c.temperature_2m).toString(),
    humidity: Math.round(c.relative_humidity_2m).toString(),
    windSpeed: Math.round(c.wind_speed_10m).toString(),
    windGusts: Math.round(c.wind_gusts_10m).toString(),
    visibility: (visibilityMeters / 1609.34).toFixed(1),
    observedAt: String(c.time).slice(11, 16),
  };
}

function toRiskLevel(apiLevel: string | null | undefined): RiskLevel {
  // 5-tier NFDRS scale → 4 visual badge buckets. "Very High" rolls into
  // the "high" badge color since the badge component only has 4 visual states.
  switch (apiLevel) {
    case "Extreme":
      return "extreme";
    case "Very High":
    case "High":
      return "high";
    case "Moderate":
      return "moderate";
    case "Low":
    default:
      return "low";
  }
}

const DEFAULT_LOCATION: SavedLocation = {
  id: -1,
  name: "Los Angeles",
  address: "Los Angeles, CA",
  lat: 34.0522,
  lon: -118.2437,
};

// Map's selector uses the cache-key form; risk-by-all-zones uses a tighter
// camel-ish form. Convert once here so every downstream widget agrees.
export type MapZoneLevel = "counties" | "zip-codes" | "neighborhoods" | "census-tracts";
export type ApiZoneKey   = "county"   | "zip"       | "neighborhood"  | "census_tract";

export function apiKeyForMapZone(z: MapZoneLevel): ApiZoneKey {
  switch (z) {
    case "counties":      return "county";
    case "zip-codes":     return "zip";
    case "neighborhoods": return "neighborhood";
    case "census-tracts": return "census_tract";
  }
}

const ZONE_NOUN: Record<ApiZoneKey, string> = {
  county: "county",
  zip: "ZIP code",
  neighborhood: "city or neighborhood",
  census_tract: "census tract",
};

export function Dashboard({ onAddLocation }: DashboardProps) {
  const [email, setEmail] = useState<string | null>(null);
  const [locations, setLocations] = useState<SavedLocation[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [weather, setWeather] = useState<WeatherData | null>(null);
  const [weatherLoading, setWeatherLoading] = useState(true);
  const [weatherError, setWeatherError] = useState(false);
  const [riskLevel, setRiskLevel] = useState<RiskLevel | null>(null);
  // Raw 5-tier label ("Very High") so the badge text stays exact even though
  // the badge color only has 4 buckets.
  const [riskLabel, setRiskLabel] = useState<string | null>(null);
  const [riskScope, setRiskScope] = useState<string | null>(null);
  const [riskStatus, setRiskStatus] = useState<"loading" | "ready" | "unavailable">("loading");
  const [usingDefault, setUsingDefault] = useState(false);
  // The Risk Zones map is now the canonical zone-type selector for the
  // whole dashboard. Badge + per-location widget + 7-day chart baseline
  // all follow whatever the user picks here.
  const [mapZoneLevel, setMapZoneLevel] = useState<MapZoneLevel>("counties");

  useEffect(() => {
    apiFetch("/me")
      .then(async (r) => { if (r.ok) { const d = await r.json(); setEmail(d.email); } })
      .catch(() => {});
  }, []);

  useEffect(() => {
    // include=risk inlines the 4-zone risk payload on every row so the
    // badge + 'My Locations' widget don't need a second waterfall fetch.
    // guests have no saved places: use the default location at once instead of waiting on a request that can only
    // say "not signed in" (that request sat 2-15 s behind other traffic when switching back from History, 2026-12-01)
    if (!localStorage.getItem("token")) {
      setLocations([DEFAULT_LOCATION]); setSelectedId(DEFAULT_LOCATION.id); setUsingDefault(true);
      return;
    }
    const cached = readStore<SavedLocation[]>(LOC_KEY);
    if (cached?.length) { setLocations(cached); setSelectedId(cached[0].id); setUsingDefault(false); }
    // The plain list returns without computing risk: start the conditions from it; the risk payload replaces it.
    let haveRisk = false;
    apiFetch("/me/locations")
      .then(async (r) => {
        if (!r.ok || haveRisk) return;
        const data: SavedLocation[] = await r.json();
        if (data.length > 0 && !haveRisk) {
          setLocations((cur) => (cur.length && cur[0].id > 0 ? cur : data));
          setSelectedId((cur) => (cur != null && data.some((l) => l.id === cur) ? cur : data[0].id));
          setUsingDefault(false);
        }
      })
      .catch(() => {});
    apiFetch("/me/locations?include=risk")
      .then(async (r) => {
        if (r.ok) {
          const data: SavedLocation[] = await r.json();
          haveRisk = true;
          if (data.length > 0) {
            writeStore(LOC_KEY, data);
            setLocations(data);
            setSelectedId((cur) => (data.some((l) => l.id === cur) ? cur : data[0].id));
            setUsingDefault(false);
          } else {
            setLocations([DEFAULT_LOCATION]);
            setSelectedId(DEFAULT_LOCATION.id);
            setUsingDefault(true);
          }
        } else {
          setLocations([DEFAULT_LOCATION]);
          setSelectedId(DEFAULT_LOCATION.id);
          setUsingDefault(true);
        }
      })
      .catch(() => {
        setLocations([DEFAULT_LOCATION]);
        setSelectedId(DEFAULT_LOCATION.id);
        setUsingDefault(true);
      });
  }, []);

  // Fetch weather and risk whenever the selected location changes
  useEffect(() => {
    const loc = locations.find((l) => l.id === selectedId);
    if (!loc) return;

    const stored = readStore<{ t: number; w: WeatherData }>(wxKey(loc.lat, loc.lon));
    const fresh = stored && Date.now() - stored.t < WX_MAX_AGE_MS;
    setWeather(fresh ? stored!.w : null);
    setWeatherLoading(!fresh);
    setWeatherError(false);
    fetchWeather(loc.lat, loc.lon)
      .then((w) => { setWeather(w); writeStore(wxKey(loc.lat, loc.lon), { t: Date.now(), w }); })
      .catch(() => { if (!fresh) setWeatherError(true); })
      .finally(() => setWeatherLoading(false));

    setRiskLevel(null);
    setRiskLabel(null);
    setRiskScope(null);
    setRiskStatus("loading");
    const showRisk = (label: string, scope: string) => {
      setRiskLevel(toRiskLevel(label));
      setRiskLabel(label);
      setRiskScope(scope);
      setRiskStatus("ready");
    };
    // Risk is already inlined on `loc` via ?include=risk — no extra fetch.
    // Falls back to the public county cache only for the default-LA case.
    const apiKey = apiKeyForMapZone(mapZoneLevel);
    if (loc.id > 0) {
      const zone = loc.risk?.[apiKey];
      if (zone?.label) showRisk(zone.label, `${zone.name} (${ZONE_NOUN[apiKey]})`);
      else setRiskStatus("unavailable");
    } else {
      apiFetch("/research/risk-by-county")
        .then(async (r) => {
          const label = r.ok ? (await r.json()).counties?.["Los Angeles"]?.label : null;
          if (label) showRisk(label, "Los Angeles (county)");
          else setRiskStatus("unavailable");
        })
        .catch(() => setRiskStatus("unavailable"));
    }
  }, [selectedId, locations, mapZoneLevel]);

  const selectedLocation = locations.find((l) => l.id === selectedId) ?? null;
  // One plain-language line per card: why the reading matters for fire.
  const note = (text: string) =>
    weatherLoading ? "Loading…" : weatherError ? "Unavailable right now" : weather ? text : "";
  const value = (v: string | undefined) => (weatherLoading ? "…" : v ?? "—");
  const touch = { minHeight: 44 };

  return (
    <div className="space-y-8">
      {/* News Ticker */}
      <NewsTicker />

      {/* Default location hint */}
      {usingDefault && (
        <div className="rounded-lg bg-blue-50 border border-blue-200 px-4 py-3 flex items-center gap-2">
          <MapPin className="h-4 w-4 text-blue-500 shrink-0" />
          <p className="text-sm text-blue-800">
            Showing <strong>Los Angeles</strong> by default. Save a location to see weather and fire risk for your area.
          </p>
        </div>
      )}

      {/* Zone-selector note — only meaningful for users with saved locations
          who are switching the map's zone level. Stays out of the way for
          default-LA users (who get the bigger banner above instead). */}
      {!usingDefault && mapZoneLevel !== "counties" && (
        <div className="rounded-lg bg-muted border px-4 py-2 flex items-start gap-2">
          <Info className="h-4 w-4 text-muted-foreground shrink-0" style={{ marginTop: 2 }} />
          <p className="text-xs text-foreground leading-relaxed">
            Risk on this page now uses the{" "}
            <strong>{ZONE_NOUN[apiKeyForMapZone(mapZoneLevel)]}</strong>{" "}
            your saved location is in, the same value shown on the map. Change the zone type above the map to compare.
          </p>
        </div>
      )}

      {/* Default-LA users get a smaller note when they pick a non-county
          zone: we can't resolve their ZIP/neighborhood/tract without a
          saved point, so the badge stays county-level. */}
      {usingDefault && mapZoneLevel !== "counties" && (
        <div className="rounded-lg bg-yellow-100 border border-yellow-200 px-4 py-2 flex items-start gap-2">
          <Info className="h-4 w-4 text-yellow-800 shrink-0" style={{ marginTop: 2 }} />
          <p className="text-xs text-yellow-800 leading-relaxed">
            Risk below stays at <strong>county</strong> level until you save a location. ZIP code, neighborhood and census tract risk need an exact address.
          </p>
        </div>
      )}

      {/* Header: page title left, today's risk right (side by side at every width) */}
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold">Dashboard</h1>
          {email && (
            <p className="text-sm text-muted-foreground mt-1" style={{ overflowWrap: "anywhere" }}>
              Welcome back, <span className="font-medium text-foreground">{email}</span>
            </p>
          )}
        </div>
        <div className="text-right shrink-0" aria-live="polite">
          <p className="text-xs text-muted-foreground mb-1">Today's wildfire risk</p>
          {riskLevel ? (
            <RiskLevelBadge level={riskLevel} label={riskLabel ? `${riskLabel} Risk` : undefined} size="lg" />
          ) : (
            <span className="text-sm text-muted-foreground">
              {riskStatus === "unavailable" ? "Unavailable right now" : "Loading…"}
            </span>
          )}
          {riskScope && <p className="text-xs text-muted-foreground mt-1">{riskScope}</p>}
        </div>
      </div>

      {/* Current Conditions */}
      <section aria-labelledby="conditions-heading">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <h2 id="conditions-heading" className="text-sm font-medium flex items-center gap-1 min-w-0">
            <MapPin className="h-3 w-3 shrink-0" />
            <span>
              Current conditions
              {selectedLocation && (
                <span className="text-muted-foreground">
                  {` · ${selectedLocation.name}${selectedLocation.address ? ` · ${selectedLocation.address}` : ""}`}
                </span>
              )}
            </span>
          </h2>

          {locations.length > 1 && (
            <select
              aria-label="Location"
              value={selectedId ?? ""}
              onChange={(e) => setSelectedId(Number(e.target.value))}
              className="text-sm border rounded-md px-2 bg-background text-foreground"
              style={touch}
            >
              {locations.map((loc) => (
                <option key={loc.id} value={loc.id}>
                  {loc.name}
                </option>
              ))}
            </select>
          )}
        </div>

        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <ConditionCard
            title="Temperature"
            value={value(weather?.temperature)}
            unit="°F"
            icon={ThermometerHot}
            trendValue={note("Hotter air dries out vegetation")}
          />
          <ConditionCard
            title="Humidity"
            value={value(weather?.humidity)}
            unit="%"
            icon={Drop}
            trendValue={note("Lower humidity means drier, more flammable vegetation")}
          />
          <ConditionCard
            title="Wind"
            value={value(weather?.windSpeed)}
            unit="mph"
            icon={Wind}
            trendValue={note(`Gusts up to ${weather?.windGusts} mph. Wind spreads fire faster`)}
          />
          <ConditionCard
            title="Visibility"
            value={value(weather?.visibility)}
            unit="miles"
            icon={Eye}
            trendValue={note("Drops with smoke, haze or fog")}
          />
        </div>
        <p className="text-xs text-muted-foreground mt-2">
          Source: Open-Meteo{weather ? `, observed ${weather.observedAt} PT` : ""}. Temperature and humidity at 2 m, wind at 10 m above ground.
        </p>
      </section>

      {/* Risk Zone & Active Fire Maps */}
      <section className="space-y-4">
        <div>
          <h2 className="text-xl font-bold tracking-tight">Risk Zone & Active Fire Maps</h2>
          <p className="text-sm text-muted-foreground">California-wide wildfire risk and live fire activity</p>
        </div>
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2">
            <GoogleRiskMap zoneLevel={mapZoneLevel} onZoneLevelChange={setMapZoneLevel} />
          </div>
          <SavedLocationsWidget
            onAddLocation={onAddLocation}
            zoneKey={apiKeyForMapZone(mapZoneLevel)}
            locations={usingDefault ? [] : locations}
          />
        </div>
        <ActiveFiresMap />
      </section>

      {/* 7-Day Forecast + Active Alerts */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2">
          <RiskChart
            title="7-Day Risk Forecast"
            type="area"
            lat={selectedLocation?.lat}
            lon={selectedLocation?.lon}
            locationId={selectedLocation && selectedLocation.id > 0 ? selectedLocation.id : undefined}
            zoneKey={apiKeyForMapZone(mapZoneLevel)}
          />
        </div>
        <ActiveAlerts />
      </div>
    </div>
  );
}
