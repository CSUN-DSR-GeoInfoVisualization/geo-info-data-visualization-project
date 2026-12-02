import { useCallback, useEffect, useRef, useState } from "react";
import { Flask, MapTrifold as MapIcon, SlidersHorizontal, Stack, Fire, PaperPlaneTilt, Clock, CircleNotch, Wheelchair, Lightning, Check, X } from "@phosphor-icons/react";
import { Map, useMap } from "@vis.gl/react-google-maps";
import { GoogleMapsOverlay } from "@deck.gl/google-maps";
import { GeoJsonLayer, IconLayer } from "@deck.gl/layers";
import { firmsPointsToPolygonCollection } from "../utils/firmsPolygons";
import { CenteredInfoCard } from "./centered-info-card";
import { MapLegend } from "./map-legend";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { apiFetch } from "../services/api";
import countyGeoJson from "../Data/california-counties.json";

interface ResearchPageProps {
  userRole: string | null;
  isGuest?: boolean;
  onLoginRequired?: () => void;
}

/* ------------------------------------------------------------------ */
/*  Public / Resident view — info + request access                     */
/* ------------------------------------------------------------------ */
function RequestAccessView({ isGuest, onLoginRequired }: { isGuest?: boolean; onLoginRequired?: () => void }) {
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    // Guests don't have a server account, so skip the role-request lookup
    // (would 401) and go straight to the showcase.
    if (isGuest) {
      setLoading(false);
      return;
    }
    apiFetch("/me/role-request")
      .then((r) => r.json())
      .then((data) => {
        if (data && data.status === "pending") setPending(true);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [isGuest]);

  const submit = async () => {
    // Guests cannot create role requests until they have an account; bounce
    // them through auth and the parent will route back here on success.
    if (isGuest) {
      onLoginRequired?.();
      return;
    }
    const r = await apiFetch("/me/role-request", {
      method: "POST",
      body: JSON.stringify({ role: "Researcher", reason }),
    });
    if (r.ok) {
      setSubmitted(true);
      setPending(true);
    }
  };

  if (loading) {
    return (
      <div className="flex justify-center" style={{ padding: "80px 0" }}>
        <CircleNotch className="h-8 w-8 animate-spin text-muted-foreground" aria-label="Loading" />
      </div>
    );
  }

  return (
    <div className="mx-auto space-y-6" style={{ maxWidth: 768 }}>
      <div className="text-center space-y-4">
        <Flask className="mx-auto text-blue-500" style={{ width: 56, height: 56 }} aria-hidden="true" />
        <h1 className="text-3xl font-bold">Research Portal</h1>
        <p className="text-lg text-muted-foreground mx-auto" style={{ maxWidth: 576 }}>
          A tool for fire researchers and agency staff: test what-if scenarios on the live risk model,
          zone by zone, alongside active fires and shelters.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {[
          { icon: MapIcon, title: "Interactive fire map", desc: "Satellite fire detections (NASA FIRMS), active fire perimeters (NIFC) and model risk zones on one map" },
          { icon: SlidersHorizontal, title: "What-if sliders", desc: "Change any of the live model's inputs (wind, heat, moisture, vegetation, terrain, people) for a zone and see its risk re-scored" },
          { icon: Stack, title: "Four zone levels", desc: "Counties, ZIP codes, cities and neighborhoods, or census tracts, plus an optional layer of California shelters (FEMA and American Red Cross)" },
          { icon: Fire, title: "Five risk tiers", desc: "Zones are colored Low, Moderate, High, Very High or Extreme, and every tier is also named in text" },
        ].map(({ icon: Icon, title, desc }) => (
          <Card key={title}>
            <CardContent className="pt-6">
              <Icon className="h-8 w-8 mb-3 text-blue-500" />
              <h3 className="mb-1" style={{ fontWeight: 600 }}>{title}</h3>
              <p className="text-sm text-muted-foreground">{desc}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      {pending ? (
        <Card className="border-blue-200" style={{ backgroundColor: "#eff6ff" }}>
          <CardContent className="pt-6 text-center">
            <Clock className="h-8 w-8 mx-auto mb-3 text-blue-500" />
            <h3 className="text-lg" style={{ fontWeight: 600 }}>Request pending</h3>
            <p className="text-muted-foreground mt-1">
              Your request for researcher access is awaiting admin approval.
            </p>
          </CardContent>
        </Card>
      ) : submitted ? (
        <Card className="border-green-200" style={{ backgroundColor: "#f0fdf4" }}>
          <CardContent className="pt-6 text-center">
            <h3 className="text-lg" style={{ fontWeight: 600, color: "#15803d" }}>Request submitted</h3>
            <p className="text-muted-foreground mt-1">An admin will review your request shortly.</p>
          </CardContent>
        </Card>
      ) : isGuest ? (
        <Card>
          <CardHeader>
            <CardTitle>Request Researcher Access</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <p className="text-sm text-muted-foreground">
              Researcher access is tied to your FireScope account so admins can review
              requests and grant the right permissions. Sign in or create a free account
              to submit a request; you'll come right back here once you're done.
            </p>
            <Button onClick={() => onLoginRequired?.()} className="w-full">
              <PaperPlaneTilt className="h-4 w-4 mr-2" /> Sign in to request access
            </Button>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardHeader>
            <CardTitle>Request Researcher Access</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div>
              <label htmlFor="research-reason" className="block text-sm font-medium mb-2">
                What do you want to use this tool to research?
              </label>
              <textarea
                id="research-reason"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="e.g., Studying fire risk patterns in Southern California for my thesis..."
                className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm placeholder:text-muted-foreground"
                style={{ minHeight: 100 }}
              />
            </div>
            <Button onClick={submit} disabled={!reason.trim()} className="w-full">
              <PaperPlaneTilt className="h-4 w-4 mr-2" /> Submit Request
            </Button>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  deck.gl overlay — renders inside <Map> using useMap()              */
/* ------------------------------------------------------------------ */
interface UnifiedOverlayProps {
  features: any[];
  zoneGeoJson: any;
  zoneRiskData: Record<string, { risk_score: number; label: string }>;
  zoneNameKey: string;
  onZoneClick?: (name: string, risk: { risk_score: number; label: string }) => void;
  nifcPerimeters?: any;
  showPerimeters?: boolean;
  onPerimeterClick?: (props: any) => void;
  /** Researcher-only: all 8014 CA shelters. */
  shelters?: any[];
  showShelters?: boolean;
  onShelterClick?: (shelter: any) => void;
}

// 5-tier shared palette — lib/riskTiers.ts
import { riskRgba as getRiskColor, tierForScore } from "../lib/riskTiers";
import { WhatIfSliders, type WhatIfInput } from "./WhatIfSliders";
import { ZoneV35Details } from "./ZoneV35Details";
import { shelterPinSvg } from "../lib/shelter-pin-icons";

function UnifiedResearchOverlay({ features, zoneGeoJson, zoneRiskData, zoneNameKey, onZoneClick, nifcPerimeters, showPerimeters, onPerimeterClick, shelters = [], showShelters = false, onShelterClick }: UnifiedOverlayProps) {
  const map = useMap();
  const overlayRef = useRef<GoogleMapsOverlay | null>(null);
  // Refs so callback identity changes don't tear down the overlay (was a major flicker source)
  const onZoneClickRef = useRef(onZoneClick);
  const onPerimeterClickRef = useRef(onPerimeterClick);
  const onShelterClickRef = useRef(onShelterClick);
  const zoneRiskDataRef = useRef(zoneRiskData);
  useEffect(() => { onZoneClickRef.current = onZoneClick; }, [onZoneClick]);
  useEffect(() => { onPerimeterClickRef.current = onPerimeterClick; }, [onPerimeterClick]);
  useEffect(() => { onShelterClickRef.current = onShelterClick; }, [onShelterClick]);
  useEffect(() => { zoneRiskDataRef.current = zoneRiskData; }, [zoneRiskData]);

  // Create overlay ONCE per map mount — survives data changes
  useEffect(() => {
    if (!map) return;
    const overlay = new GoogleMapsOverlay({ layers: [] });
    overlay.setMap(map);
    overlayRef.current = overlay;
    return () => { overlay.setMap(null); overlay.finalize(); overlayRef.current = null; };
  }, [map]);

  // Update layers in-place when data changes
  useEffect(() => {
    if (!overlayRef.current) return;

    const layers: any[] = [];

    // 2. Risk zone polygons (middle layer — clickable)
    if (zoneGeoJson?.features && Object.keys(zoneRiskData).length > 0) {
      const enriched = {
        ...zoneGeoJson,
        features: zoneGeoJson.features.map((f: any) => {
          const name = f.properties?.[zoneNameKey] || f.properties?.name || "";
          const risk = zoneRiskData[name] || { risk_score: 0, label: "Low" };
          return { ...f, properties: { ...f.properties, risk_score: risk.risk_score, risk_label: risk.label, zone_name: name } };
        }),
      };
      layers.push(
        new GeoJsonLayer({
          id: "risk-zones",
          data: enriched,
          pickable: true,
          stroked: true,
          filled: true,
          lineWidthMinPixels: 1,
          getLineColor: [255, 255, 255, 160],
          getLineWidth: 1,
          getFillColor: (f: any) => getRiskColor(f.properties.risk_score || 0),
          onClick: (info: any) => {
            const cb = onZoneClickRef.current;
            if (cb && info.object) {
              const name = info.object.properties?.zone_name || "";
              cb(name, {
                risk_score: info.object.properties?.risk_score || 0,
                label: info.object.properties?.risk_label || "Low",
              });
            }
          },
          updateTriggers: { getFillColor: [JSON.stringify(zoneRiskData)] },
        })
      );
    }

    // 3. FIRMS hotspot zones (polygon boundaries sized by FRP) — below perimeters
    if (features.length > 0) {
      const polygonCollection = firmsPointsToPolygonCollection(features);
      layers.push(
        new GeoJsonLayer({
          id: "firms-zones",
          data: polygonCollection,
          pickable: false,
          stroked: true,
          filled: true,
          lineWidthMinPixels: 1,
          getLineColor: [255, 255, 255, 180],
          getFillColor: (f: any) => {
            const c = f.properties?.confidence || 50;
            if (c >= 80) return [220, 38, 38, 160];
            if (c >= 60) return [234, 88, 12, 140];
            if (c >= 40) return [234, 179, 8, 120];
            return [34, 197, 94, 100];
          },
          getLineWidth: 1,
          updateTriggers: { getFillColor: [features.length] },
        })
      );
    }

    // 4. NIFC fire perimeters — rendered LAST so they sit on top of everything
    if (showPerimeters && nifcPerimeters?.features?.length) {
      const colorForPct = (raw: any): [number, number, number, number] => {
        const pct = raw == null ? 0 : Number(raw);
        if (pct >= 100) return [255, 255, 255, 230];
        if (pct >= 50) return [250, 204, 21, 240];
        if (pct >= 25) return [249, 115, 22, 240];
        return [220, 38, 38, 240];
      };
      layers.push(
        new GeoJsonLayer({
          id: "nifc-perimeters",
          data: nifcPerimeters,
          pickable: true,
          stroked: true,
          filled: true,
          lineWidthMinPixels: 3,
          getLineColor: (f: any) => colorForPct(f.properties?.attr_PercentContained),
          getFillColor: (f: any) => colorForPct(f.properties?.attr_PercentContained),
          getLineWidth: 3,
          onClick: (info: any) => {
            const cb = onPerimeterClickRef.current;
            if (info.object && cb) cb(info.object.properties);
          },
          updateTriggers: {
            getFillColor: [nifcPerimeters.features.length],
            getLineColor: [nifcPerimeters.features.length],
          },
        })
      );
    }

    // 5. Shelters (researcher-only). Same SVG-circle-with-icon pins as the
    // user-facing Shelters & Evac page, colored by facility_usage_code:
    //   EVAC = blue, POST = green, BOTH = purple, default = gray.
    // 8014 icons in one deck.gl IconLayer is well within budget — no
    // clustering, no heatmap. Smooth because UnifiedResearchOverlay's ref
    // pattern only calls setProps on data change, never rebuilds the canvas.
    if (showShelters && shelters.length > 0) {
      const usageColor = (usageCode: string): string => {
        switch ((usageCode || '').toUpperCase()) {
          case 'EVAC': return 'rgb(59,130,246)';  // blue
          case 'POST': return 'rgb(34,197,94)';   // green
          case 'BOTH': return 'rgb(147,51,234)';  // purple
          default:     return 'rgb(156,163,175)'; // gray
        }
      };
      layers.push(
        new IconLayer({
          id: 'shelter-pins',
          data: shelters,
          pickable: true,
          getPosition: (s: any) => [s.longitude, s.latitude],
          getSize: 32,
          getIcon: (s: any) => {
            const size = 32, radius = 14;
            return {
              url: 'data:image/svg+xml;utf8,' + encodeURIComponent(
                shelterPinSvg(s.facility_usage_code, usageColor(s.facility_usage_code), size, radius, 16)
              ),
              width: size, height: size, anchorY: size,
            };
          },
          onClick: (info: any) => {
            const cb = onShelterClickRef.current;
            if (cb && info.object) cb(info.object);
          },
          updateTriggers: { getIcon: [shelters.length] },
        })
      );
    }

    overlayRef.current.setProps({ layers });
  }, [features, zoneGeoJson, zoneRiskData, zoneNameKey, nifcPerimeters, showPerimeters, shelters, showShelters]);

  return null;
}

/* ------------------------------------------------------------------ */
/*  Researcher / Admin view — interactive map with sliders             */
/* ------------------------------------------------------------------ */

// Map the UI's zoneLevel onto the server's override scope vocabulary.
const ZONE_SCOPE: Record<string, string> = {
  "counties": "county",
  "zip-codes": "zip",
  "neighborhoods": "neighborhood",
  "census-tracts": "tract",
};

// Human label for each of the 4 zone types (for the header readout).
const ZONE_LABEL: Record<string, string> = {
  "counties": "Counties",
  "zip-codes": "ZIP Codes",
  "neighborhoods": "Cities & neighborhoods",
  "census-tracts": "Census Tracts",
};

// Section labels: Tailwind's arbitrary sizes and `uppercase` are not in this build's CSS, so set inline.
const SECTION = { fontSize: 11, textTransform: "uppercase", letterSpacing: "0.05em" } as const;
const SMALL = { fontSize: 12, lineHeight: 1.4 } as const;

// Times for users are Pacific, 24-hour.
const pacific = (d: Date) =>
  `${d.toLocaleString("en-US", { timeZone: "America/Los_Angeles", hourCycle: "h23", month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit" })} PT`;

// Below 768 px the control panel stacks under the map: as an overlay it covered almost the whole map
// at phone width and forced 24 sliders into a short nested scroll.
const NARROW = "(max-width: 767px)";
function useNarrow() {
  const [narrow, setNarrow] = useState(() => window.matchMedia(NARROW).matches);
  useEffect(() => {
    const m = window.matchMedia(NARROW);
    const on = () => setNarrow(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return narrow;
}

function ResearchMapView() {
  const narrow = useNarrow();
  const TAP = narrow ? 44 : 32;  // touch-size controls on phones, compact on the desktop overlay
  // Shelter overlay state — opt-in researcher tool, default OFF.
  // Lazy-load shelters only the first time the toggle is flipped on so the
  // page paint isn't paying for the 8014-row payload up front.
  const [showShelters, setShowShelters] = useState(false);
  const [shelters, setShelters] = useState<any[]>([]);
  const [selectedShelter, setSelectedShelter] = useState<any | null>(null);
  const [sheltersFailed, setSheltersFailed] = useState(false);
  useEffect(() => {
    if (!showShelters || shelters.length > 0) return;
    setSheltersFailed(false);
    apiFetch('/shelters?state=CA').then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); }).then(data => {
      const CA = { latMin: 32.5, latMax: 42.0, lonMin: -124.5, lonMax: -114.1 };
      const flat = (data.features || []).map((f: any) => {
        const p = f.properties || {};
        const c = f.geometry?.coordinates || [];
        return { ...p, latitude: Number(c[1]), longitude: Number(c[0]) };
      }).filter((s: any) => (
        s.latitude >= CA.latMin && s.latitude <= CA.latMax &&
        s.longitude >= CA.lonMin && s.longitude <= CA.lonMax
      ));
      setShelters(flat);
      if (flat.length === 0) setSheltersFailed(true);
    }).catch(() => setSheltersFailed(true));
  }, [showShelters, shelters.length]);

  const [days, setDays] = useState(7);
  const [confidenceMin, setConfidenceMin] = useState(0);
  const [frpMin, setFrpMin] = useState(0);
  const [features, setFeatures] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [activeLayer, setActiveLayer] = useState<"fires" | "zones" | "mixed">("mixed");
  const showZones = activeLayer !== "fires";
  const [zoneLevel, setZoneLevel] = useState<"counties" | "zip-codes" | "census-tracts" | "neighborhoods">("counties");
  const [selectedZone, setSelectedZone] = useState<string | null>(null);
  const [selectedZoneRisk, setSelectedZoneRisk] = useState<{ risk_score: number; label: string } | null>(null);
  const [zoneGeoJson, setZoneGeoJson] = useState<any>(countyGeoJson);
  const [zoneRiskData, setZoneRiskData] = useState<Record<string, { risk_score: number; label: string }>>({});
  // Fire perimeters only in Fire and Mixed views; Risk zone view hides them
  const showPerimeters = activeLayer !== "zones";
  const [nifcPerimeters, setNifcPerimeters] = useState<any>(null);
  const [selectedPerimeter, setSelectedPerimeter] = useState<any>(null);
  const [useOverrides, setUseOverrides] = useState(false);
  // What-if sliders: every input the live model uses (served by the API), the selected zone's current
  // values, and per-zone overrides (all inputs) that recolor the map through /research/what-if.
  const [whatIfMeta, setWhatIfMeta] = useState<WhatIfInput[]>([]);
  const [whatIfFailed, setWhatIfFailed] = useState(false);
  const [inputs, setInputs] = useState<Record<string, number | undefined>>({});
  const [zoneOverrides, setZoneOverrides] = useState<Record<string, Record<string, number>>>({});
  // Slider drags settle for 250 ms before the map re-scores (one request per pause, not per tick).
  const [scoredOverrides, setScoredOverrides] = useState(zoneOverrides);
  useEffect(() => {
    const t = setTimeout(() => setScoredOverrides(zoneOverrides), 250);
    return () => clearTimeout(t);
  }, [zoneOverrides]);
  useEffect(() => {
    apiFetch("/research/what-if/inputs")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (Array.isArray(d?.inputs) && d.inputs.length) setWhatIfMeta(d.inputs); else setWhatIfFailed(true); })
      .catch(() => setWhatIfFailed(true));
  }, []);

  useEffect(() => {
    let cancelled = false;
    let attempt = 0;
    const maxAttempts = 5;
    const loadPerimeters = async () => {
      while (!cancelled && attempt < maxAttempts) {
        attempt += 1;
        try {
          const r = await apiFetch("/fire-perimeters");
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          const data = await r.json();
          if (!cancelled && data?.features) {
            console.log(`[research] NIFC perimeters loaded: ${data.features.length}`);
            setNifcPerimeters(data);
            return;
          }
        } catch (e) {
          console.error(`[research] NIFC perimeters attempt ${attempt} failed:`, e);
        }
        await new Promise((res) => setTimeout(res, 3000 * attempt));
      }
    };
    loadPerimeters();
    return () => { cancelled = true; };
  }, []);

  const fetchData = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({
        days: String(days),
        confidence_min: String(confidenceMin),
        frp_min: String(frpMin),
      });
      const r = await apiFetch(`/research/fire-data?${params}`);
      if (r.ok) {
        const data = await r.json();
        setFeatures(data.features || []);
      }
    } catch (e) { console.warn("research fire-data fetch failed:", e); }
    setLoading(false);
  }, [days, confidenceMin, frpMin]);

  useEffect(() => {
    const timer = setTimeout(fetchData, 500);
    return () => clearTimeout(timer);
  }, [fetchData]);

  // Load zone boundaries when level changes
  useEffect(() => {
    if (zoneLevel === "counties") {
      setZoneGeoJson(countyGeoJson);
    } else {
      apiFetch(`/research/boundaries/${zoneLevel}`)
        .then((r) => r.json())
        .then((data) => { if (data?.features) setZoneGeoJson(data); })
        .catch((e) => console.warn(`Failed to load ${zoneLevel}:`, e));
    }
    setZoneRiskData({}); // Clear old risk data
  }, [zoneLevel]);

  // Load risk data for zones (bulk), then apply per-zone overrides
  useEffect(() => {
    if (!zoneGeoJson?.features) return;
    const endpoint = zoneLevel === "counties"
      ? `/research/risk-by-county`
      : `/research/risk-by-zone/${zoneLevel}`;
    apiFetch(endpoint)
      .then((r) => r.json())
      .then(async (data) => {
        const zones = { ...(data?.counties || data?.zones || {}) };
        // Apply per-zone overrides
        const overrideEntries = Object.entries(scoredOverrides);
        if (useOverrides && overrideEntries.length > 0) {
          const results = await Promise.all(
            overrideEntries.map(async ([name, ov]) => {
              const lat = zoneLat(name);
              if (lat == null) return null;
              try {
                const r = await apiFetch("/research/what-if", {
                  method: "POST",
                  body: JSON.stringify({ lat, inputs: ov }),
                });
                if (r.ok) {
                  const resp = await r.json();
                  return { name, ...resp };
                }
              } catch {}
              return null;
            })
          );
          for (const r of results) {
            // Preserve the zone's live `features` block so Reset can snap the
            // sliders back to live values even while an override is applied.
            if (r) zones[r.name] = { ...zones[r.name], risk_score: r.risk_score, label: r.label,
                                     probability: r.probability, percentile: r.percentile };
          }
        }
        setZoneRiskData(zones);
        // Keep the selected-zone card in sync with the latest risk (so sliders
        // update the badge + percentage live alongside the map color).
        if (selectedZone && zones[selectedZone]) {
          setSelectedZoneRisk({ risk_score: zones[selectedZone].risk_score, label: zones[selectedZone].label });
        }
      })
      .catch((e) => console.warn("Risk data load failed:", e));
  }, [zoneGeoJson, zoneLevel, useOverrides, scoredOverrides]);

  // Which zones the user has explicitly "Saved for 24 hours" (server-side).
  // Maps zone name -> { id, expiresAt } so we can show the saved state and
  // delete the saved row on reset. Slider edits stay transient until saved.
  // savedZones = the CURRENT zone-type's saved overrides (keyed by zone name) —
  // used for the per-zone "Saved ✓" UI + reset. savedByType / savedTotal track
  // the saved count across ALL 4 zone types (the cap is a shared total of 20).
  const [savedZones, setSavedZones] = useState<Record<string, { id: number; expiresAt: string }>>({});
  const [savedByType, setSavedByType] = useState<Record<string, number>>({ county: 0, zip: 0, neighborhood: 0, tract: 0 });
  const [savingZone, setSavingZone] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const MAX_SAVED_ZONES = 20;  // TOTAL across all 4 zone types; keep in sync with backend MAX_SAVED_OVERRIDES
  const savedTotal = Object.values(savedByType).reduce((a, b) => a + b, 0);

  // Hydrate saved overrides for the current scope from the server. These are
  // per-user and live 24h server-side, so a researcher's saved slider values
  // survive leaving and returning to the page (and reset to live after expiry).
  // Recompute saved counts across ALL 4 types (savedByType/savedTotal) + the
  // current type's savedZones, WITHOUT touching zoneOverrides (so in-session,
  // unsaved slider work isn't clobbered). Called after every save/reset.
  const refreshSavedState = async () => {
    const scope = ZONE_SCOPE[zoneLevel];
    try {
      const rows = await apiFetch(`/overrides`).then((r) => (r.ok ? r.json() : []));
      if (!Array.isArray(rows)) return;
      const byType: Record<string, number> = { county: 0, zip: 0, neighborhood: 0, tract: 0 };
      const saved: Record<string, { id: number; expiresAt: string }> = {};
      for (const o of rows) {
        byType[o.scope] = (byType[o.scope] || 0) + 1;
        if (o.scope === scope) saved[o.zone_name || o.zone_id] = { id: o.id, expiresAt: o.expires_at };
      }
      setSavedByType(byType);
      setSavedZones(saved);
    } catch { /* ignore */ }
  };

  useEffect(() => {
    const scope = ZONE_SCOPE[zoneLevel];
    if (!scope) return;
    let cancelled = false;
    apiFetch(`/overrides`)  // ALL types — the 20-cap is a shared total
      .then((r) => (r.ok ? r.json() : []))
      .then((rows: any[]) => {
        if (cancelled || !Array.isArray(rows)) return;
        const map: Record<string, any> = {};
        const saved: Record<string, { id: number; expiresAt: string }> = {};
        const byType: Record<string, number> = { county: 0, zip: 0, neighborhood: 0, tract: 0 };
        for (const o of rows) {
          byType[o.scope] = (byType[o.scope] || 0) + 1;
          if (o.scope !== scope) continue;  // only hydrate the current type's sliders
          const key = o.zone_name || o.zone_id;
          // New saves carry every model input; older saves only the six legacy ones.
          map[key] = o.inputs && typeof o.inputs === "object"
            ? o.inputs
            : { evi: o.evi, air_temp_encoded: o.air_temp_encoded, wind: o.wind,
                elevation: o.elevation, kbdi: o.kbdi, humidity: o.humidity };
          saved[key] = { id: o.id, expiresAt: o.expires_at };
        }
        setZoneOverrides(map);
        setSavedZones(saved);
        setSavedByType(byType);
        if (rows.length > 0) setUseOverrides(true);
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [zoneLevel]);

  const zoneNameKey = zoneLevel === "counties" ? "name" : zoneLevel === "zip-codes" ? "zip" : zoneLevel === "census-tracts" ? "tract" : "zone";

  // The live (non-overridden) value of every model input for a zone: the risk payload's base
  // `features` plus its v3.x `inputs` (together, all inputs the live model reads).
  const liveInputs = (name: string): Record<string, number | undefined> => {
    const z = (zoneRiskData as any)?.[name] || {};
    const all = { ...(z.features || {}), ...(z.inputs || {}) };
    const out: Record<string, number | undefined> = {};
    for (const m of whatIfMeta) out[m.key] = typeof all[m.key] === "number" ? all[m.key] : undefined;
    return out;
  };

  // A zone's representative latitude (bounding-box centre): the live model's region and
  // base rate depend on it.
  const zoneLat = (name: string): number | null => {
    const f = zoneGeoJson?.features?.find((x: any) => x?.properties?.[zoneNameKey] === name);
    if (!f?.geometry?.coordinates) return null;
    let lo = Infinity, hi = -Infinity;
    const walk = (c: any) => { if (typeof c[0] === "number") { lo = Math.min(lo, c[1]); hi = Math.max(hi, c[1]); } else c.forEach(walk); };
    walk(f.geometry.coordinates);
    return Number.isFinite(lo) ? (lo + hi) / 2 : null;
  };

  // Set every slider to a zone's live values (any of the 4 zone types).
  const applyLiveFeatures = (name: string) => setInputs(liveInputs(name));

  // Explicitly persist the selected zone's current slider values for 24h.
  // Triggered by the "Save for 24 hours" button — NOT on every slider move, so
  // researchers can freely experiment without writing to the server.
  const saveOverrideFor24h = async (name: string) => {
    const scope = ZONE_SCOPE[zoneLevel];
    if (!scope) return;
    setSavingZone(name);
    setSaveError(null);
    const values = Object.fromEntries(Object.entries({ ...liveInputs(name), ...(zoneOverrides[name] || {}) })
      .filter(([, v]) => typeof v === "number"));
    try {
      const r = await apiFetch("/overrides", {
        method: "POST",
        // features: the zone's live legacy values, stored for inputs the live model no longer takes as sliders
        body: JSON.stringify({ scope, zone_id: name, zone_name: name, lat: zoneLat(name), inputs: values,
                               features: (zoneRiskData as any)?.[name]?.features || {} }),
      });
      if (r.ok) {
        const o = await r.json();
        setSavedZones((prev) => ({ ...prev, [name]: { id: o.id, expiresAt: o.expires_at } }));
        await refreshSavedState();  // keep the all-types total accurate
      } else {
        const body = await r.json().catch(() => ({}));
        setSaveError(body.error || `Save failed (HTTP ${r.status})`);
      }
    } catch (e) {
      setSaveError("Save failed — check your connection.");
      console.warn("override save failed:", e);
    } finally {
      setSavingZone(null);
    }
  };

  // Reset ONE zone: drop its transient override, delete any saved 24h row, and
  // (if it's the selected zone) snap the sliders back to its live values.
  const resetZoneOverride = async (name: string) => {
    setZoneOverrides((prev) => { const next = { ...prev }; delete next[name]; return next; });
    if (name === selectedZone) applyLiveFeatures(name);
    const saved = savedZones[name];
    if (saved) {
      setSavedZones((prev) => { const next = { ...prev }; delete next[name]; return next; });
      try { await apiFetch(`/overrides/${saved.id}`, { method: "DELETE" }); }
      catch (e) { console.warn("override delete failed:", e); }
      await refreshSavedState();  // keep the all-types total accurate
    }
  };

  // Reset ALL zones in the current view: clear every transient override + saved
  // row for this scope, and snap the selected zone's sliders back to live.
  const resetAllZones = async () => {
    const hadSaved = Object.keys(savedZones).length > 0;
    setZoneOverrides({});
    setSavedZones({});
    if (selectedZone) applyLiveFeatures(selectedZone);
    if (hadSaved) {
      const scope = ZONE_SCOPE[zoneLevel];
      try { await apiFetch(`/overrides${scope ? `?scope=${scope}` : ""}`, { method: "DELETE" }); }
      catch (e) { console.warn("reset-all failed:", e); }
      await refreshSavedState();  // keep the all-types total accurate
    }
  };

  const updateZoneOverride = (field: string, val: number) => {
    if (!selectedZone || !useOverrides) return;
    const base = zoneOverrides[selectedZone] || (Object.fromEntries(
      Object.entries(liveInputs(selectedZone)).filter(([, v]) => typeof v === "number")) as Record<string, number>);
    const next = { ...base, [field]: val };
    setZoneOverrides((prev) => ({ ...prev, [selectedZone]: next }));
    setInputs((prev) => ({ ...prev, [field]: val }));
  };

  // Reset some inputs of the selected zone to their live values (a group's reset link).
  const resetKeys = (keys: string[]) => {
    if (!selectedZone) return;
    const live = liveInputs(selectedZone);
    setInputs((prev) => { const n = { ...prev }; keys.forEach((k) => { n[k] = live[k]; }); return n; });
    setZoneOverrides((prev) => {
      const cur = { ...(prev[selectedZone] || {}) };
      keys.forEach((k) => { if (typeof live[k] === "number") cur[k] = live[k] as number; else delete cur[k]; });
      return { ...prev, [selectedZone]: cur };
    });
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div>
        <h1 className="text-3xl font-bold mb-2">Research Map</h1>
        <p className="text-muted-foreground">
          <span className={savedTotal >= MAX_SAVED_ZONES ? "text-red-600" : undefined} style={{ fontWeight: 600 }}>
            {savedTotal}/{MAX_SAVED_ZONES} zones saved
          </span>
          {": "}
          Counties {savedByType.county || 0} · ZIP {savedByType.zip || 0} · Neighborhoods {savedByType.neighborhood || 0} · Census Tracts {savedByType.tract || 0}
          {loading && <span style={{ marginLeft: 8 }}>· Loading fire data…</span>}
        </p>
      </div>

      {/* Full-width Map */}
      <div className="w-full rounded-lg overflow-hidden border relative" style={narrow ? undefined : { height: "max(500px, calc(100dvh - 220px))" }}>
            <Map
              style={{ width: "100%", height: narrow ? 420 : "100%" }}
              defaultCenter={{ lat: 36.7783, lng: -119.4179 }}
              defaultZoom={6}
              // greedy on a phone traps one-finger page scroll inside the map; cooperative pans with two fingers
              gestureHandling={narrow ? "cooperative" : "greedy"}
              mapTypeId="terrain"
            >
              <UnifiedResearchOverlay
                features={features}
                shelters={shelters}
                showShelters={showShelters}
                onShelterClick={setSelectedShelter}
                zoneGeoJson={showZones ? zoneGeoJson : null}
                zoneRiskData={zoneRiskData}
                zoneNameKey={zoneNameKey}
                onZoneClick={(name, risk) => {
                  setSelectedPerimeter(null); // picking a zone dismisses the selected fire
                  setSelectedZone(name);
                  setSelectedZoneRisk(risk);
                  setUseOverrides(true);
                  const ov = zoneOverrides[name];
                  if (ov) {
                    setInputs({ ...liveInputs(name), ...ov });
                  } else {
                    // No override yet — seed the sliders with this zone's live
                    // values so they reflect the zone you're actually on.
                    applyLiveFeatures(name);
                  }
                }}
                nifcPerimeters={nifcPerimeters}
                showPerimeters={showPerimeters}
                onPerimeterClick={(props) => {
                  // picking a fire dismisses the selected zone (mixed view)
                  setSelectedZone(null);
                  setSelectedZoneRisk(null);
                  setSelectedPerimeter(props);
                }}
              />
            </Map>

            {/* Floating legend — only shown when shelters are on (otherwise the
                research page is fire-research focused and the evac legend would
                be noise). Same component the Shelters & Evac page renders. */}

            {/* Shelter info now lives in the left sidebar (Selected shelter
                block) only — the floating popup was redundant per Ido. Keep
                the CenteredInfoCard tag intact but always closed so we don't
                rip it out and risk a typo on a future re-enable. */}
            <CenteredInfoCard
              open={false}
              onClose={() => setSelectedShelter(null)}
              accent="bg-emerald-600"
              title={selectedShelter?.shelter_name || 'Shelter'}
              subtitle={selectedShelter?.facility_type}
            >
              {selectedShelter && (() => {
                const s = selectedShelter;
                const fields: Array<[string, string | number | undefined | null]> = [
                  ['Status', s.shelter_status_code],
                  ['Address', s.address_1],
                  ['City / ZIP', s.city ? `${s.city}, ${s.state || 'CA'} ${s.zip || ''}` : null],
                  ['County', s.county_parish],
                  ['Facility type', s.facility_type],
                  ['Facility usage', s.facility_usage_code],
                  ['Evac capacity', s.evacuation_capacity ? `${s.evacuation_capacity} people` : null],
                  ['Post-impact capacity', s.post_impact_capacity ? `${s.post_impact_capacity} people` : null],
                  ['Wheelchair accessible', s.wheelchair_accessible === 'YES' ? 'Yes' : null],
                  ['Generator on-site', s.generator_onsite === 'YES' ? 'Yes' : null],
                  ['Shelter ID', s.shelter_id ? String(s.shelter_id) : null],
                  ['Coordinates', s.latitude != null && s.longitude != null ? `${Number(s.latitude).toFixed(4)}, ${Number(s.longitude).toFixed(4)}` : null],
                ];
                return (
                  <div className="space-y-3">
                    <dl className="grid grid-cols-3 gap-x-3 gap-y-2 text-xs">
                      {fields.filter(([, v]) => v !== null && v !== undefined && v !== '').map(([k, v]) => (
                        <div key={k} className="contents">
                          <dt className="col-span-1 text-zinc-500">{k}</dt>
                          <dd className="col-span-2 text-zinc-800 break-words">{v}</dd>
                        </div>
                      ))}
                    </dl>
                    {s.latitude != null && s.longitude != null && (
                      <div className="pt-2 border-t border-zinc-100">
                        <a
                          href={`https://www.google.com/maps/dir/?api=1&destination=${s.latitude},${s.longitude}`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center justify-center rounded-md bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold px-3 py-2"
                        >
                          Open in Google Maps
                        </a>
                      </div>
                    )}
                  </div>
                );
              })()}
            </CenteredInfoCard>

            {/* Always-on left in-map control navbar.
                Outer container clips so no child can visually escape the
                card (slider rails / popover values were rendering over the
                map outside the navbar). Inner div is the scroll surface. */}
            <div
              className={narrow ? "bg-white border-t" : "bg-white/95 backdrop-blur-sm rounded-xl shadow-lg border overflow-hidden flex flex-col"}
              style={narrow ? undefined : {
                position: 'absolute',
                top: 12,
                left: 12,
                bottom: 12,
                width: 300,
                zIndex: 40, // below the top nav (z-100) so it doesn't cover Dashboard/News/etc links
                pointerEvents: 'auto',
              }}
            >
              <div className={narrow ? "p-4 space-y-4 text-sm" : "p-4 space-y-4 text-sm overflow-y-auto flex-1"} style={narrow ? undefined : { minHeight: 0 }}>
                {/* Researcher-only shelter overlay toggle. Default OFF.
                    Literal red/green switch — absolute thumb in fixed-width
                    track so the layout doesn't shift between states. */}
                <div className="rounded-md border-2 px-3 py-3 flex items-center justify-between gap-3 transition-colors" style={{
                  borderColor: showShelters ? '#10b981' : '#fca5a5', backgroundColor: showShelters ? '#ecfdf5' : '#fef2f2',
                }}>
                  <div style={{ minWidth: 0 }}>
                    <div className="text-sm" style={{ fontWeight: 600, color: '#18181b' }}>Shelter overlay</div>
                    <div style={{ ...SMALL, color: '#52525b', marginTop: 2 }}>
                      {!showShelters
                        ? 'Show California shelters on the map (FEMA and Red Cross, live)'
                        : sheltersFailed
                          ? 'Shelter data is unavailable right now'
                          : shelters.length ? `Showing ${shelters.length.toLocaleString()} shelters across CA` : 'Loading shelters…'}
                    </div>
                  </div>
                  {/* Using <div role="switch"> instead of <button> so browser
                      button defaults can't repaint the background white.
                      backgroundColor (not shorthand 'background') so no other
                      CSS shorthand override sneaks in. */}
                  <div
                    role="switch"
                    tabIndex={0}
                    aria-checked={showShelters}
                    aria-label="Shelter overlay"
                    onClick={() => setShowShelters(v => !v)}
                    onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setShowShelters(v => !v); } }}
                    style={{
                      backgroundColor: showShelters ? '#16a34a' : '#ef4444',
                      width: 68, height: 28,
                    }}
                    className="relative shrink-0 rounded-full cursor-pointer select-none border-2 border-white"
                  >
                    <span
                      aria-hidden="true"
                      className="absolute top-1/2 -translate-y-1/2 font-bold text-white pointer-events-none"
                      style={{ fontSize: 10, left: showShelters ? 10 : 'auto', right: showShelters ? 'auto' : 8 }}
                    >
                      {showShelters ? 'ON' : 'OFF'}
                    </span>
                    <span
                      aria-hidden="true"
                      style={{
                        position: 'absolute',
                        top: 2, left: 2,
                        width: 18, height: 18,
                        background: 'white',
                        borderRadius: '50%',
                        boxShadow: '0 1px 2px rgba(0,0,0,0.2)',
                        transform: showShelters ? 'translateX(40px)' : 'translateX(0)',
                        transition: 'transform 0.15s',
                      }}
                    />
                  </div>
                </div>

                <div>
                  <div id="research-map-view" className="text-muted-foreground" style={{ ...SECTION, marginBottom: 6 }}>Map view</div>
                  <div className="grid gap-1 p-1 bg-muted rounded-md" style={{ gridTemplateColumns: "repeat(3, minmax(0, 1fr))" }} role="group" aria-labelledby="research-map-view">
                    {(["fires", "zones", "mixed"] as const).map((opt) => (
                      <button
                        key={opt}
                        type="button"
                        onClick={() => {
                          setActiveLayer(opt);
                          // Every view switch starts with a clean sidebar
                          setSelectedPerimeter(null);
                          setSelectedZone(null);
                          setSelectedZoneRisk(null);
                        }}
                        aria-pressed={activeLayer === opt}
                        className={`text-xs rounded ${activeLayer === opt ? "bg-white shadow-sm" : ""}`}
                        style={{ minHeight: TAP, fontWeight: activeLayer === opt ? 600 : 400, color: activeLayer === opt ? '#18181b' : '#52525b' }}
                      >
                        {opt === "fires" ? "Fire" : opt === "zones" ? "Risk zone" : "Mixed"}
                      </button>
                    ))}
                  </div>
                </div>

                {activeLayer !== "zones" && selectedPerimeter && (
                  <div className="border-t" style={{ paddingTop: 12 }}>
                    <div className="text-muted-foreground" style={{ ...SECTION, marginBottom: 8 }}>Selected fire</div>
                    <div className="flex items-center gap-2 mb-2">
                      <Fire className="h-4 w-4 text-red-500 shrink-0" />
                      <div className="font-bold text-sm">
                        {selectedPerimeter.poly_IncidentName || "Unknown Fire"}
                      </div>
                    </div>
                    <div className="space-y-1 text-xs text-muted-foreground">
                      {selectedPerimeter.poly_GISAcres != null && (
                        <div>Acres: <span className="font-medium text-foreground">{Number(selectedPerimeter.poly_GISAcres).toLocaleString(undefined, { maximumFractionDigits: 2 })}</span></div>
                      )}
                      {(() => {
                        const raw = selectedPerimeter.attr_PercentContained;
                        const pct = raw == null ? null : Number(raw);
                        const label = pct == null
                          ? 'Unknown (treated as 0–24%)'
                          : pct >= 100 ? `${pct}% (100%)`
                          : pct >= 50 ? `${pct}% (50–99%)`
                          : pct >= 25 ? `${pct}% (25–49%)`
                          : `${pct}% (0–24%)`;
                        const color = pct == null ? '#dc2626'
                          : pct >= 100 ? '#ffffff'
                          : pct >= 50 ? '#facc15'
                          : pct >= 25 ? '#f97316'
                          : '#dc2626';
                        return (
                          <div className="flex items-center gap-1.5">
                            <span style={{ width: 10, height: 10, borderRadius: 2, background: color, border: '1px solid #d1d5db', display: 'inline-block' }} />
                            <span>Contained: <span className="font-medium text-foreground">{label}</span></span>
                          </div>
                        );
                      })()}
                      {selectedPerimeter.poly_FeatureCategory && (
                        <div>Type: <span className="font-medium text-foreground">{selectedPerimeter.poly_FeatureCategory}</span></div>
                      )}
                      {selectedPerimeter.attr_FireDiscoveryDateTime && (
                        <div>Discovered: <span className="font-medium text-foreground">{pacific(new Date(Number(selectedPerimeter.attr_FireDiscoveryDateTime)))}</span></div>
                      )}
                      <div style={{ paddingTop: 4 }}>Source: <a href="https://data-nifc.opendata.arcgis.com/" target="_blank" rel="noopener noreferrer" style={{ textDecoration: "underline" }}>NIFC WFIGS</a></div>
                    </div>
                  </div>
                )}

                {/* Selected shelter — same sidebar pattern as Selected fire,
                    populated when a shelter pin is clicked. */}
                {showShelters && selectedShelter && (
                  <div className="border-t" style={{ paddingTop: 12 }}>
                    <div className="flex items-center justify-between mb-2">
                      <div className="text-muted-foreground" style={SECTION}>Selected shelter</div>
                      <button type="button" onClick={() => setSelectedShelter(null)} className="text-xs text-muted-foreground px-2" style={{ minHeight: TAP }}>Clear</button>
                    </div>
                    <div className="font-bold text-sm" style={{ marginBottom: 6 }}>{selectedShelter.shelter_name || 'Shelter'}</div>
                    <div className="space-y-1 text-xs text-muted-foreground">
                      {selectedShelter.shelter_status_code && (
                        <div>Status: <span className="font-medium" style={{ color: String(selectedShelter.shelter_status_code).toUpperCase() === 'OPEN' ? '#047857' : '#3f3f46' }}>{selectedShelter.shelter_status_code}</span></div>
                      )}
                      {selectedShelter.address_1 && <div>Address: <span className="font-medium text-foreground">{selectedShelter.address_1}</span></div>}
                      {selectedShelter.city && <div>City / ZIP: <span className="font-medium text-foreground">{selectedShelter.city}, {selectedShelter.state || 'CA'} {selectedShelter.zip || ''}</span></div>}
                      {selectedShelter.county_parish && <div>County: <span className="font-medium text-foreground">{selectedShelter.county_parish}</span></div>}
                      {selectedShelter.facility_type && <div>Facility: <span className="font-medium text-foreground">{selectedShelter.facility_type}</span></div>}
                      {selectedShelter.facility_usage_code && <div>Usage: <span className="font-medium text-foreground">{selectedShelter.facility_usage_code}</span></div>}
                      {selectedShelter.evacuation_capacity ? <div>Evac capacity: <span className="font-medium text-foreground">{selectedShelter.evacuation_capacity} people</span></div> : null}
                      {selectedShelter.post_impact_capacity ? <div>Post-impact capacity: <span className="font-medium text-foreground">{selectedShelter.post_impact_capacity} people</span></div> : null}
                      {selectedShelter.wheelchair_accessible === 'YES' && <div className="flex items-center gap-1" style={{ color: '#047857' }}><Wheelchair size={14} aria-hidden="true" /> Wheelchair accessible</div>}
                      {selectedShelter.generator_onsite === 'YES' && <div className="flex items-center gap-1" style={{ color: '#047857' }}><Lightning size={14} aria-hidden="true" /> Generator on-site</div>}
                      {selectedShelter.latitude != null && selectedShelter.longitude != null && (
                        <div style={{ paddingTop: 4 }}>
                          <a
                            href={`https://www.google.com/maps/dir/?api=1&destination=${selectedShelter.latitude},${selectedShelter.longitude}`}
                            target="_blank" rel="noopener noreferrer"
                            className="text-xs text-blue-600" style={{ textDecoration: "underline" }}
                          >Open in Google Maps</a>
                        </div>
                      )}
                      <div style={{ paddingTop: 4 }}>Source: {selectedShelter.source === 'red_cross' ? 'American Red Cross open shelters' : 'FEMA National Shelter System'}</div>
                    </div>
                  </div>
                )}

                {activeLayer !== "fires" && (
                  <>
                    <div>
                      <label htmlFor="research-zone-level" className="block text-muted-foreground" style={{ ...SECTION, marginBottom: 6 }}>Zone level</label>
                      <select
                        id="research-zone-level"
                        value={zoneLevel}
                        onChange={(e) => { setZoneLevel(e.target.value as any); setSelectedZone(null); setSelectedZoneRisk(null); }}
                        className="text-xs border rounded px-2 w-full bg-background"
                        style={{ minHeight: TAP }}
                      >
                        <option value="counties">Counties (58)</option>
                        <option value="zip-codes">ZIP Codes (1,769)</option>
                        <option value="neighborhoods">Cities &amp; neighborhoods (2,834)</option>
                        <option value="census-tracts">Census Tracts (8,041)</option>
                      </select>
                    </div>

                    {selectedZone && selectedZoneRisk && (
                      <div className="border-t" style={{ paddingTop: 12 }}>
                        <div className="flex items-center justify-between mb-2">
                          <div className="text-muted-foreground" style={SECTION}>Selected zone</div>
                          <button
                            type="button"
                            onClick={() => { setSelectedZone(null); setSelectedZoneRisk(null); }}
                            aria-label={`Deselect ${selectedZone}`}
                            className="text-muted-foreground text-lg leading-none"
                            style={{ minWidth: TAP, minHeight: TAP }}
                          ><X size={18} aria-hidden="true" /></button>
                        </div>
                        <div className="flex items-center gap-2 mb-1">
                          <div
                            className="w-3 h-3 rounded-full shrink-0"
                            style={{
                              backgroundColor: tierForScore(selectedZoneRisk.risk_score).hex,
                            }}
                          />
                          <div className="font-bold text-sm">{selectedZone}</div>
                        </div>
                        <div className="text-xs" style={{ fontWeight: 600 }}>
                          {Math.round(selectedZoneRisk.risk_score * 100)}% risk score
                          <span className="text-muted-foreground" style={{ fontWeight: 400, marginLeft: 4 }}>({selectedZoneRisk.label})</span>
                        </div>
                        {(zoneRiskData as any)?.[selectedZone]?.model && (zoneRiskData as any)[selectedZone].model !== "v3.4" && (
                          <div className="mt-3">
                            <div className="text-muted-foreground" style={{ ...SECTION, marginBottom: 4 }}>Live forecast (without your changes)</div>
                            <ZoneV35Details zone={(zoneRiskData as any)[selectedZone]} includeBase />
                          </div>
                        )}
                      </div>
                    )}

                    <div className="border-t space-y-2" style={{ paddingTop: 12 }}>
                      <div className="flex items-center justify-between">
                        <div className="text-muted-foreground" style={SECTION}>What-if model inputs</div>
                        {useOverrides
                          ? <Badge className="bg-red-100 border-red-200" style={{ color: "#b91c1c" }}>What-if</Badge>
                          : <Badge variant="outline">Live</Badge>}
                      </div>
                      <label className="flex items-center gap-2 text-xs cursor-pointer" style={{ minHeight: TAP }}>
                        <input type="checkbox" checked={useOverrides} onChange={(e) => setUseOverrides(e.target.checked)} style={{ accentColor: '#dc2626', width: 16, height: 16 }} />
                        Edit inputs (what-if mode)
                      </label>
                      {!selectedZone && (
                        <p className="text-muted-foreground" style={SMALL}>
                          {narrow ? "Tap a zone on the map above" : "Click a zone on the map"} to load its live inputs, then move a slider to see how its risk changes.
                        </p>
                      )}
                    </div>

                    {!selectedZone ? null : whatIfMeta.length > 0 ? (
                      <WhatIfSliders
                        inputs={whatIfMeta}
                        values={inputs}
                        live={selectedZone ? liveInputs(selectedZone) : {}}
                        disabled={!useOverrides || !selectedZone}
                        onChange={(k, v) => updateZoneOverride(k, v)}
                        onResetKeys={resetKeys}
                      />
                    ) : whatIfFailed ? (
                      <p role="alert" style={{ ...SMALL, color: '#b91c1c' }}>Couldn't load the model's inputs. Reload the page to try again.</p>
                    ) : (
                      <p className="text-muted-foreground" style={SMALL}>Loading the model's inputs…</p>
                    )}
                    {selectedZone && <p className="text-muted-foreground" style={{ fontSize: 12, lineHeight: 1.35 }}>
                      These are every input the live model uses. Moving one re-scores this zone with the live model; the map recolors to match.
                    </p>}

                    {useOverrides && selectedZone && (() => {
                      // The 20-cap is a TOTAL across all 4 zone types.
                      const atCap = savedTotal >= MAX_SAVED_ZONES && !savedZones[selectedZone];
                      return (
                      <div className="space-y-2">
                        <div className="flex items-center justify-between text-muted-foreground" style={SMALL}>
                          <span>Saved zones (all types)</span>
                          <span className={savedTotal >= MAX_SAVED_ZONES ? "text-red-600" : undefined} style={{ fontVariantNumeric: 'tabular-nums', fontWeight: savedTotal >= MAX_SAVED_ZONES ? 600 : 400 }}>{savedTotal}/{MAX_SAVED_ZONES}</span>
                        </div>
                        <button
                          onClick={() => saveOverrideFor24h(selectedZone!)}
                          disabled={savingZone === selectedZone || atCap}
                          type="button"
                          className="w-full text-xs font-medium rounded-md bg-red-600 text-white disabled:opacity-50"
                          style={{ minHeight: TAP }}
                          title={atCap ? `Limit of ${MAX_SAVED_ZONES} saved zones reached. Reset one to free a slot.` : undefined}
                        >
                          {savingZone === selectedZone
                            ? "Saving…"
                            : atCap
                              ? `Limit reached (${MAX_SAVED_ZONES})`
                              : savedZones[selectedZone]
                                ? <span className="inline-flex items-center gap-1"><Check size={14} aria-hidden="true" /> Saved · Save again to restart 24 h</span>
                                : "Save for 24 hours"}
                        </button>
                        {saveError && (
                          <p role="alert" className="text-center text-red-600" style={SMALL}>{saveError}</p>
                        )}
                        {savedZones[selectedZone] && (
                          <p className="text-center text-muted-foreground" style={SMALL}>
                            Kept for this account until {pacific(new Date(savedZones[selectedZone].expiresAt))}, then returns to live data.
                          </p>
                        )}
                        <div className="grid grid-cols-2 gap-2">
                          <button
                            onClick={() => resetZoneOverride(selectedZone!)}
                            disabled={!zoneOverrides[selectedZone] && !savedZones[selectedZone]}
                            type="button"
                            className="text-xs font-medium border border-red-200 rounded-md disabled:opacity-50"
                            style={{ minHeight: TAP, color: '#b91c1c' }}
                            title={`Reset ${selectedZone} sliders to its live values and clear any saved override`}
                          >
                            Reset this zone
                          </button>
                          <button
                            onClick={() => resetAllZones()}
                            disabled={Object.keys(zoneOverrides).length === 0 && Object.keys(savedZones).length === 0}
                            type="button"
                            className="text-xs font-medium border rounded-md disabled:opacity-50"
                            style={{ minHeight: TAP, color: '#991b1b', borderColor: '#fca5a5' }}
                            title="Clear every override in this view and reset sliders to live data"
                          >
                            Reset all zones
                          </button>
                        </div>
                      </div>
                      );
                    })()}
                  </>
                )}
              </div>
            </div>
          </div>

      {/* Identical map legend block as the Shelters & Evac page.
          showCluster=false because research uses individual pins, not the
          clustered IconLayer; showHowTo=false because researchers don't
          need the "click blue clusters" guidance. */}
      <MapLegend showHowTo={false} showCluster={false} />

      {/* Override-save policy note (researcher tool) */}
      <p className="text-muted-foreground" style={SMALL}>
        <span style={{ fontWeight: 600 }}>Saved what-if values:</span> you can save up to <span style={{ fontWeight: 600 }}>20 zones total</span>
        {" "}across all 4 zone types combined (Counties, ZIP Codes, Neighborhoods, Census Tracts). Each saved zone keeps your
        slider values for <span style={{ fontWeight: 600 }}>24 hours</span>, then automatically resets to live data and frees its
        slot. Reset a zone any time to free a slot sooner.
      </p>

    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Main export — switches between views based on role                 */
/* ------------------------------------------------------------------ */
export function ResearchPage({ userRole, isGuest, onLoginRequired }: ResearchPageProps) {
  if (userRole === "Researcher" || userRole === "Admin") {
    return <ResearchMapView />;
  }
  return <RequestAccessView isGuest={isGuest} onLoginRequired={onLoginRequired} />;
}
