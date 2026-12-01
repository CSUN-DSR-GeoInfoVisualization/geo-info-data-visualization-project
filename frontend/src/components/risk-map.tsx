import { useState, useRef, useEffect, useCallback } from "react";
import { MapTrifold, ThermometerHot, Wind, Drop, Fire, Warning, Info, Clock, Leaf, Mountains, Sun, X } from "@phosphor-icons/react";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { Button } from "./ui/button";
import { Badge } from "./ui/badge";
import { Switch } from "./ui/switch";
import { Slider } from "./ui/slider";
import { Input } from "./ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "./ui/tooltip";
import { RISK_TIERS_ASC, RISK_TIERS_DESC, tierForScore } from "../lib/riskTiers";
import { Map as GoogleMap, useMap } from '@vis.gl/react-google-maps';
import { FirePerimetersOverlay } from './GoogleRiskMap';
import { GoogleMapsOverlay } from '@deck.gl/google-maps';
import { GeoJsonLayer } from '@deck.gl/layers';
import { apiFetch } from "../services/api";
import { CountyRiskOverlay } from "./CountyRiskOverlay";
import { ZipCodeRiskOverlay } from "./ZipCodeRiskOverlay";
import { CensusTractRiskOverlay } from "./CensusTractRiskOverlay";
import { NeighborhoodRiskOverlay } from "./NeighborhoodRiskOverlay";
import { ZoneV35Details, type V35Zone } from "./ZoneV35Details";
import { OpsPanel, OpsPickCard, useOpsForecast, useOpsLayers, type OpsToggles, type OpsPick } from "./fire-ops";

interface MapLayer {
  id: string;
  name: string;
  icon: React.ElementType;
  enabled: boolean;
  opacity: number;
  color: string;
}

interface FireIncident {
  id: string;
  name: string;
  status: "active" | "contained" | "controlled" | "out";
  acres: number;
  containment: number;
  coordinates: { lat: number; lng: number };
  startDate: string;
  threatLevel: "low" | "moderate" | "high" | "extreme";
}

interface WeatherStation {
  id: string;
  name: string;
  coordinates: { lat: number; lng: number };
  temperature: number;
  humidity: number;
  windSpeed: number;
  windDirection: number;
  lastReading: string;
}

// Old square grid removed — using county/zip/tract/neighborhood overlays

type ZoneLevel = "counties" | "zip-codes" | "census-tracts" | "neighborhoods";

async function fetchCalFireIncidents(): Promise<FireIncident[] | null> {
  try {
    const res = await apiFetch("/calfire/incidents?inactive=false");
    if (!res.ok) return null;
    const data = await res.json();
    return (data as any[])
      .filter((d: any) => d.Latitude && d.Longitude && d.IsActive !== false && Number(d.PercentContained ?? 0) < 100)
      .map((d: any, i: number) => ({
        id: d.UniqueId || String(i),
        name: d.Name || "Unknown Fire",
        status: d.IsActive ? "active" as const : "contained" as const,
        acres: d.AcresBurned ?? 0,
        containment: d.PercentContained ?? 0,
        coordinates: { lat: d.Latitude, lng: d.Longitude },
        startDate: d.StartedDateOnly || d.Started || "",
        threatLevel: (d.AcresBurned ?? 0) > 10000
          ? "extreme" as const
          : (d.AcresBurned ?? 0) > 1000
            ? "high" as const
            : (d.AcresBurned ?? 0) > 100
              ? "moderate" as const
              : "low" as const,
      }));
  } catch {
    return null;
  }
}

// Fire Perimeters component removed - use History tab for perimeter data

// Fire incident marker component
function FireIncidentMarker({ incident, selected, onClick }: { incident: FireIncident; selected: boolean; onClick: () => void }) {
  const map = useMap();
  const [marker, setMarker] = useState<google.maps.Marker | null>(null);

  useEffect(() => {
    if (!map) return;

    const getIncidentColor = () => {
      const pct = Number(incident.containment ?? 0);
      if (pct >= 100) return '#ffffff';
      if (pct >= 50) return '#facc15';
      if (pct >= 25) return '#f97316';
      return '#dc2626';
    };

    const marker = new google.maps.Marker({
      position: incident.coordinates,
      map,
      icon: {
        path: google.maps.SymbolPath.CIRCLE,
        scale: selected ? 16 : 13,
        fillColor: '#f5f5f5',
        fillOpacity: 0.9,
        strokeColor: getIncidentColor(),
        strokeWeight: 2
      },
      label: {
        text: '\uD83D\uDD25',
        fontSize: selected ? '18px' : '14px',
      },
      title: incident.name
    });

    marker.addListener('click', onClick);
    setMarker(marker);

    return () => {
      marker.setMap(null);
    };
  }, [map, incident, selected, onClick]);

  return null;
}

// Weather station marker component
function WeatherStationMarker({ station, selected, onClick }: { station: WeatherStation; selected: boolean; onClick: () => void }) {
  const map = useMap();
  const [marker, setMarker] = useState<google.maps.Marker | null>(null);

  useEffect(() => {
    if (!map) return;

    const marker = new google.maps.Marker({
      position: station.coordinates,
      map,
      icon: {
        path: google.maps.SymbolPath.CIRCLE,
        scale: selected ? 8 : 6,
        fillColor: '#3b82f6',
        fillOpacity: 1,
        strokeColor: '#ffffff',
        strokeWeight: 2
      },
      title: station.name
    });

    marker.addListener('click', onClick);
    setMarker(marker);

    return () => {
      marker.setMap(null);
    };
  }, [map, station, selected, onClick]);

  return null;
}

interface SelectedZone extends V35Zone {
  name: string;
  risk_score: number;
  label: string;
  features?: { evi: number; air_temp_encoded: number; wind: number; humidity?: number; elevation: number; kbdi?: number };
  data_quality?: "live" | "default";
  level: string;
}

// Pill colors come from the canonical tier scale so they match the map and legend.
// Dark text on the light tiers (Low/Moderate/High) keeps WCAG AA contrast.
function zoneLabelColors(label: string, score: number) {
  const tier = RISK_TIERS_DESC.find(t => t.label.toLowerCase() === (label || "").toLowerCase()) ?? tierForScore(score);
  return { bg: tier.hex, fg: tier.cutoff >= 0.6 ? "#ffffff" : "#1c1917" };
}

export function RiskMap() {
  const [selectedIncident, setSelectedIncident] = useState<string | null>(null);
  const [selectedStation, setSelectedStation] = useState<string | null>(null);
  const [selectedZone, setSelectedZone] = useState<SelectedZone | null>(null);
  const [mapTypeId, setMapTypeId] = useState<'roadmap' | 'satellite' | 'hybrid' | 'terrain'>('satellite');
  const [fireIncidents, setFireIncidents] = useState<FireIncident[]>([]);
  const [zoneLevel, setZoneLevel] = useState<ZoneLevel>("counties");
  const [loadingFires, setLoadingFires] = useState(true);
  const [firesError, setFiresError] = useState(false);
  const [show, setShow] = useState<OpsToggles>({ zones: true, fires: true, wind: false, heat: false, spread: false });
  const [hour, setHour] = useState(0);
  const [perimeters, setPerimeters] = useState<any>(null);
  const [opsPick, setOpsPick] = useState<OpsPick | null>(null);
  const forecast = useOpsForecast(show.wind || show.heat || show.spread);
  // One tap reaches every overlay: a tap on a weather mark shows the weather, not also the zone.
  const opsPickAt = useRef(0);
  const onOpsPick = useCallback((p: OpsPick) => {
    setOpsPick(p);
    if (p.kind === 'cell' && p.area) return;
    opsPickAt.current = Date.now();
    setSelectedZone(null);
  }, []);
  const pickZone = (z: Parameters<typeof setSelectedZone>[0]) => { if (Date.now() - opsPickAt.current > 300) setSelectedZone(z); };
  const opsLayers = useOpsLayers(forecast.f, hour, perimeters, show, onOpsPick);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoadingFires(true);
      const fires = await fetchCalFireIncidents();
      if (cancelled) return;
      setFireIncidents(fires ?? []);
      setFiresError(fires === null);
      setLoadingFires(false);
    }
    load();
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!selectedZone) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setSelectedZone(null); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selectedZone]);

  const [layers, setLayers] = useState<MapLayer[]>([
    { id: "fire-incidents", name: "Fire Incidents", icon: Fire, enabled: true, opacity: 100, color: "red" },
    { id: "weather-stations", name: "Weather Stations", icon: ThermometerHot, enabled: true, opacity: 100, color: "blue" },
    { id: "temperature", name: "Temperature", icon: ThermometerHot, enabled: false, opacity: 50, color: "orange" },
    { id: "humidity", name: "Humidity", icon: Drop, enabled: false, opacity: 50, color: "blue" },
    { id: "wind", name: "Wind Patterns", icon: Wind, enabled: false, opacity: 50, color: "purple" },
  ]);

  const toggleLayer = (layerId: string) => {
    setLayers(layers.map(layer =>
      layer.id === layerId ? { ...layer, enabled: !layer.enabled } : layer
    ));
  };

  const updateLayerOpacity = (layerId: string, opacity: number) => {
    setLayers(layers.map(layer =>
      layer.id === layerId ? { ...layer, opacity } : layer
    ));
  };

  const selectedIncidentData = fireIncidents.find(f => f.id === selectedIncident) ?? null;
  const selectedStationData = null; // Will be populated with real weather data

  return (
    <TooltipProvider>
      <div className="space-y-6">
        {/* Header */}
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div>
            <h1 className="text-3xl font-bold mb-2">Risk Assessment Map</h1>
            <p className="text-muted-foreground">
              Each area's chance today that a wildfire starts and grows past 1,000 acres, with active fire outlines. Tap or click an area to see what drives its score.
            </p>
          </div>
        </div>

        {/* Main Content */}
        <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
          {/* Map Container */}
          <div className="lg:col-span-3">
            <Card>
              <CardHeader>
                <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
                  <CardTitle className="flex items-center gap-2">
                    <MapTrifold className="h-5 w-5" />
                    Interactive Risk Map
                  </CardTitle>
                  <div className="flex flex-wrap items-center gap-2">
                    {/* Map Type Selector */}
                    <Select value={mapTypeId} onValueChange={(value) => setMapTypeId(value as any)}>
                      <SelectTrigger className="w-32" style={{ height: 44 }} aria-label="Map type">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="satellite">Satellite</SelectItem>
                        <SelectItem value="terrain">Terrain</SelectItem>
                        <SelectItem value="roadmap">Roadmap</SelectItem>
                        <SelectItem value="hybrid">Hybrid</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                </div>
              </CardHeader>
              <CardContent>
                {/* Google Map */}
                <div className="w-full h-96 rounded-lg overflow-hidden border relative">
                  <GoogleMap
                    style={{ width: '100%', height: '100%' }}
                    defaultCenter={{ lat: 36.7, lng: -119.8 }}
                    defaultZoom={7}
                    mapTypeId={mapTypeId}
                    gestureHandling="greedy"
                    disableDefaultUI={false}
                  >
                    {/* Risk Zone Overlay (rendered BEFORE fires so fires paint on top) */}
                    {zoneLevel === "counties" && (
                      <CountyRiskOverlay
                        visible={show.zones}
                        onCountyClick={(name, risk) =>
                          pickZone({ ...risk, name, level: "County" })
                        }
                      />
                    )}
                    {zoneLevel === "zip-codes" && (
                      <ZipCodeRiskOverlay
                        visible={show.zones}
                        onZoneClick={(name, risk) =>
                          pickZone({ ...risk, name, level: "ZIP Code" })
                        }
                      />
                    )}
                    {zoneLevel === "census-tracts" && (
                      <CensusTractRiskOverlay
                        visible={show.zones}
                        onZoneClick={(name, risk) =>
                          pickZone({ ...risk, name, level: "Census Tract" })
                        }
                      />
                    )}
                    {zoneLevel === "neighborhoods" && (
                      <NeighborhoodRiskOverlay
                        visible={show.zones}
                        onZoneClick={(name, risk) =>
                          pickZone({ ...risk, name, level: "City / neighborhood" })
                        }
                      />
                    )}

                    {/* Live Active Fires — rendered AFTER zones so the fire canvas
                        is on top and fire polygons are easier to click. Zone clicks
                        on empty fire areas still pass through to the zone overlay. */}
                    <FirePerimetersOverlay
                      showFires={show.fires}
                      layersBelow={opsLayers.below}
                      layersAbove={opsLayers.above}
                      onPerimeters={setPerimeters}
                      restackKey={zoneLevel}
                    />
                  </GoogleMap>
                  {/* Zone popup — independent of the fire popup (which lives inside
                      FirePerimetersOverlay). Both can be open at once. */}
                  {selectedZone && (
                    <div
                      role="dialog"
                      aria-label={`${selectedZone.name} risk details`}
                      style={{
                        position: 'absolute',
                        left: 12,
                        top: 12,
                        zIndex: 1000,
                        background: 'white',
                        border: '1px solid #e5e7eb',
                        borderRadius: 8,
                        padding: 14,
                        boxSizing: 'border-box',
                        minWidth: 'min(240px, calc(100% - 24px))',
                        maxWidth: 'min(320px, calc(100% - 24px))',
                        // The map box is h-96 with overflow-hidden: 75vh overflowed it and cut off the bottom rows.
                        maxHeight: 'calc(100% - 24px)',
                        overflowY: 'auto',
                        boxShadow: '0 10px 15px -3px rgba(0,0,0,0.1), 0 4px 6px -4px rgba(0,0,0,0.05)',
                        fontSize: 12,
                        lineHeight: 1.55,
                      }}
                    >
                      <button
                        onClick={() => setSelectedZone(null)}
                        aria-label="Close zone details"
                        style={{ position: 'absolute', top: 0, right: 0, width: 44, height: 44, background: 'none', border: 'none', cursor: 'pointer', fontSize: 20, color: '#4b5563' }}
                      ><X size={18} aria-hidden="true" /></button>
                      <div style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: 0.5, color: '#4b5563', marginBottom: 4, paddingRight: 32 }}>{selectedZone.level}</div>
                      <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 8, paddingRight: 32 }}>{selectedZone.name}</div>
                      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8, marginBottom: 10 }}>
                        <span style={{ background: zoneLabelColors(selectedZone.label, selectedZone.risk_score).bg, color: zoneLabelColors(selectedZone.label, selectedZone.risk_score).fg, padding: '2px 8px', borderRadius: 999, fontSize: 11, fontWeight: 600 }}>
                          {selectedZone.label}
                        </span>
                        <span style={{ color: '#374151', fontWeight: 600 }}>{(selectedZone.risk_score * 100).toFixed(0)}% risk score</span>
                        {selectedZone.data_quality === 'default' && (
                          <span title="Some inputs fell back to interpolated defaults while live data loads" style={{ background: '#fef3c7', color: '#92400e', padding: '2px 6px', borderRadius: 6, fontSize: 11, fontWeight: 600 }}>approximate</span>
                        )}
                      </div>
                      {selectedZone.features ? (
                        <div style={{ display: 'grid', gridTemplateColumns: '1fr', gap: 6 }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                            <span><Leaf size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> <strong>Vegetation greenness (EVI)</strong></span>
                            <span style={{ fontVariantNumeric: 'tabular-nums' }}>{selectedZone.features.evi?.toFixed(3)}</span>
                          </div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                            <span><ThermometerHot size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> <strong>Air temperature</strong></span>
                            <span style={{ fontVariantNumeric: 'tabular-nums' }}>{Number.isFinite(selectedZone.features.air_temp_encoded) ? ((((selectedZone.features.air_temp_encoded as number) * 0.02) - 273.15) * 9 / 5 + 32).toFixed(1) + '°F' : '—'}</span>
                          </div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                            <span><Wind size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> <strong>Wind speed</strong></span>
                            <span style={{ fontVariantNumeric: 'tabular-nums' }}>{selectedZone.features.wind?.toFixed(1) ?? '—'} m/s</span>
                          </div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                            <span><Drop size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> <strong>Relative humidity</strong></span>
                            <span style={{ fontVariantNumeric: 'tabular-nums' }}>{selectedZone.features.humidity?.toFixed(0) ?? '—'}%</span>
                          </div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                            <span><Mountains size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> <strong>Elevation</strong></span>
                            <span style={{ fontVariantNumeric: 'tabular-nums' }}>{Math.round(selectedZone.features.elevation ?? 0)} m</span>
                          </div>
                          <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                            <span><Sun size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> <strong>Drought index (KBDI, 0 to 800)</strong></span>
                            <span style={{ fontVariantNumeric: 'tabular-nums' }}>{selectedZone.features.kbdi?.toFixed(0) ?? '—'}</span>
                          </div>
                        </div>
                      ) : (
                        <div role="status" style={{ fontSize: 12, color: '#4b5563' }}>Parameter breakdown loading…</div>
                      )}
                      {(selectedZone.model ?? 'v3.4') !== 'v3.4' && (
                        <div style={{ marginTop: 12 }}><ZoneV35Details zone={selectedZone} /></div>
                      )}
                    </div>
                  )}
                </div>
                {opsPick && forecast.f && (
                  <OpsPickCard pick={opsPick} f={forecast.f} hour={hour} onClose={() => setOpsPick(null)} />
                )}
                <OpsPanel show={show} setShow={setShow} hour={hour} setHour={setHour} forecast={forecast} />

                {/* Map Legend — Risk Zones mirror the canonical NFDRS 5-tier
                    model from lib/riskTiers.ts (same scale the backend uses). */}
                <div className="mt-4 bg-gray-50 rounded-lg p-4 space-y-4">
                  <div>
                    <h4 className="font-semibold text-sm mb-1">Risk level</h4>
                    <p className="text-xs text-muted-foreground mb-2">Model estimate of the chance a fire starts and grows past 1,000 acres today. Five levels, 20 points each.</p>
                    <div className="grid grid-cols-2 md:grid-cols-3 gap-x-3 gap-y-1.5 text-sm">
                      {RISK_TIERS_ASC.map((t, i) => {
                        const upper = i === RISK_TIERS_ASC.length - 1 ? 1.0 : RISK_TIERS_ASC[i + 1].cutoff;
                        return (
                          <div key={t.label} className="flex items-center gap-2">
                            <div className="w-4 h-3 rounded border border-gray-300" style={{ backgroundColor: t.hex }} />
                            <span><strong>{t.label}</strong>{' '}
                              <span className="text-xs text-muted-foreground whitespace-nowrap">{(t.cutoff*100).toFixed(0)}–{(upper*100).toFixed(0)}%</span>
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                  <div>
                    <h4 className="font-semibold text-sm mb-1">Active fire outlines by containment</h4>
                    <p className="text-xs text-muted-foreground mb-2">Containment is how much of a fire's edge crews have under control.</p>
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
                      <div className="flex items-center gap-2">
                        <div className="w-4 h-3 rounded border border-gray-300" style={{ backgroundColor: "#dc2626" }} />
                        <span>0–24 % (red)</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <div className="w-4 h-3 rounded border border-gray-300" style={{ backgroundColor: "#f97316" }} />
                        <span>25–49 % (orange)</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <div className="w-4 h-3 rounded border border-gray-300" style={{ backgroundColor: "#facc15" }} />
                        <span>50–99 % (yellow)</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <div className="w-4 h-3 rounded border border-gray-300" style={{ backgroundColor: "#ffffff" }} />
                        <span>100 % (white, hidden)</span>
                      </div>
                    </div>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    Sources: fire outlines from NIFC WFIGS perimeters (fully contained fires are hidden); risk levels from the FireScope model. Tap or click an area for the inputs behind its score.
                  </p>
                </div>
              </CardContent>
            </Card>
          </div>

          {/* Sidebar */}
          <div className="space-y-4">
            {/* Zone Level */}
            <Card>
              <CardHeader>
                <CardTitle className="text-sm">Area size</CardTitle>
              </CardHeader>
              <CardContent>
                <select aria-label="Area size for risk levels" value={zoneLevel} onChange={(e) => setZoneLevel(e.target.value as ZoneLevel)} className="w-full text-sm border rounded px-2 bg-background" style={{ height: 44 }}>
                  <option value="counties">Counties (58)</option>
                  <option value="zip-codes">ZIP Codes (1,769)</option>
                  <option value="neighborhoods">Cities &amp; neighborhoods (2,834)</option>
                  <option value="census-tracts">Census Tracts (8,041)</option>
                </select>
                <p className="text-xs text-muted-foreground mt-2">Smaller areas show more local detail.</p>
              </CardContent>
            </Card>

            {/* Selected Item Details */}
            {(selectedIncidentData || selectedStationData) && (
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2">
                    <Info className="h-5 w-5" />
                    Details
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  {selectedIncidentData && (
                    <div className="space-y-2">
                      <h3 className="font-medium">{selectedIncidentData.name}</h3>
                      <Badge variant={selectedIncidentData.status === "active" ? "destructive" : "secondary"}>
                        {selectedIncidentData.status}
                      </Badge>
                      <div className="text-sm space-y-1">
                        <div>Size: {selectedIncidentData.acres.toLocaleString()} acres</div>
                        <div>Containment: {selectedIncidentData.containment}%</div>
                        <div>Started: {selectedIncidentData.startDate}</div>
                        <div>Threat: {selectedIncidentData.threatLevel}</div>
                      </div>
                    </div>
                  )}

                  {selectedStationData && (
                    <div className="space-y-2">
                      <h3 className="font-medium">{selectedStationData.name}</h3>
                      <div className="grid grid-cols-2 gap-2 text-sm">
                        <div className="flex items-center gap-1">
                          <ThermometerHot className="h-3 w-3" />
                          {selectedStationData.temperature}°F
                        </div>
                        <div className="flex items-center gap-1">
                          <Drop className="h-3 w-3" />
                          {selectedStationData.humidity}%
                        </div>
                        <div className="flex items-center gap-1">
                          <Wind className="h-3 w-3" />
                          {selectedStationData.windSpeed} mph
                        </div>
                        <div className="text-xs">
                          Dir: {selectedStationData.windDirection}°
                        </div>
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>
            )}
          </div>
        </div>

        {/* Summary Statistics */}
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
          <Card>
            <CardContent className="pt-6">
              <div className="flex items-center gap-2">
                <Warning className="h-5 w-5 text-red-500" />
                <div>
                  <div className="text-2xl font-bold">
                    {loadingFires ? "..." : firesError ? "—" : fireIncidents.filter(f => f.status === "active").length}
                  </div>
                  <div className="text-sm text-muted-foreground">Active Fires</div>
                </div>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardContent className="pt-6">
              <div className="flex items-center gap-2">
                <Fire className="h-5 w-5 text-orange-500" />
                <div>
                  <div className="text-2xl font-bold">
                    {loadingFires ? "..." : firesError ? "—" : fireIncidents.length}
                  </div>
                  <div className="text-sm text-muted-foreground">Total Incidents</div>
                </div>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardContent className="pt-6">
              <div className="flex items-center gap-2">
                <MapTrifold className="h-5 w-5 text-purple-500" />
                <div>
                  <div className="text-2xl font-bold">Active</div>
                  <div className="text-sm text-muted-foreground">Risk Zones</div>
                </div>
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardContent className="pt-6">
              <div className="flex items-center gap-2">
                <Clock className="h-5 w-5 text-green-500" />
                <div>
                  <div className="text-2xl font-bold">{loadingFires ? "Loading" : firesError ? "Unavailable" : "Live"}</div>
                  <div className="text-sm text-muted-foreground">{firesError ? "CAL FIRE feed failed to load" : "Data Feed"}</div>
                </div>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    </TooltipProvider>
  );
}