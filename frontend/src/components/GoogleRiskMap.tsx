import { Leaf, ThermometerHot, Wind, Drop, Mountains, Sun, X } from "@phosphor-icons/react";
import { useEffect, useMemo, useRef, useState } from 'react';
import { Map, useMap } from '@vis.gl/react-google-maps';
import { GoogleMapsOverlay } from '@deck.gl/google-maps';
import { SafeGoogleMapsOverlay } from '../lib/safeOverlay';
import { GeoJsonLayer } from '@deck.gl/layers';
import type { Layer } from '@deck.gl/core';
import { apiFetch } from '../services/api';
import { useFeed, redFlagLayer } from './ops-feeds';
import { RedFlagStatus } from './red-flag-status';
import { CountyRiskOverlay } from './CountyRiskOverlay';
import { ZipCodeRiskOverlay } from './ZipCodeRiskOverlay';
import { CensusTractRiskOverlay } from './CensusTractRiskOverlay';
import { NeighborhoodRiskOverlay } from './NeighborhoodRiskOverlay';
import { ZoneV35Details, type V35Zone } from "./ZoneV35Details";

interface SavedLocation { id: number; name: string; lat: number; lon: number; }

// Up to 20 saved locations are rendered per map. If a user has more, only the
// first 20 (most recently added) are drawn and the map is framed around those.
export const MAX_SAVED_LOCATIONS = 20;
const NO_LAYERS: Layer[] = [];

export function SavedLocationsOverlay({ clickable = true }: { clickable?: boolean } = {}) {
  const map = useMap();
  const markersRef = useRef<google.maps.Marker[]>([]);
  const didInitialFitRef = useRef(false);
  const [locations, setLocations] = useState<SavedLocation[]>([]);

  useEffect(() => {
    apiFetch('/me/locations')
      .then((r) => (r.ok ? r.json() : []))
      .then((data) => {
        if (Array.isArray(data)) {
          const valid = data.filter((l: any) => typeof l?.lat === 'number' && typeof l?.lon === 'number');
          setLocations(valid.slice(0, MAX_SAVED_LOCATIONS));
        }
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!map) return;
    markersRef.current.forEach((m) => m.setMap(null));
    markersRef.current = [];
    if (locations.length === 0) return;

    const markers = locations.map((loc) =>
      new google.maps.Marker({
        position: { lat: loc.lat, lng: loc.lon },
        map,
        title: loc.name,
        clickable,  // false on the Shelters map: only shelters, evacuation zones and fires are clickable there
        zIndex: 9999,
        icon: {
          path: google.maps.SymbolPath.CIRCLE,
          scale: 9,
          fillColor: '#2563eb',
          fillOpacity: 1,
          strokeColor: '#ffffff',
          strokeWeight: 2,
        },
      })
    );
    markersRef.current = markers;

    // Frame the map around the user's saved locations the first time they load
    // so the user starts at the area they care about. Only fit once — subsequent
    // re-renders (from other overlays / state changes) should not override pan/zoom.
    if (!didInitialFitRef.current) {
      didInitialFitRef.current = true;
      if (locations.length === 1) {
        map.setCenter({ lat: locations[0].lat, lng: locations[0].lon });
        map.setZoom(11);
      } else {
        const bounds = new google.maps.LatLngBounds();
        locations.forEach((l) => bounds.extend({ lat: l.lat, lng: l.lon }));
        map.fitBounds(bounds, 80);
      }
    }

    return () => {
      markers.forEach((m) => m.setMap(null));
      markersRef.current = [];
    };
  }, [map, locations, clickable]);

  return null;
}

// One deck overlay holds the fire outlines plus any caller layers, drawn in order
// layersBelow < fires < layersAbove. Defaults keep the plain fire-outline map.
export function FirePerimetersOverlay({
  showFires = true,
  layersBelow = NO_LAYERS,
  layersAbove = NO_LAYERS,
  onPerimeters,
}: {
  showFires?: boolean;
  layersBelow?: Layer[];
  layersAbove?: Layer[];
  onPerimeters?: (fc: any) => void;
} = {}) {
  const map = useMap();
  const overlayRef = useRef<GoogleMapsOverlay | null>(null);
  const [nifcPerimeters, setNifcPerimeters] = useState<any>(null);
  const [selectedPerimeter, setSelectedPerimeter] = useState<any>(null);

  useEffect(() => {
    let cancelled = false;
    let attempt = 0;
    const maxAttempts = 5;
    const load = async () => {
      while (!cancelled && attempt < maxAttempts) {
        attempt += 1;
        try {
          const r = await apiFetch('/fire-perimeters');
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          const data = await r.json();
          if (cancelled) return;
          const features = Array.isArray(data?.features)
            ? data.features.filter((f: any) => {
                const raw = f?.properties?.attr_PercentContained;
                return raw == null || Number(raw) < 100;
              })
            : [];
          console.log(`[dashboard] NIFC perimeters loaded: ${features.length} active CA fires`);
          setNifcPerimeters({ type: 'FeatureCollection', ...data, features });
          return;
        } catch (e) {
          console.error(`[dashboard] NIFC perimeters attempt ${attempt} failed:`, e);
        }
        await new Promise((res) => setTimeout(res, 3000 * attempt));
      }
    };
    load();
    return () => { cancelled = true; };
  }, []);

  useEffect(() => { if (!showFires) setSelectedPerimeter(null); }, [showFires]);
  useEffect(() => { if (nifcPerimeters) onPerimeters?.(nifcPerimeters); }, [nifcPerimeters, onPerimeters]);

  // Create the overlay ONCE per map; layers change in place via setProps below.
  useEffect(() => {
    if (!map) return;
    const overlay = new SafeGoogleMapsOverlay({ layers: [], pickingRadius: 8, style: { zIndex: '1' } });
    overlay.setMap(map);
    overlayRef.current = overlay;
    return () => {
      overlay.setMap(null);
      overlay.finalize();
      overlayRef.current = null;
    };
  }, [map]);


  useEffect(() => {
    if (!overlayRef.current) return;

    const colorForPct = (raw: any): [number, number, number, number] => {
      const pct = raw == null ? 0 : Number(raw);
      if (pct >= 100) return [255, 255, 255, 230];
      if (pct >= 50) return [250, 204, 21, 240];
      if (pct >= 25) return [249, 115, 22, 240];
      return [220, 38, 38, 240];
    };

    const fires = nifcPerimeters?.features?.length
      ? [new GeoJsonLayer({
          id: 'nifc-perimeters',
          data: nifcPerimeters,
          visible: showFires,
          pickable: true,
          stroked: true,
          filled: true,
          lineWidthMinPixels: 3,
          getLineColor: (f: any) => colorForPct(f.properties?.attr_PercentContained),
          getFillColor: (f: any) => colorForPct(f.properties?.attr_PercentContained),
          getLineWidth: 3,
          onClick: (info: any) => {
            if (info.object) {
              setSelectedPerimeter({ ...info.object.properties, x: info.x, y: info.y });
              return true;
            }
            return false;
          },
          updateTriggers: {
            getFillColor: [nifcPerimeters.features.length],
            getLineColor: [nifcPerimeters.features.length],
          },
        })]
      : [];
    overlayRef.current.setProps({ layers: [...layersBelow, ...fires, ...layersAbove] });
  }, [map, nifcPerimeters, showFires, layersBelow, layersAbove]);

  return (
    <>
      {selectedPerimeter && (
        <div
          style={{
            position: 'absolute',
            left: '50%',
            top: 12,
            transform: 'translateX(-50%)',
            zIndex: 1000,
            background: 'white',
            border: '1px solid #e5e7eb',
            borderRadius: 8,
            padding: 12,
            maxWidth: 'min(280px, calc(100% - 24px))',
            maxHeight: 'calc(100% - 24px)',
            overflowY: 'auto',
            boxShadow: '0 4px 6px rgba(0,0,0,0.1)',
            fontSize: 12,
            lineHeight: 1.5,
          }}
        >
          <button
            onClick={() => setSelectedPerimeter(null)}
            aria-label="Close fire details"
            style={{ position: 'absolute', top: 0, right: 0, width: 44, height: 44, background: 'none', border: 'none', cursor: 'pointer', fontSize: 18, color: '#4b5563' }}
          ><X size={16} aria-hidden="true" /></button>
          <div style={{ fontWeight: 700, marginBottom: 4, paddingRight: 16 }}>{selectedPerimeter.poly_IncidentName || selectedPerimeter.attr_IncidentName || 'Fire Perimeter'}</div>
          {selectedPerimeter.poly_GISAcres != null && <div><strong>Acres:</strong> {Number(selectedPerimeter.poly_GISAcres).toLocaleString(undefined, { maximumFractionDigits: 2 })}</div>}
          {(() => {
            const raw = selectedPerimeter.attr_PercentContained;
            const pct = raw == null ? null : Number(raw);
            const tier = pct == null ? 'Unknown (0–24%)' : pct >= 100 ? '100%' : pct >= 50 ? `${pct}% (50–99%)` : pct >= 25 ? `${pct}% (25–49%)` : `${pct}% (0–24%)`;
            const color = pct == null ? '#dc2626' : pct >= 100 ? '#ffffff' : pct >= 50 ? '#facc15' : pct >= 25 ? '#f97316' : '#dc2626';
            return (
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 2 }}>
                <span style={{ width: 10, height: 10, borderRadius: 2, background: color, border: '1px solid #d1d5db', display: 'inline-block' }} />
                <div><strong>Contained:</strong> {tier}</div>
              </div>
            );
          })()}
          {selectedPerimeter.poly_FeatureCategory && <div><strong>Category:</strong> {selectedPerimeter.poly_FeatureCategory}</div>}
        </div>
      )}
    </>
  );
}

interface GoogleRiskMapProps {
  center?: { lat: number; lng: number };
  zoom?: number;
  height?: string;
}

type ZoneLevel = "counties" | "zip-codes" | "census-tracts" | "neighborhoods";

interface SelectedZone extends V35Zone {
  name: string;
  risk_score: number;
  label: string;
  features?: { evi: number; air_temp_encoded: number; wind: number; humidity?: number; elevation: number; kbdi?: number };
  data_quality?: "live" | "default";
  level: string;
}

// Canonical 5-tier colors — matches lib/riskTiers.ts hex values so the
// chip in the popup is the exact same color as the polygon underneath it.
function labelColor(label: string) {
  switch ((label || "").trim()) {
    case "Extreme":   return "#7f1d1d";
    case "Very High": return "#dc2626";
    case "High":      return "#f97316";
    case "Moderate":  return "#facc15";
    case "Low":       return "#22c55e";
    default:          return "#9ca3af"; // unknown label — gray
  }
}

export function GoogleRiskMap({
  center = { lat: 36.7783, lng: -119.4179 },
  zoom = 6,
  zoneLevel: zoneLevelProp,
  onZoneLevelChange,
}: GoogleRiskMapProps & {
  zoneLevel?: ZoneLevel;
  onZoneLevelChange?: (z: ZoneLevel) => void;
}) {
  // Controlled-or-uncontrolled: if parent passes zoneLevel + onZoneLevelChange
  // we use those; otherwise we keep our own internal state so older callers
  // (e.g. the standalone risk-map page) still work without changes.
  const [internalZoneLevel, setInternalZoneLevel] = useState<ZoneLevel>("counties");
  const zoneLevel = zoneLevelProp ?? internalZoneLevel;
  const setZoneLevel = (z: ZoneLevel) => {
    if (onZoneLevelChange) onZoneLevelChange(z);
    else setInternalZoneLevel(z);
  };
  const [selectedZone, setSelectedZone] = useState<SelectedZone | null>(null);

  const levelLabel: Record<ZoneLevel, string> = {
    "counties": "Counties (58)",
    "zip-codes": "ZIP Codes (1,769)",
    "neighborhoods": "Cities & neighborhoods (2,834)",
    "census-tracts": "Census Tracts (8,041)",
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold tracking-tight">Risk Zones</h3>
          <p className="text-xs text-muted-foreground">ML-predicted wildfire risk — click a zone for details</p>
        </div>
        <select
          value={zoneLevel}
          onChange={(e) => { setZoneLevel(e.target.value as ZoneLevel); setSelectedZone(null); }}
          className="text-xs border rounded-md px-2 py-1.5 bg-background shadow-sm"
          aria-label="Risk zone level"
        >
          {(Object.keys(levelLabel) as ZoneLevel[]).map((k) => (
            <option key={k} value={k}>{levelLabel[k]}</option>
          ))}
        </select>
      </div>
      <div style={{ height: 420, position: 'relative' }} className="w-full rounded-lg overflow-hidden border shadow-sm">
        <Map
          style={{ width: '100%', height: '100%' }}
          defaultCenter={center}
          defaultZoom={zoom}
          gestureHandling="greedy"
          disableDefaultUI
          mapTypeId="roadmap"
        >
          {zoneLevel === "counties" && (
            <CountyRiskOverlay
              onCountyClick={(name, risk) =>
                setSelectedZone({ ...risk, name, level: "County" })
              }
            />
          )}
          {zoneLevel === "zip-codes" && (
            <ZipCodeRiskOverlay
              onZoneClick={(name, risk) =>
                setSelectedZone({ ...risk, name, level: "ZIP Code" })
              }
            />
          )}
          {zoneLevel === "census-tracts" && (
            <CensusTractRiskOverlay
              onZoneClick={(name, risk) =>
                setSelectedZone({ ...risk, name, level: "Census Tract" })
              }
            />
          )}
          {zoneLevel === "neighborhoods" && (
            <NeighborhoodRiskOverlay
              onZoneClick={(name, risk) =>
                setSelectedZone({ ...risk, name, level: "City / neighborhood" })
              }
            />
          )}
          <SavedLocationsOverlay />
        </Map>
        {selectedZone && (
          <div
            style={{
              position: 'absolute',
              left: '50%',
              top: 12,
              transform: 'translateX(-50%)',
              zIndex: 1000,
              background: 'white',
              border: '1px solid #e5e7eb',
              borderRadius: 8,
              padding: 14,
              minWidth: 'min(260px, calc(100% - 24px))',
              maxWidth: 'min(340px, calc(100% - 24px))',
              // the map box is 420 px with overflow hidden: 75vh let the bottom rows fall outside it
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
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6, paddingRight: 20 }}>
              <span style={{ fontSize: 10, textTransform: 'uppercase', letterSpacing: 0.5, color: '#6b7280' }}>{selectedZone.level}</span>
            </div>
            <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 8 }}>{selectedZone.name}</div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10 }}>
              <span style={{ background: labelColor(selectedZone.label), color: 'white', padding: '2px 8px', borderRadius: 999, fontSize: 11, fontWeight: 600 }}>
                {selectedZone.label}
              </span>
              <span style={{ color: '#374151', fontWeight: 600 }}>{`${(selectedZone.risk_score * 100).toFixed(0)}% risk`}</span>
              {selectedZone.data_quality === 'default' && (
                <span title="Some features fell back to interpolated defaults; cache is warming" style={{ background: '#fef3c7', color: '#92400e', padding: '2px 6px', borderRadius: 6, fontSize: 10, fontWeight: 600 }}>approx</span>
              )}
            </div>
            {selectedZone.features ? (
              <>
                <div style={{ fontSize: 10, textTransform: 'uppercase', letterSpacing: 0.5, color: '#6b7280', marginBottom: 6 }}>Why this risk — model inputs</div>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr', gap: 6 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                    <span><strong><Leaf size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> Vegetation (EVI):</strong><br /><span style={{ color: '#6b7280', fontSize: 11 }}>Greener = more fuel</span></span>
                    <span style={{ fontVariantNumeric: 'tabular-nums' }}>{selectedZone.features.evi?.toFixed(3)}</span>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                    <span><strong><ThermometerHot size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> Air Temperature:</strong><br /><span style={{ color: '#6b7280', fontSize: 11 }}>Hotter air dries fuel</span></span>
                    <span style={{ fontVariantNumeric: 'tabular-nums' }}>{Number.isFinite(selectedZone.features.air_temp_encoded) ? ((((selectedZone.features.air_temp_encoded as number) * 0.02) - 273.15) * 9 / 5 + 32).toFixed(1) + '°F' : '—'}</span>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                    <span><strong><Wind size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> Wind Speed:</strong><br /><span style={{ color: '#6b7280', fontSize: 11 }}>Faster wind spreads fire</span></span>
                    <span style={{ fontVariantNumeric: 'tabular-nums' }}>{selectedZone.features.wind?.toFixed(1) ?? '—'} m/s</span>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                    <span><strong><Drop size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> Humidity:</strong><br /><span style={{ color: '#6b7280', fontSize: 11 }}>Moist air slows ignition</span></span>
                    <span style={{ fontVariantNumeric: 'tabular-nums' }}>{selectedZone.features.humidity?.toFixed(0) ?? '—'}%</span>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                    <span><strong><Mountains size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> Elevation:</strong><br /><span style={{ color: '#6b7280', fontSize: 11 }}>Slope + altitude affect burn</span></span>
                    <span style={{ fontVariantNumeric: 'tabular-nums' }}>{Math.round(selectedZone.features.elevation ?? 0)} m</span>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                    <span><strong><Sun size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> Drought (KBDI):</strong><br /><span style={{ color: '#6b7280', fontSize: 11 }}>0=saturated, 800=severe</span></span>
                    <span style={{ fontVariantNumeric: 'tabular-nums' }}>{selectedZone.features.kbdi?.toFixed(0) ?? '—'}</span>
                  </div>
                </div>
                {(selectedZone.model ?? 'v3.4') !== 'v3.4' ? (
                  <div style={{ marginTop: 12 }}><ZoneV35Details zone={selectedZone} /></div>
                ) : (
                  <div style={{ marginTop: 8, fontSize: 10, color: '#9ca3af' }}>Monotonic gradient-boosted model (isotonic-calibrated) · MODIS EVI + Open-Meteo + USGS 3DEP + NASA POWER (KBDI).</div>
                )}
              </>
            ) : (
              <div style={{ fontSize: 11, color: '#6b7280' }}>Parameter breakdown loading…</div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export function ActiveFiresMap({
  center = { lat: 36.7783, lng: -119.4179 },
  zoom = 6,
}: { center?: { lat: number; lng: number }; zoom?: number } = {}) {
  // Self-contained count (in-scope) — /fire-perimeters is cached, so this is cheap
  // and avoids reaching into the child overlay's state.
  const [fireCount, setFireCount] = useState<number | null>(null);
  const redFlag = useFeed('redflag', true);
  const rfLayers = useMemo(() => (redFlag.data?.features.length ? [redFlagLayer(redFlag.data)] : NO_LAYERS), [redFlag.data]);
  useEffect(() => {
    apiFetch('/fire-perimeters')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (d?.features) setFireCount(d.features.length); })
      .catch(() => {});
  }, []);
  return (
    <div className="space-y-3">
      <div>
        <h3 className="text-sm font-semibold tracking-tight">
          Active Fires{fireCount != null ? ` — ${fireCount} active in California` : ''}
        </h3>
        <p className="text-xs text-muted-foreground">Live NIFC perimeter polygons for active California wildfires (fully contained fires hidden), with NWS Red Flag Warnings shaded pink</p>
      </div>
      <div style={{ height: 420, position: 'relative' }} className="w-full rounded-lg overflow-hidden border shadow-sm">
        <Map
          style={{ width: '100%', height: '100%' }}
          defaultCenter={center}
          defaultZoom={zoom}
          gestureHandling="greedy"
          disableDefaultUI
          mapTypeId="roadmap"
        >
          <FirePerimetersOverlay layersBelow={rfLayers} />
          <SavedLocationsOverlay />
        </Map>
      </div>
      <RedFlagStatus feed={redFlag.data} error={redFlag.st?.state === 'down' ? redFlag.st.note : undefined} />
    </div>
  );
}
