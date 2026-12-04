import { useState, useEffect, useRef } from "react";
import { MapPin, Phone, Warning, Car, Clock, CheckCircle, Fire, HouseLine, Path, ClipboardText, Siren, Flag, type Icon } from "@phosphor-icons/react";
import { shelterPinSvg } from "../lib/shelter-pin-icons";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { Button } from "./ui/button";
import { Badge } from "./ui/badge";
import { Alert, AlertDescription } from "./ui/alert";
import { Map, Marker, useMap } from '@vis.gl/react-google-maps';
import { GoogleMapsOverlay } from '@deck.gl/google-maps';
import { IconLayer, GeoJsonLayer, ScatterplotLayer } from '@deck.gl/layers';
import { useFeed, redFlagLayer, type Feed } from './ops-feeds';
import { CenteredInfoCard } from './centered-info-card';
import { ShelterEvacLegend, SHELTER_EVAC_COLORS } from './shelter-evac-legend';
import { MapLegend } from './map-legend';

// Defensive CA bounding box — drop any shelter point upstream may have
// included with a non-CA lat/lon. Catches feed bugs without trusting the
// `state` field alone.
const CA_BBOX = { latMin: 32.5, latMax: 42.0, lonMin: -124.5, lonMax: -114.1 };
const isInCA = (lat?: number, lon?: number) =>
  typeof lat === 'number' && typeof lon === 'number'
  && lat >= CA_BBOX.latMin && lat <= CA_BBOX.latMax
  && lon >= CA_BBOX.lonMin && lon <= CA_BBOX.lonMax;
import Supercluster from 'supercluster';
import { apiFetch } from '../services/api';
import { SavedLocationsOverlay } from './GoogleRiskMap';

type EvacCounts = { orders: number; warnings: number; shelterInPlace: number };
type ShelterFeed = { count: number; asOf?: string; downSources: string[] } | 'error';

/** Pacific time, 24-hour, e.g. "Nov 30, 14:05 PT". */
const fmtPT = (v: string | number | Date) => {
  const d = new Date(v);
  if (isNaN(d.getTime())) return String(v);
  return d.toLocaleString('en-US', {
    timeZone: 'America/Los_Angeles', month: 'short', day: 'numeric', year: 'numeric',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }) + ' PT';
};

// Inline colors: the precompiled Tailwind CSS lacks most *-50/*-700 tints
// used here, so those classes rendered as nothing. Text colors are >= 4.5:1
// on their own background.
const TONE = {
  red:     { bg: '#fef2f2', border: '#fca5a5', text: '#b91c1c' },
  orange:  { bg: '#fff7ed', border: '#fdba74', text: '#c2410c' },
  purple:  { bg: '#faf5ff', border: '#d8b4fe', text: '#7e22ce' },
  emerald: { bg: '#ecfdf5', border: '#6ee7b7', text: '#047857' },
  amber:   { bg: '#fffbeb', border: '#fcd34d', text: '#92400e' },
  yellow:  { bg: '#fefce8', border: '#fde047', text: '#854d0e' },
  zinc:    { bg: '#f8fafc', border: '#cbd5e1', text: '#334155' },
  pink:    { bg: '#fdf2f8', border: '#f9a8d4', text: '#9d174d' }, // NWS Red Flag Warning hue; text 7.3:1
} as const;
type Tone = keyof typeof TONE;
const toneBox = (t: Tone): React.CSSProperties => ({ background: TONE[t].bg, borderColor: TONE[t].border });
const MUTED = '#64748b'; // slate-500, 4.76:1 on white

function useMedia(query: string) {
  const [match, setMatch] = useState(() => typeof window !== 'undefined' && window.matchMedia(query).matches);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const on = () => setMatch(mq.matches);
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, [query]);
  return match;
}
const TOUCH: React.CSSProperties = { minHeight: 44 };
const DL: React.CSSProperties = { gridTemplateColumns: 'minmax(84px, 1fr) 2fr', columnGap: 12, rowGap: 8 };
const SOURCE: React.CSSProperties = { fontSize: 11, color: MUTED, borderColor: '#f1f5f9', paddingTop: 8 };
const pill = (t: Tone): React.CSSProperties => ({ ...toneBox(t), color: TONE[t].text, fontWeight: 600, paddingLeft: 10, paddingRight: 10 });

const evacuationZones = [
  {
    id: "zone-a",
    name: "Zone A - High Risk",
    status: "mandatory",
    color: "bg-red-500",
    population: 2500,
    estimatedTime: "15 minutes",
    routes: ["Highway 101 North", "Mountain View Road"]
  },
  {
    id: "zone-b",
    name: "Zone B - Moderate Risk",
    status: "voluntary",
    color: "bg-orange-500",
    population: 4200,
    estimatedTime: "25 minutes",
    routes: ["Valley Road", "Oak Street"]
  },
  {
    id: "zone-c",
    name: "Zone C - Watch Area",
    status: "watch",
    color: "bg-yellow-500",
    population: 6800,
    estimatedTime: "30 minutes",
    routes: ["Main Street", "Pine Avenue"]
  }
];

const assemblyPoints = [
  {
    name: "Community Center",
    address: "123 Main St",
    capacity: 500,
    amenities: ["Food", "Water", "Medical"],
    distance: "2.1 miles"
  },
  {
    name: "High School Stadium",
    address: "456 Oak Ave",
    capacity: 1000,
    amenities: ["Food", "Water", "Medical", "Pet Care"],
    distance: "3.5 miles"
  },
  {
    name: "County Fairgrounds",
    address: "789 Valley Rd",
    capacity: 2000,
    amenities: ["Food", "Water", "Medical", "Pet Care", "Shelter"],
    distance: "5.8 miles"
  }
];

const safetyChecklist = {
  prepare: [
    "Create a family evacuation plan",
    "Register for local emergency alert notifications",
    "Photograph home and belongings for insurance records",
    "Clear dry vegetation within 30 feet of the home",
    "Install spark arrestors and clean roof/gutters",
    "Prepare a go-bag (medications, water, flashlight, chargers)",
    "Scan and store important documents digitally",
    "Plan evacuation meeting location outside the fire zone",
    "Plan evacuation for pets and livestock"
  ],
  fireWatch: [
    "Park vehicle facing outward in driveway",
    "Keep fuel tank at least half full",
    "Move flammable furniture away from windows",
    "Bring pets indoors and prepare carriers",
    "Charge phones and backup batteries",
    "Place go-bags near exit",
    "Monitor official fire updates"
  ],
  evacuationWarning: [
    "Wear protective clothing (long sleeves, sturdy shoes)",
    "Shut all windows and doors but leave unlocked",
    "Turn off gas at the meter if instructed",
    "Turn on exterior lights for visibility in smoke",
    "Leave sprinklers off unless directed",
    "Load family, pets, and essential items into vehicle",
    "Notify family meeting contact you are leaving"
  ],
  evacuateNow: [
    "Leave immediately — do not wait for belongings",
    "Follow designated evacuation routes only",
    "Do not drive toward smoke or flames",
    "Keep headlights on while driving",
    "Listen to emergency radio for updates",
    "Check in as safe with emergency contact"
  ]
};

// Real statewide numbers only. 211 is California's 24/7 disaster info and
// shelter referral line; 1-800-RED-CROSS is the American Red Cross.
const EMERGENCY_CONTACTS = [
  { name: 'Emergency Services', desc: 'Fire, police, medical. Call if you are in danger.', tel: '911', display: '911', urgent: true },
  { name: '211 California', desc: '24/7 disaster info: open shelters, evacuation help, local resources', tel: '211', display: '211', urgent: false },
  { name: 'American Red Cross', desc: 'Shelter and disaster assistance', tel: '+18007332767', display: '1-800-RED-CROSS', urgent: false },
];

type ChecklistLevel = keyof typeof safetyChecklist;
const CHECKLIST_LEVELS: Array<{
  key: ChecklistLevel; icon: Icon; label: string; hint: string; tone: Tone; activeBg: string; activeFg: string;
}> = [
  { key: 'prepare', icon: ClipboardText, label: 'Prepare', hint: 'Before fire season: do these once, ahead of time.', tone: 'zinc', activeBg: '#0f172a', activeFg: '#ffffff' },
  { key: 'fireWatch', icon: Warning, label: 'Fire Watch', hint: 'High fire danger or a fire nearby: get ready to leave quickly.', tone: 'yellow', activeBg: '#fbbf24', activeFg: '#422006' },
  { key: 'evacuationWarning', icon: Siren, label: 'Warning', hint: 'Evacuation warning for your zone: be ready to go; leave now if you need extra time.', tone: 'orange', activeBg: '#c2410c', activeFg: '#ffffff' },
  { key: 'evacuateNow', icon: Fire, label: 'Evacuate Now', hint: 'Evacuation order for your zone: leave immediately.', tone: 'red', activeBg: '#b91c1c', activeFg: '#ffffff' },
];

// Deck.gl overlay component with clustering
// Owner 2026-11-30: business icons are hidden on the Shelters map so a store is never mistaken for a shelter;
// everything else Google draws stays visible but is never clickable (clickableIcons=false on the Map).
const SHELTER_MAP_STYLES: google.maps.MapTypeStyle[] = [
  { featureType: 'poi.business', stylers: [{ visibility: 'off' }] },
];

function FireFacilitiesOverlay({
  smallDots = false,
  onRouteTo,
  showFires = true,
  showEvacZones = true,
  onZonesLoaded,
  fitBoundsRef,
  onSheltersLoaded,
  fitSheltersRef,
  onFiresLoaded,
  redFlag,
}: {
  smallDots?: boolean;
  onRouteTo?: (target: { lat: number; lng: number; label: string }) => void;
  showFires?: boolean;
  showEvacZones?: boolean;
  /** null = the feed request failed (count unknown, not zero). */
  onZonesLoaded?: (c: EvacCounts | null) => void;
  fitBoundsRef?: React.MutableRefObject<(() => void) | null>;
  onSheltersLoaded?: (r: ShelterFeed) => void;
  fitSheltersRef?: React.MutableRefObject<(() => void) | null>;
  onFiresLoaded?: (count: number | null) => void;
  redFlag?: Feed | null;
}) {
  const map = useMap();
  const narrow = useMedia('(max-width: 767px)');
  // Ref-based overlay (v2.7 GoogleRiskMap pattern): create the deck.gl
  // overlay ONCE on mount, then call setProps({layers}) on every state
  // change. Was useState before — that recreated the GoogleMapsOverlay on
  // every render, which tore down the canvas + caused the jumpy zoom flash
  // users were seeing.
  const overlayRef = useRef<GoogleMapsOverlay | null>(null);
  // created once per map, BEFORE the layer effect below runs (effects run in declaration order)
  useEffect(() => {
    if (!map) return;
    const o = new GoogleMapsOverlay({ layers: [] });
    o.setMap(map);
    overlayRef.current = o;
    return () => { o.setMap(null); o.finalize(); overlayRef.current = null; };
  }, [map]);
  const [tooltip, setTooltip] = useState<any>(null);
  // Callback refs so the layer onClicks in setProps keep firing even when
  // the layer instances get recreated. Without this, after the first
  // setProps round the closures pointed at stale React state setters.
  const setTooltipRef = useRef(setTooltip);
  const setZoneTooltipRef = useRef<any>(null);
  const setHoveredShelterRef = useRef<any>(null);
  useEffect(() => { setTooltipRef.current = setTooltip; }, []);
  const [zoneTooltip, setZoneTooltip] = useState<any>(null);
  useEffect(() => { setZoneTooltipRef.current = setZoneTooltip; }, []);
  // Separate state for fire-perimeter clicks so the card body can render
  // fire-specific fields (incident name, acres, % contained) instead of
  // accidentally showing evacuation-zone copy.
  const [fireTooltip, setFireTooltip] = useState<any>(null);
  const [hoveredShelter, setHoveredShelter] = useState<any>(null);
  useEffect(() => { setHoveredShelterRef.current = setHoveredShelter; }, []);
  const [facilitiesData, setFacilitiesData] = useState<any[]>([]);
  const [clusteredData, setClusteredData] = useState<any[]>([]);
  const [firePerimeters, setFirePerimeters] = useState<any>(null);
  const [evacZones, setEvacZones] = useState<any>(null);
  const [zoom, setZoom] = useState(8);

  // NIFC fire perimeters — so the evac map renders the same "avoid these areas"
  // polygons as the dashboard / risk map. Kept in the same GoogleMapsOverlay as
  // shelter icons so only ONE deck.gl canvas exists on this map.
  useEffect(() => {
    apiFetch('/fire-perimeters')
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((data) => {
        if (!Array.isArray(data?.features)) throw new Error('bad payload');
        setFirePerimeters(data); onFiresLoaded?.(data.features.length);
      })
      .catch((e) => { console.warn('NIFC perimeters fetch failed (evac):', e); onFiresLoaded?.(null); });
  }, []);

  // Statewide CA active evacuation orders/warnings (Cal OES / Genasys aggregated)
  useEffect(() => {
    let cancelled = false;
    const load = () => {
      apiFetch('/evacuation-zones')
        .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
        .then((data) => {
          if (!Array.isArray(data?.features)) throw new Error('bad payload');
          if (!cancelled) {
            setEvacZones(data);
            // The Cal OES feed mixes Orders and Warnings — count them separately
            // so the header is accurate (not "N orders" when some are warnings).
            const st = (f: any) => String((f.properties || {}).STATUS || '').toLowerCase();
            const orders = data.features.filter((f: any) => st(f).includes('order')).length;
            const warnings = data.features.filter((f: any) => st(f).includes('warning')).length;
            // "Shelter In Place" is a distinct CalOES directive (stay put, do NOT
            // evacuate) — neither an order nor a warning, so it was being dropped
            // from the banner counts entirely. Surface it as its own tally.
            const shelterInPlace = data.features.filter((f: any) => st(f).includes('shelter')).length;
            onZonesLoaded?.({ orders, warnings, shelterInPlace });
          }
        })
        .catch((e) => { console.warn('Evac zones fetch failed:', e); if (!cancelled) onZonesLoaded?.(null); });
    };
    load();
    const interval = setInterval(load, 60_000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [onZonesLoaded]);

  // Expose a "fit bounds to all active zones" handler to the parent so the
  // header button can call it. Zones are tiny (often <1 km) and centroid
  // pins keep them findable, but users still need a one-click way to dive in.
  useEffect(() => {
    if (!fitBoundsRef) return;
    if (!map || !evacZones?.features?.length) {
      fitBoundsRef.current = null;
      return;
    }
    fitBoundsRef.current = () => {
      const bounds = new google.maps.LatLngBounds();
      const visit = (c: any) => {
        if (typeof c[0] === 'number') bounds.extend({ lng: c[0], lat: c[1] });
        else c.forEach(visit);
      };
      evacZones.features.forEach((f: any) => f.geometry?.coordinates && visit(f.geometry.coordinates));
      if (!bounds.isEmpty()) {
        map.fitBounds(bounds, 80);
        // Cap zoom — fitBounds on tiny clustered polygons would otherwise
        // zoom to street level and lose context.
        const listener = google.maps.event.addListenerOnce(map, 'idle', () => {
          if ((map.getZoom() || 0) > 13) map.setZoom(13);
        });
        void listener;
      }
    };
  }, [map, evacZones, fitBoundsRef]);

  // Same pattern for shelters — fit map to all open shelter points.
  useEffect(() => {
    if (!fitSheltersRef) return;
    if (!map || facilitiesData.length === 0) {
      fitSheltersRef.current = null;
      return;
    }
    fitSheltersRef.current = () => {
      const bounds = new google.maps.LatLngBounds();
      for (const f of facilitiesData) {
        const c = f.geometry?.coordinates;
        if (c && typeof c[0] === 'number') bounds.extend({ lng: c[0], lat: c[1] });
      }
      if (!bounds.isEmpty()) {
        map.fitBounds(bounds, 80);
        const listener = google.maps.event.addListenerOnce(map, 'idle', () => {
          if ((map.getZoom() || 0) > 11) map.setZoom(11);
        });
        void listener;
      }
    };
  }, [map, facilitiesData, fitSheltersRef]);

  // Shelter facility type icons and colors based on usage code
  const getFacilityStyle = (usageCode: string, facilityType: string) => {
    // EVAC = Evacuation only, POST = Post-impact only, BOTH = Both uses
    const styles: { [key: string]: { color: [number, number, number] } } = {
      'EVAC': { color: [59, 130, 246] }, // Evacuation - Blue
      'POST': { color: [34, 197, 94] }, // Post-Impact - Green
      'BOTH': { color: [147, 51, 234] }, // Both - Purple
    };
    return styles[usageCode] || { color: [156, 163, 175] }; // Default gray
  };

  const getFacilityTypeName = (usageCode: string) => {
    const names: { [key: string]: string } = {
      'EVAC': 'Evacuation Shelter',
      'POST': 'Post-Impact Shelter',
      'BOTH': 'Evacuation & Post-Impact',
    };
    return names[usageCode] || 'Shelter';
  };

  // Load OPEN shelters, and refetch on an interval so a shelter that CLOSES
  // drops off live (parity with the evac-zone refresh) without a page reload.
  useEffect(() => {
    let cancelled = false;
    const load = () => {
      apiFetch('/shelters?state=CA')
        .then(response => { if (!response.ok) throw new Error(`HTTP ${response.status}`); return response.json(); })
        .then(data => {
          if (cancelled) return;
          // Backend contract: source_status "down" (or every source ok:false)
          // means the feed is unreachable, so an empty list is UNKNOWN, not zero.
          const sources: any[] = Array.isArray(data?.sources) ? data.sources : [];
          if (!Array.isArray(data?.features) || data.error || data.source_status === 'down'
              || (sources.length > 0 && sources.every((x) => x?.ok === false))) {
            throw new Error(data?.error || 'shelter source down');
          }
          // User-facing page shows ONLY shelters that are currently OPEN.
          // Defensive CA-bbox filter on top of the server-side state=CA filter
          // guards against any upstream feed bugs that slip a non-CA row in.
          const filtered = (data.features || []).filter((f: any) => {
            const p = f.properties || {};
            if (p.state !== 'CA') return false;
            if (String(p.shelter_status_code || '').toUpperCase() !== 'OPEN') return false;
            const coords = f.geometry?.coordinates;
            const lon = coords?.[0], lat = coords?.[1];
            return isInCA(lat, lon);
          });
          console.log('Active CA shelters:', filtered.length, '/', (data.features || []).length, 'total');
          setFacilitiesData(filtered);
          onSheltersLoaded?.({
            count: filtered.length,
            asOf: data.fetched_at || data.updated_at,
            downSources: sources.filter((x) => x?.ok === false).map((x) => String(x.label || x.name)),
          });
        })
        .catch(error => {
          console.error('Error loading shelter data:', error);
          if (!cancelled) onSheltersLoaded?.('error');
        });
    };
    load();
    const interval = setInterval(load, 300_000); // 5 min — aligns with the server-side shelter cache
    return () => { cancelled = true; clearInterval(interval); };
  }, []);

  // Close tooltip when clicking outside
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      const target = e.target as HTMLElement;
      if (!target.closest('canvas')) {
        setTooltip(null);
      }
    };

    if (tooltip) {
      // setTimeout defers listener registration by one tick so the opening
      // click doesn't immediately trigger handleClickOutside and close the tooltip
      const timer = setTimeout(() => {
        document.addEventListener('click', handleClickOutside);
      }, 0);
      return () => {
        clearTimeout(timer);
        document.removeEventListener('click', handleClickOutside);
      };
    }
  }, [tooltip]);

  // Update clusters when zoom changes
  useEffect(() => {
    if (!map) return;
    // When there are no open shelters, clear any previously-rendered pins.
    // Returning early here used to leave clusteredData stale, so shelters
    // that had since CLOSED kept showing on the map.
    if (facilitiesData.length === 0) { setClusteredData([]); return; }

    const index = new Supercluster({ radius: 60, maxZoom: 16 });
    index.load(facilitiesData.map((f: any) => ({ type: 'Feature', properties: f.properties, geometry: f.geometry })));

    const updateClusters = () => {
      const currentZoom = Math.floor(map.getZoom() || 8);
      setZoom(currentZoom);

      // If small dots mode, disable clustering - show all individual shelters
      if (smallDots) {
        setClusteredData(facilitiesData.map((f: any) => ({
          type: 'Feature',
          properties: { ...f.properties, cluster: false },
          geometry: f.geometry
        })));
        return;
      }

      // index built once per data load (below), not on every zoom step

      // Get clusters for current viewport
      const bounds = map.getBounds();
      if (bounds) {
        const ne = bounds.getNorthEast();
        const sw = bounds.getSouthWest();

        const clusters = index.getClusters(
          [sw.lng(), sw.lat(), ne.lng(), ne.lat()],
          currentZoom
        );

        setClusteredData(clusters);
      }
    };

    updateClusters();

    // Listen for zoom changes
    const listener = map.addListener('zoom_changed', updateClusters);
    const dragListener = map.addListener('dragend', updateClusters);

    return () => {
      listener.remove();
      dragListener.remove();
    };
  }, [map, facilitiesData, smallDots]);

  useEffect(() => {
    if (!map) return;
    if (
      clusteredData.length === 0 &&
      !firePerimeters?.features?.length &&
      !evacZones?.features?.length
    ) return;

    // No teardown — we update the existing overlay below via setProps.

    const colorForPct = (raw: any): [number, number, number, number] => {
      const pct = raw == null ? 0 : Number(raw);
      if (pct >= 100) return [255, 255, 255, 230];
      if (pct >= 50) return [250, 204, 21, 240];
      if (pct >= 25) return [249, 115, 22, 240];
      return [220, 38, 38, 240];
    };

    // Cal OES / Genasys status → color (RGBA). Lower opacity for fill so fire
    // perimeters and shelter icons remain readable on top.
    const colorForZoneStatus = (status: string | undefined, fill: boolean): [number, number, number, number] => {
      const s = (status || '').toLowerCase();
      if (s.includes('order'))    return fill ? [220, 38, 38, 90]  : [220, 38, 38, 230]; // red
      if (s.includes('warning'))  return fill ? [249, 115, 22, 90] : [249, 115, 22, 230]; // orange
      if (s.includes('shelter'))  return fill ? [147, 51, 234, 90] : [147, 51, 234, 230]; // purple — shelter in place
      if (s.includes('advisory')) return fill ? [250, 204, 21, 80] : [250, 204, 21, 220]; // yellow
      return fill ? [107, 114, 128, 60] : [107, 114, 128, 200];                          // grey fallback
    };

    // Compute centroids so we can render an always-visible pin for each
    // active zone — most CA evacuation orders are ~1 km wide polygons that
    // become sub-pixel at any zoom > regional. The pin keeps them findable.
    const bboxCenter = (geom: any): [number, number] | null => {
      if (!geom?.coordinates) return null;
      let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
      const visit = (c: any) => {
        if (typeof c[0] === 'number') {
          if (c[0] < minX) minX = c[0];
          if (c[0] > maxX) maxX = c[0];
          if (c[1] < minY) minY = c[1];
          if (c[1] > maxY) maxY = c[1];
        } else c.forEach(visit);
      };
      visit(geom.coordinates);
      if (!isFinite(minX)) return null;
      return [(minX + maxX) / 2, (minY + maxY) / 2];
    };

    const evacZonePoints = (showEvacZones && evacZones?.features?.length)
      ? evacZones.features
          .map((f: any) => ({ center: bboxCenter(f.geometry), props: f.properties || {} }))
          .filter((x: any) => x.center)
      : [];

    const evacZonePolygonLayer = (showEvacZones && evacZones?.features?.length)
      ? new GeoJsonLayer({
          id: 'cal-oes-evac-zones',
          data: evacZones,
          pickable: true,
          stroked: true,
          filled: true,
          lineWidthMinPixels: 1.5,
          getLineColor: (f: any) => colorForZoneStatus(f.properties?.STATUS, false),
          getFillColor: (f: any) => colorForZoneStatus(f.properties?.STATUS, true),
          getLineWidth: 2,
          updateTriggers: {
            getFillColor: [evacZones.features.length],
            getLineColor: [evacZones.features.length],
          },
          onClick: (info: any) => {
            if (info.object) {
              console.log('[evac] polygon zone click', info.object?.properties);
              setZoneTooltip({
                x: info.x,
                y: info.y,
                props: info.object.properties || {},
              });
              return true;
            }
            return false;
          },
        })
      : null;

    // Always-visible pins at zone centroids — sized in pixels, so they show up
    // at every zoom. Click opens the same tooltip as the polygon.
    const evacZoneMarkerLayer = evacZonePoints.length
      ? new ScatterplotLayer({
          id: 'cal-oes-evac-zone-markers',
          data: evacZonePoints,
          pickable: true,
          stroked: true,
          filled: true,
          radiusUnits: 'pixels',
          getPosition: (d: any) => d.center,
          getRadius: 9,
          getFillColor: (d: any) => colorForZoneStatus(d.props?.STATUS, false),
          getLineColor: [255, 255, 255, 240],
          lineWidthMinPixels: 2,
          onClick: (info: any) => {
            if (info.object) {
              console.log('[evac] centroid marker click', info.object?.props);
              setZoneTooltip({ x: info.x, y: info.y, props: info.object.props });
              return true;
            }
            return false;
          },
        })
      : null;

    const fireLayer = (showFires && firePerimeters?.features?.length)
      ? new GeoJsonLayer({
          id: 'evac-nifc-perimeters',
          data: firePerimeters,
          pickable: true,
          onClick: (info: any) => {
            if (info.object) {
              console.log('[evac] fire perimeter click', info.object?.properties);
              setFireTooltip({
                x: info.x,
                y: info.y,
                props: info.object.properties || {},
              });
              return true;
            }
            return false;
          },
          stroked: true,
          filled: true,
          lineWidthMinPixels: 3,
          getLineColor: (f: any) => colorForPct(f.properties?.attr_PercentContained),
          getFillColor: (f: any) => colorForPct(f.properties?.attr_PercentContained),
          getLineWidth: 3,
          updateTriggers: {
            getFillColor: [firePerimeters.features.length],
            getLineColor: [firePerimeters.features.length],
          },
        })
      : null;

    // Build the layer list — order matters: bottom-up
    // (zone polygons → fire perimeters → shelters → zone pins on top so they're never hidden)
    const layers = [
        ...(redFlag?.features.length ? [redFlagLayer(redFlag)] : []), // NWS Red Flag areas under everything else
        ...(evacZonePolygonLayer ? [evacZonePolygonLayer] : []),
        ...(fireLayer ? [fireLayer] : []),
        new IconLayer({
          id: 'fire-facilities-clustered',
          data: clusteredData,
          pickable: true,

          getPosition: (d: any) => d.geometry.coordinates,

          getIcon: (d: any) => {
            const isCluster = d.properties.cluster;
            const pointCount = d.properties.point_count || 1;

            if (isCluster) {
              // Cluster: keep count label, smaller in smallDots mode
              const size = smallDots ? 18 : 50;
              const radius = smallDots ? 8 : 22;
              const fontSize = smallDots ? 8 : 16;
              return {
                url: `data:image/svg+xml;utf8,${encodeURIComponent(`
                  <svg width="${size}" height="${size}" xmlns="http://www.w3.org/2000/svg">
                    <circle cx="${size/2}" cy="${size/2}" r="${radius}" fill="rgb(59, 130, 246)" stroke="white" stroke-width="${smallDots ? 1.5 : 3}"/>
                    <text x="${size/2}" y="${size/2 + fontSize/2.5}" font-size="${fontSize}" font-weight="bold" text-anchor="middle" fill="white">${pointCount}</text>
                  </svg>
                `)}`,
                width: size,
                height: size,
                anchorY: size
              };
            } else {
              const style = getFacilityStyle(d.properties.facility_usage_code, d.properties.facility_type);
              if (smallDots) {
                // Small mode: plain colored dot, no icon
                const size = 10;
                const radius = 4;
                return {
                  url: `data:image/svg+xml;utf8,${encodeURIComponent(`
                    <svg width="${size}" height="${size}" xmlns="http://www.w3.org/2000/svg">
                      <circle cx="${size/2}" cy="${size/2}" r="${radius}" fill="rgb(${style.color.join(',')})" stroke="white" stroke-width="1"/>
                    </svg>
                  `)}`,
                  width: size,
                  height: size,
                  anchorY: size
                };
              }
              // Normal mode: circle with the shelter-type Phosphor icon
              const size = 40;
              const radius = 16;
              return {
                url: `data:image/svg+xml;utf8,${encodeURIComponent(
                  shelterPinSvg(d.properties.facility_usage_code, `rgb(${style.color.join(',')})`, size, radius, 20)
                )}`,
                width: size,
                height: size,
                anchorY: size
              };
            }
          },

          getSize: (d: any) => {
            const isCluster = d.properties.cluster;
            const pointCount = d.properties.point_count || 1;
            if (isCluster) {
              if (smallDots) return Math.min(18 + (pointCount / 30), 28);
              return Math.min(50 + (pointCount / 10), 80);
            }
            return smallDots ? 10 : 40;
          },

          // Add hover handler
          onHover: (info: any) => {
            if (info.object) {
              setHoveredShelter(info.object.properties);
            } else {
              setHoveredShelter(null);
            }
          },

          onClick: (info: any) => {
            if (info.object) {
              const isCluster = info.object.properties.cluster;

              if (isCluster) {
                // Zoom into cluster
                const expansionZoom = Math.min(
                  map.getZoom()! + 2,
                  16
                );

                map.setZoom(expansionZoom);
                map.panTo({
                  lat: info.object.geometry.coordinates[1],
                  lng: info.object.geometry.coordinates[0]
                });
              } else {
                // Show tooltip for individual shelter
                const props = info.object.properties;
                const coords = info.object.geometry?.coordinates;
                console.log('[evac] shelter click', props);
                setTooltip({
                  x: info.x,
                  y: info.y,
                  content: {
                    ...props,
                    longitude: coords?.[0],
                    latitude: coords?.[1],
                  }
                });
              }
              return true;
            }
          }
        }),
        ...(evacZoneMarkerLayer ? [evacZoneMarkerLayer] : []),
      ];

    // 2026-12-01 (owner: zones/fires/icons flashed on every zoom): update the ONE overlay in place.
    // Recreating it on every zoom/drag (clusteredData changes) tore down the WebGL canvas, so every layer
    // vanished and reloaded. Clicks keep working via the callback refs above (verified live after zooming).
    overlayRef.current?.setProps({ layers });
  }, [map, clusteredData, firePerimeters, evacZones, showFires, showEvacZones, redFlag]);

  return (
    <>
      {/* Floating legend — top-right of the map, shared with Research page.
          Wrapper is pointer-events-none so map clicks pass through the empty
          space beside the legend; the legend card itself re-enables pointer
          events so users can still interact with any links inside it. */}
      {/* Hidden on phones: it covered half the map, and the full legend sits
          directly below the map anyway. */}
      {!narrow && (
        <div style={{ position: 'absolute', top: 12, right: 12, zIndex: 5, pointerEvents: 'none' }}>
          <div style={{ pointerEvents: 'auto' }}>
            <ShelterEvacLegend />
          </div>
        </div>
      )}

      {/* Fire perimeter info — fire-specific fields only. */}
      <CenteredInfoCard
        open={!!fireTooltip}
        onClose={() => setFireTooltip(null)}
        accent="bg-red-600"
        title={fireTooltip?.props?.poly_IncidentName || fireTooltip?.props?.attr_IncidentName || 'Active Fire'}
        subtitle={(() => {
          const p = fireTooltip?.props || {};
          const acres = p.poly_GISAcres != null ? `${Number(p.poly_GISAcres).toLocaleString(undefined, { maximumFractionDigits: 0 })} acres` : null;
          const cat = p.poly_FeatureCategory || p.attr_IncidentTypeCategory;
          return [acres, cat].filter(Boolean).join(' · ') || undefined;
        })()}
      >
        {fireTooltip?.props && (() => {
          const p = fireTooltip.props;
          const pct = p.attr_PercentContained == null ? null : Number(p.attr_PercentContained);
          const containedLabel =
            pct == null ? 'Containment not reported' :
            pct >= 100  ? `${pct}% contained (fully contained)` :
            `${pct}% contained`;
          const containedTone: Tone =
            pct == null || pct >= 100 ? 'zinc' : pct >= 50 ? 'yellow' : pct >= 25 ? 'orange' : 'red';
          const discovered = p.attr_FireDiscoveryDateTime ? fmtPT(Number(p.attr_FireDiscoveryDateTime)) : null;
          return (
            <div className="space-y-3">
              <span className="inline-block py-1 rounded-md text-xs border" style={pill(containedTone)}>
                {containedLabel}
              </span>
              <dl className="grid text-xs" style={DL}>
                {p.poly_GISAcres != null && (<><dt style={{ color: MUTED }}>Acres burned</dt><dd className="col-span-2">{Number(p.poly_GISAcres).toLocaleString(undefined, { maximumFractionDigits: 2 })}</dd></>)}
                {p.poly_FeatureCategory && (<><dt style={{ color: MUTED }}>Type</dt><dd className="col-span-2">{p.poly_FeatureCategory}</dd></>)}
                {p.attr_POOCounty && (<><dt style={{ color: MUTED }}>County</dt><dd className="col-span-2">{p.attr_POOCounty}</dd></>)}
                {p.attr_POOState && (<><dt style={{ color: MUTED }}>State</dt><dd className="col-span-2">{p.attr_POOState}</dd></>)}
                {discovered && (<><dt style={{ color: MUTED }}>Discovered</dt><dd className="col-span-2">{discovered}</dd></>)}
                {p.attr_FireCause && (<><dt style={{ color: MUTED }}>Cause</dt><dd className="col-span-2">{p.attr_FireCause}</dd></>)}
                {p.attr_IncidentManagementOrg && (<><dt style={{ color: MUTED }}>Managing org</dt><dd className="col-span-2">{p.attr_IncidentManagementOrg}</dd></>)}
                {p.attr_IncidentTypeCategory && (<><dt style={{ color: MUTED }}>Incident type</dt><dd className="col-span-2">{p.attr_IncidentTypeCategory}</dd></>)}
                {p.attr_UniqueFireIdentifier && (<><dt style={{ color: MUTED }}>Fire ID</dt><dd style={{ fontFamily: 'ui-monospace, monospace', fontSize: 11 }}>{p.attr_UniqueFireIdentifier}</dd></>)}
              </dl>
              <div className="border-t" style={SOURCE}>
                Source: NIFC WFIGS Interagency Perimeters (live, year-to-date active California fires).
              </div>
            </div>
          );
        })()}
      </CenteredInfoCard>

      {/* Evacuation zone info — centered card with every CalOES field we have. */}
      <CenteredInfoCard
        open={!!zoneTooltip}
        onClose={() => setZoneTooltip(null)}
        accent={
          zoneTooltip?.props?.STATUS?.toLowerCase().includes('order')   ? 'bg-red-600'    :
          zoneTooltip?.props?.STATUS?.toLowerCase().includes('warning') ? 'bg-orange-500' :
          zoneTooltip?.props?.STATUS?.toLowerCase().includes('shelter') ? 'bg-purple-600' :
          'bg-yellow-500'
        }
        title={zoneTooltip?.props?.ZONE_NAME || zoneTooltip?.props?.ZONE_ID || 'Evacuation Zone'}
        subtitle={zoneTooltip?.props?.COUNTY ? `${zoneTooltip.props.COUNTY} County` : undefined}
      >
        {zoneTooltip?.props && (() => {
          const p = zoneTooltip.props;
          const status: string = p.STATUS || '';
          const lower = status.toLowerCase();
          const statusTone: Tone =
            lower.includes('order')   ? 'red' :
            lower.includes('warning') ? 'orange' :
            lower.includes('shelter') ? 'purple' : 'yellow';
          // One plain-language line so residents know what the status asks of them.
          const meaning =
            lower.includes('order')   ? 'Leave now. Officials have ordered everyone in this zone to evacuate.' :
            lower.includes('warning') ? 'Be ready to leave. Go now if you need extra time (pets, medical needs).' :
            lower.includes('shelter') ? 'Stay indoors where you are. Do not travel into this zone.' :
            'Stay alert and follow local updates.';
          return (
            <div className="space-y-3">
              {status && (
                <span className="inline-block py-1 rounded-md text-xs border" style={pill(statusTone)}>
                  {status}
                </span>
              )}
              <p className="text-sm" style={{ color: '#0f172a' }}>{meaning}</p>
              <dl className="grid text-xs" style={DL}>
                {p.ZONE_ID && (<><dt style={{ color: MUTED }}>Zone ID</dt><dd style={{ fontFamily: 'ui-monospace, monospace', fontSize: 11 }}>{p.ZONE_ID}</dd></>)}
                {p.COUNTY && (<><dt style={{ color: MUTED }}>County</dt><dd className="col-span-2">{p.COUNTY}</dd></>)}
                {p.EVENT_TYPE && (<><dt style={{ color: MUTED }}>Event</dt><dd className="col-span-2">{p.EVENT_TYPE}</dd></>)}
                {(p.STATEWIDE_LAST_UPDATED || p.EDIT_DATE) && (
                  <>
                    <dt style={{ color: MUTED }}>Last updated</dt>
                    <dd>{fmtPT(p.STATEWIDE_LAST_UPDATED || p.EDIT_DATE)}</dd>
                  </>
                )}
              </dl>
              {p.NOTES && !/test/i.test(String(p.NOTES)) && (
                <div className="px-3 py-2 text-sm rounded-md border" style={{ ...toneBox('amber'), color: '#0f172a' }}>
                  <div className="text-xs font-bold" style={{ color: TONE.amber.text }}>Details</div>
                  {p.NOTES}
                </div>
              )}
              {p.CRITICAL_INFO && (
                <div className="px-3 py-2 text-sm rounded-md border" style={{ ...toneBox('red'), color: '#0f172a' }}>
                  <div className="text-xs font-bold" style={{ color: TONE.red.text }}>Critical info</div>
                  {p.CRITICAL_INFO}
                </div>
              )}
              {p.PUBLIC_INFO && (
                <div className="text-sm">
                  <div className="text-xs font-bold" style={{ color: MUTED }}>Public info</div>
                  {p.PUBLIC_INFO}
                </div>
              )}
              {/* No directions buttons here on purpose: this card is an
                  evacuation ORDER / WARNING / SHELTER-IN-PLACE zone, not a
                  destination. Orders/warnings mean leave the area; a
                  shelter-in-place order means stay indoors — routing the user
                  INTO the zone would be wrong and unsafe. Directions live only
                  on the open-shelter card below. */}
              <div className="border-t" style={SOURCE}>
                Source: Cal OES statewide aggregation (CA_EVACUATIONS_PROD) — the same feed Watch Duty consumes.
              </div>
            </div>
          );
        })()}
      </CenteredInfoCard>

      {/* Shelter info — centered card with every metadata field we have. */}
      <CenteredInfoCard
        open={!!tooltip}
        onClose={() => setTooltip(null)}
        accent="bg-green-600"
        title={tooltip?.content?.shelter_name || 'Shelter'}
        subtitle={getFacilityTypeName(tooltip?.content?.facility_usage_code) + (tooltip?.content?.facility_type ? ` · ${tooltip.content.facility_type}` : '')}
      >
        {tooltip?.content && (() => {
          const s = tooltip.content;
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
              <dl className="grid text-xs" style={DL}>
                {fields.filter(([, v]) => v !== null && v !== undefined && v !== '').map(([k, v]) => (
                  <div key={k} style={{ display: 'contents' }}>
                    <dt style={{ color: MUTED }}>{k}</dt>
                    <dd style={{ overflowWrap: 'anywhere' }}>{v}</dd>
                  </div>
                ))}
              </dl>
              {s.latitude != null && s.longitude != null && (
                <div className="grid grid-cols-2 gap-2 border-t" style={{ borderColor: "#f1f5f9", paddingTop: 8 }}>
                  {onRouteTo && (
                    <Button
                      size="sm"
                      style={{ ...TOUCH, background: '#047857', color: 'white' }}
                      onClick={() => {
                        onRouteTo({ lat: s.latitude, lng: s.longitude, label: s.shelter_name || 'Shelter' });
                        setTooltip(null);
                      }}
                    >
                      Route on this map
                    </Button>
                  )}
                  <a
                    href={`https://www.google.com/maps/dir/?api=1&destination=${s.latitude},${s.longitude}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center justify-center rounded-md bg-blue-600 text-white text-xs font-bold px-3 py-2"
                    style={TOUCH}
                  >
                    Open in Google Maps
                  </a>
                </div>
              )}
              <div className="border-t" style={SOURCE}>
                Source: {s.source === 'red_cross' ? 'American Red Cross open shelters' : 'FEMA National Shelter System'}.
              </div>
            </div>
          );
        })()}
      </CenteredInfoCard>

      {/* Hover Tooltip - small tooltip on hover */}
      {hoveredShelter && !hoveredShelter.cluster && !tooltip && (
        <div
          style={{
            position: 'absolute',
            top: '10px',
            left: '10px',
            backgroundColor: 'rgba(0, 0, 0, 0.85)',
            color: 'white',
            padding: '8px 12px',
            borderRadius: '4px',
            fontSize: '13px',
            zIndex: 999,
            pointerEvents: 'none',
            maxWidth: '250px'
          }}
        >
          <div className="font-bold">{hoveredShelter.shelter_name || hoveredShelter.facility_name || 'Shelter'}</div>
          <div className="text-xs mt-1">
            {hoveredShelter.city && `${hoveredShelter.city}, ${hoveredShelter.state || 'CA'}`}
          </div>
          {hoveredShelter.evacuation_capacity > 0 && (
            <div className="text-xs">Capacity: {hoveredShelter.evacuation_capacity}</div>
          )}
        </div>
      )}

      {/* Cluster hover tooltip */}
      {hoveredShelter && hoveredShelter.cluster && !tooltip && (
        <div
          style={{
            position: 'absolute',
            top: '10px',
            left: '10px',
            backgroundColor: 'rgba(59, 130, 246, 0.9)',
            color: 'white',
            padding: '6px 10px',
            borderRadius: '4px',
            fontSize: '12px',
            zIndex: 999,
            pointerEvents: 'none'
          }}
        >
          {hoveredShelter.point_count} shelters
        </div>
      )}
    </>
  );
}

/* ------------------------------------------------------------------ */
/*  Directions panel — routes to nearest shelter via Google Directions */
/* ------------------------------------------------------------------ */
function DirectionsPanel({
  open,
  onClose,
  routeTarget,
}: {
  open: boolean;
  onClose: () => void;
  routeTarget?: { lat: number; lng: number; label: string } | null;
}) {
  const map = useMap();
  const [userLat, setUserLat] = useState<number | null>(null);
  const [userLng, setUserLng] = useState<number | null>(null);
  const [destination, setDestination] = useState("");
  const [routeInfo, setRouteInfo] = useState<{
    distance: string;
    duration: string;
    durationInTraffic?: string;
    steps: string[];
    summary: string;
  } | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [locFallback, setLocFallback] = useState(false);
  const rendererRef = useRef<google.maps.DirectionsRenderer | null>(null);

  // Get user location once the panel opens (or a shelter route is requested)
  useEffect(() => {
    if ((open || routeTarget) && !userLat) {
      navigator.geolocation?.getCurrentPosition(
        (pos) => {
          setUserLat(pos.coords.latitude);
          setUserLng(pos.coords.longitude);
        },
        () => {
          setUserLat(34.0522);
          setUserLng(-118.2437);
          setLocFallback(true);
        }
      );
    }
  }, [open, routeTarget, userLat]);

  const panelRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (open) panelRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [open, routeTarget]);

  // Cleanup renderer on close
  useEffect(() => {
    if (!open && rendererRef.current) {
      rendererRef.current.setMap(null);
      rendererRef.current = null;
      setRouteInfo(null);
    }
  }, [open]);

  const calculateRoute = async () => {
    if (!map || !userLat || !userLng || !destination.trim()) return;
    setLoading(true);
    setError("");
    setRouteInfo(null);

    try {
      const service = new google.maps.DirectionsService();
      const result = await service.route({
        origin: { lat: userLat, lng: userLng },
        destination: destination,
        travelMode: google.maps.TravelMode.DRIVING,
        provideRouteAlternatives: true,
        drivingOptions: {
          departureTime: new Date(),
          trafficModel: google.maps.TrafficModel.BEST_GUESS,
        },
      });

      if (result.routes.length > 0) {
        const route = result.routes[0];
        const leg = route.legs[0];

        // Render route on map
        if (rendererRef.current) rendererRef.current.setMap(null);
        const renderer = new google.maps.DirectionsRenderer({
          map,
          directions: result,
          polylineOptions: { strokeColor: "#dc2626", strokeWeight: 5, clickable: false },
          markerOptions: { clickable: false },
          suppressInfoWindows: true,
        });
        rendererRef.current = renderer;

        setRouteInfo({
          distance: leg.distance?.text || "Unknown",
          duration: leg.duration?.text || "Unknown",
          durationInTraffic: leg.duration_in_traffic?.text,
          steps: leg.steps.map((s) => s.instructions.replace(/<[^>]+>/g, "")),
          summary: route.summary,
        });
      }
    } catch (e: any) {
      setError(e.message || "Failed to calculate route");
    }
    setLoading(false);
  };

  const findNearestShelter = () => {
    setDestination("nearest emergency shelter California");
  };

  // Auto-route when a shelter is picked from the map
  useEffect(() => {
    if (!routeTarget || !map || !userLat || !userLng) return;
    const dest = `${routeTarget.lat},${routeTarget.lng}`;
    setDestination(routeTarget.label || dest);

    let cancelled = false;
    (async () => {
      setLoading(true);
      setError("");
      setRouteInfo(null);
      try {
        const service = new google.maps.DirectionsService();
        const result = await service.route({
          origin: { lat: userLat, lng: userLng },
          destination: { lat: routeTarget.lat, lng: routeTarget.lng },
          travelMode: google.maps.TravelMode.DRIVING,
          provideRouteAlternatives: true,
          drivingOptions: {
            departureTime: new Date(),
            trafficModel: google.maps.TrafficModel.BEST_GUESS,
          },
        });
        if (cancelled) return;
        if (result.routes.length > 0) {
          const route = result.routes[0];
          const leg = route.legs[0];
          if (rendererRef.current) rendererRef.current.setMap(null);
          const renderer = new google.maps.DirectionsRenderer({
            map,
            directions: result,
            polylineOptions: { strokeColor: "#16a34a", strokeWeight: 5, clickable: false },
          markerOptions: { clickable: false },
          suppressInfoWindows: true,
          });
          rendererRef.current = renderer;
          setRouteInfo({
            distance: leg.distance?.text || "Unknown",
            duration: leg.duration?.text || "Unknown",
            durationInTraffic: leg.duration_in_traffic?.text,
            steps: leg.steps.map((s) => s.instructions.replace(/<[^>]+>/g, "")),
            summary: route.summary,
          });
        }
      } catch (e: any) {
        if (!cancelled) setError(e.message || "Failed to calculate route");
      }
      if (!cancelled) setLoading(false);
    })();

    return () => {
      cancelled = true;
    };
  }, [routeTarget, map, userLat, userLng]);

  if (!open) return null;

  return (
    <div ref={panelRef} style={{ scrollMarginTop: 96, marginTop: 16 }}>
    <Card className="border-red-200">
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between">
          <CardTitle className="text-sm flex items-center gap-2">
            <Path className="h-4 w-4" /> Evacuation Directions
          </CardTitle>
          <Button variant="ghost" size="sm" style={TOUCH} onClick={onClose}>Close</Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        <div>
          <label htmlFor="evac-dir-origin" className="text-xs font-medium">Your location</label>
          <div className="flex gap-2 mt-1">
            <input
              id="evac-dir-origin"
              type="text"
              value={userLat && userLng ? `${userLat.toFixed(4)}, ${userLng.toFixed(4)}` : "Detecting..."}
              readOnly
              className="flex-1 min-w-0 rounded-md border px-2 py-1 text-sm bg-muted"
              style={TOUCH}
            />
          </div>
          {locFallback && (
            <p className="text-xs mt-1" style={{ color: TONE.amber.text }}>
              Your location is unavailable, so routes start from downtown Los Angeles. Allow location access in your browser for directions from where you are.
            </p>
          )}
        </div>
        <div>
          <label htmlFor="evac-dir-dest" className="text-xs font-medium">Destination</label>
          <div className="flex gap-2 mt-1">
            <input
              id="evac-dir-dest"
              type="text"
              value={destination}
              onChange={(e) => setDestination(e.target.value)}
              placeholder="Shelter address or name..."
              className="flex-1 min-w-0 rounded-md border px-2 py-1 text-sm"
              style={TOUCH}
            />
            <Button size="sm" variant="outline" style={TOUCH} onClick={findNearestShelter}>Nearest</Button>
          </div>
        </div>
        <Button
          size="sm"
          className="w-full"
          style={TOUCH}
          onClick={calculateRoute}
          disabled={loading || !destination.trim()}
        >
          {loading ? "Calculating..." : "Get Route"}
        </Button>

        {error && <p role="alert" className="text-sm text-red-600">{error}</p>}

        {routeInfo && (
          <div className="space-y-2 pt-2 border-t">
            <div className="flex items-center justify-between">
              <div>
                <span className="text-lg font-bold">{routeInfo.duration}</span>
                {routeInfo.durationInTraffic && routeInfo.durationInTraffic !== routeInfo.duration && (
                  <span className="text-sm text-orange-600 ml-2">({routeInfo.durationInTraffic} with traffic)</span>
                )}
              </div>
              <Badge variant="outline">{routeInfo.distance}</Badge>
            </div>
            <p className="text-xs text-muted-foreground">via {routeInfo.summary}</p>
            <div className="max-h-48 overflow-y-auto space-y-1">
              {routeInfo.steps.map((step, i) => (
                <div key={i} className="text-xs text-muted-foreground flex gap-2">
                  <span className="text-foreground font-medium shrink-0">{i + 1}.</span>
                  <span>{step}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </CardContent>
    </Card>
    </div>
  );
}

/** Live-feed status row. role="status" (polite) instead of the Alert default
 *  role="alert": these refresh every minute and are not emergencies themselves. */
function StatusBanner({ tone, icon, action, children }: {
  tone: Tone; icon: React.ReactNode; action?: React.ReactNode; children: React.ReactNode;
}) {
  return (
    // Alert paints a direct <svg> child in currentColor, so the tone color goes on the Alert.
    <Alert role="status" aria-live="polite" style={{ ...toneBox(tone), color: TONE[tone].text }}>
      {icon}
      <AlertDescription>
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <div className="text-sm min-w-0" style={{ color: '#0f172a', flex: '1 1 16rem' }}>{children}</div>
          {action}
        </div>
      </AlertDescription>
    </Alert>
  );
}

const SourceLine = ({ children }: { children: React.ReactNode }) => (
  <span className="block text-xs mt-1" style={{ color: MUTED }}>{children}</span>
);

export function EvacuationRoutes() {
  const redFlag = useFeed('redflag', true); // NWS Red Flag Warnings: banner at the top + pink areas on the map
  const rfWarnings = (redFlag.data?.features ?? []).filter((a: any) => /red flag/i.test(a.event)).length;
  const rfWatches = (redFlag.data?.features ?? []).length - rfWarnings;
  const rfTime = (iso: string) => new Date(iso).toLocaleString('en-US', { timeZone: 'America/Los_Angeles', weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) + ' PST';
  const [selectedZone, setSelectedZone] = useState<string | null>(null);
  const [checklistLevel, setChecklistLevel] = useState<'prepare' | 'fireWatch' | 'evacuationWarning' | 'evacuateNow'>('prepare');
  const [checkedItems, setCheckedItems] = useState<{[key: string]: boolean}>({});
  const [smallDots, setSmallDots] = useState(false);
  const [directionsOpen, setDirectionsOpen] = useState(false);
  const [routeTarget, setRouteTarget] = useState<{ lat: number; lng: number; label: string } | null>(null);
  const [showFires, setShowFires] = useState(true);
  const [showEvacZones, setShowEvacZones] = useState(true);
  // undefined = still loading, null / 'error' = feed failed (unknown, not zero)
  const [evacCounts, setEvacCounts] = useState<EvacCounts | null | undefined>(undefined);
  const fitZonesRef = useRef<(() => void) | null>(null);
  const [shelterFeed, setShelterFeed] = useState<ShelterFeed | undefined>(undefined);
  const [activeFireCount, setActiveFireCount] = useState<number | null | undefined>(undefined);
  const fitSheltersRef = useRef<(() => void) | null>(null);
  // Touch screens: one finger scrolls the page, two fingers move the map.
  // "greedy" trapped phone users inside the map with no way to scroll past it.
  const coarsePointer = useMedia('(pointer: coarse)');
  const scrollToMap = () =>
    document.getElementById('shelter-finder-map')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  const zoneTotal = evacCounts ? evacCounts.orders + evacCounts.warnings + evacCounts.shelterInPlace : 0;
  const shelters = shelterFeed && shelterFeed !== 'error' ? shelterFeed : null;

  const handleRouteTo = (target: { lat: number; lng: number; label: string }) => {
    setRouteTarget(target);
    setDirectionsOpen(true);
  };

  const toggleCheckbox = (level: string, index: number) => {
    const key = `${level}-${index}`;
    setCheckedItems(prev => ({
      ...prev,
      [key]: !prev[key]
    }));
  };

  const getCompletionCount = (level: 'prepare' | 'fireWatch' | 'evacuationWarning' | 'evacuateNow') => {
    const items = safetyChecklist[level];
    const checked = items.filter((_, index) => checkedItems[`${level}-${index}`]).length;
    return `${checked}/${items.length}`;
  };

  const getStatusBadge = (status: string) => {
    switch (status) {
      case "mandatory":
        return <Badge className="bg-red-100 text-red-800 border-red-200">Mandatory</Badge>;
      case "voluntary":
        return <Badge className="bg-orange-100 text-orange-800 border-orange-200">Voluntary</Badge>;
      case "watch":
        return <Badge className="bg-yellow-100 text-yellow-800 border-yellow-200">Watch</Badge>;
      default:
        return <Badge variant="outline">Clear</Badge>;
    }
  };

  return (
    <div className="space-y-8">
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold mb-2">Shelters & Evacuation</h1>
          <p className="text-muted-foreground">
            Find a shelter near you, get directions, and review evacuation guidance, anytime, not only during an emergency.
          </p>
        </div>
        <div className="flex gap-2">
          {/* Was a <Button> with no handler: tapping it did nothing. */}
          <Button asChild size="sm" variant="destructive" style={TOUCH}>
            <a href="tel:911">
              <Phone className="h-4 w-4 mr-2" />
              Emergency: call 911
            </a>
          </Button>
        </div>
      </div>

      {/* Live status banners. Each feed has three honest states: checking,
          failed (count unknown, never shown as 0), and loaded. */}
      <div className="space-y-3">
        <StatusBanner
          tone={evacCounts === undefined ? 'zinc' : evacCounts === null ? 'amber'
            : evacCounts.orders > 0 ? 'red' : evacCounts.warnings > 0 ? 'orange'
            : evacCounts.shelterInPlace > 0 ? 'purple' : 'zinc'}
          icon={<Warning className="h-4 w-4" />}
          action={zoneTotal > 0 ? (
            <Button size="sm" variant="destructive" style={{ ...TOUCH, ...(evacCounts && evacCounts.orders === 0 ? { background: evacCounts.warnings > 0 ? '#c2410c' : '#7e22ce', color: 'white' } : {}) }} onClick={() => { scrollToMap(); fitZonesRef.current?.(); }}>
              Show zones on map
            </Button>
          ) : undefined}
        >
          {evacCounts === undefined ? (
            <strong>Checking for evacuation orders…</strong>
          ) : evacCounts === null ? (
            <>
              <strong style={{ color: TONE.amber.text }}>Evacuation feed unavailable.</strong>{' '}
              We couldn't reach the Cal OES feed, so we can't confirm whether any orders are active. Check your county's alerts or call 211.
            </>
          ) : zoneTotal > 0 ? (
            <>
              {/* only non-zero counts (owner 2026-11-30: "0 shelter-in-place" next to "4 open shelters" read as a contradiction);
                  shelter-in-place is named as what it is: an order to stay indoors, not a shelter */}
              <strong>
                {[
                  evacCounts.orders > 0 && <span key="o" style={{ color: TONE.red.text }}>{evacCounts.orders} evacuation order{evacCounts.orders === 1 ? '' : 's'}</span>,
                  evacCounts.warnings > 0 && <span key="w" style={{ color: TONE.orange.text }}>{evacCounts.warnings} evacuation warning{evacCounts.warnings === 1 ? '' : 's'}</span>,
                  evacCounts.shelterInPlace > 0 && <span key="s" style={{ color: TONE.purple.text }}>{evacCounts.shelterInPlace} stay-indoors order{evacCounts.shelterInPlace === 1 ? '' : 's'} (shelter in place)</span>,
                ].filter(Boolean).flatMap((el, i) => (i ? [' · ', el] : [el]))}
              </strong>{' '}
              active in California now.
              {/* explain only the zone colors that are actually on the map (owner 2026-11-30: "0 orders · Red zone: leave now" contradicted itself) */}
              {evacCounts.orders > 0 && ' Red zone: leave now.'}
              {evacCounts.warnings > 0 && ' Orange zone: be ready to leave.'}
              {evacCounts.shelterInPlace > 0 && ' Purple zone: stay indoors where you are.'}
              <SourceLine>Cal OES statewide feed, checked every minute. Lifted zones drop off automatically.</SourceLine>
            </>
          ) : (
            <>
              <strong>No active evacuation orders or warnings in California.</strong>{' '}
              New orders appear here automatically.
              <SourceLine>Cal OES statewide feed, checked every minute.</SourceLine>
            </>
          )}
        </StatusBanner>

        {/* NWS Red Flag Warnings / Fire Weather Watches (owner 2026-12-03: with the other live counts at the top). */}
        <StatusBanner
          tone={!redFlag.st || redFlag.st.state === 'loading' ? 'zinc' : redFlag.st.state === 'down' ? 'amber'
            : rfWarnings > 0 ? 'pink' : rfWatches > 0 ? 'orange' : 'zinc'}
          icon={<Flag className="h-4 w-4" />}
          action={rfWarnings + rfWatches > 0 ? (
            <Button size="sm" style={{ ...TOUCH, background: '#9d174d', color: 'white' }} onClick={scrollToMap}>Show areas on map</Button>
          ) : undefined}
        >
          {!redFlag.st || redFlag.st.state === 'loading' ? (
            <strong>Checking for Red Flag Warnings…</strong>
          ) : redFlag.st.state === 'down' ? (
            <>
              <strong style={{ color: TONE.amber.text }}>Red Flag Warnings unavailable.</strong>{' '}
              We couldn't reach the National Weather Service, so we can't confirm whether any are in effect (unknown, not none).
            </>
          ) : rfWarnings + rfWatches > 0 ? (
            <>
              <strong>
                {[
                  rfWarnings > 0 && <span key="w" style={{ color: TONE.pink.text }}>{rfWarnings} Red Flag Warning{rfWarnings === 1 ? '' : 's'}</span>,
                  rfWatches > 0 && <span key="f" style={{ color: TONE.orange.text }}>{rfWatches} Fire Weather Watch{rfWatches === 1 ? '' : 'es'}</span>,
                ].filter(Boolean).flatMap((el, i) => (i ? [' · ', el] : [el]))}
              </strong>{' '}
              in effect in California: critical fire weather, so avoid anything that could spark a fire. Shaded pink on the map.
              {redFlag.data!.features.map((a: any) => (
                <span key={a.id ?? a.headline} className="block mt-1">
                  <strong className="font-medium">{a.event}</strong>{(a.ends || a.expires) && ` until ${rfTime(a.ends || a.expires)}`}{a.areas && `: ${a.areas}`}
                </span>
              ))}
              <SourceLine>National Weather Service, checked every 5 minutes.{redFlag.data!.status === 'degraded' && ' Some zone outlines are missing from the map.'}</SourceLine>
            </>
          ) : (
            <>
              <strong>No Red Flag Warnings or Fire Weather Watches in California now.</strong>{' '}
              New warnings appear here automatically.
              <SourceLine>National Weather Service, checked every 5 minutes.</SourceLine>
            </>
          )}
        </StatusBanner>

        <StatusBanner
          tone={shelterFeed === undefined ? 'zinc' : shelterFeed === 'error' ? 'amber' : shelterFeed.count > 0 ? 'emerald' : 'zinc'}
          icon={<HouseLine className="h-4 w-4" />}
          action={shelters && shelters.count > 0 ? (
            <Button size="sm" style={{ ...TOUCH, background: '#047857', color: 'white' }} onClick={() => { scrollToMap(); fitSheltersRef.current?.(); }}>
              Show shelters on map
            </Button>
          ) : undefined}
        >
          {shelterFeed === undefined ? (
            <strong>Checking for open shelters…</strong>
          ) : shelterFeed === 'error' ? (
            <>
              <strong style={{ color: TONE.amber.text }}>Shelter list unavailable.</strong>{' '}
              The shelter feed isn't responding, so the number of open shelters is unknown (not zero). If you need a shelter now, call 211 or check your county emergency site.
            </>
          ) : (
            <>
              {shelterFeed.count > 0 ? (
                <>
                  <strong style={{ color: TONE.emerald.text }}>{shelterFeed.count} open shelter{shelterFeed.count === 1 ? '' : 's'} in California.</strong>{' '}
                  Tap a shelter pin on the map for its address, capacity and directions.
                </>
              ) : (
                <>
                  <strong>No shelters are open in California right now.</strong>{' '}
                  Shelters open when an emergency starts and will appear here.
                </>
              )}
              {shelterFeed.count === 0 && evacCounts && evacCounts.shelterInPlace > 0 && (
                <span style={{ color: TONE.purple.text }}>{' '}The stay-indoors order above means stay where you are; it is not a shelter you travel to.</span>
              )}
              {shelterFeed.downSources.length > 0 && (
                <span style={{ color: TONE.amber.text }}>{' '}{shelterFeed.downSources.join(', ')} not responding, so this list may be incomplete.</span>
              )}
              <SourceLine>
                FEMA and American Red Cross shelter data, checked every 5 minutes{shelterFeed.asOf ? `. Updated ${fmtPT(shelterFeed.asOf)}` : ''}.
              </SourceLine>
            </>
          )}
        </StatusBanner>

        <StatusBanner
          tone={activeFireCount === undefined ? 'zinc' : activeFireCount === null ? 'amber' : activeFireCount > 0 ? 'red' : 'zinc'}
          icon={<Fire className="h-4 w-4" />}
        >
          {activeFireCount === undefined ? (
            <strong>Checking for active fires…</strong>
          ) : activeFireCount === null ? (
            <>
              <strong style={{ color: TONE.amber.text }}>Fire perimeter feed unavailable.</strong>{' '}
              Active fire areas can't be shown on the map right now.
            </>
          ) : activeFireCount > 0 ? (
            <>
              <strong style={{ color: TONE.red.text }}>{activeFireCount} active fire{activeFireCount === 1 ? '' : 's'} in California.</strong>{' '}
              Shown as outlined areas on the map; the color shows how contained each fire is. Avoid these areas.
              <SourceLine>NIFC WFIGS interagency perimeters. Fully contained fires drop off automatically.</SourceLine>
            </>
          ) : (
            <>
              <strong>No active fires reported in California.</strong>
              <SourceLine>NIFC WFIGS interagency perimeters.</SourceLine>
            </>
          )}
        </StatusBanner>
      </div>

      {/* Interactive Map with Fire Facilities */}
      <Card id="shelter-finder-map" style={{ scrollMarginTop: 96 }}>
        <CardHeader className="flex flex-row items-center justify-between flex-wrap gap-3">
          <CardTitle className="flex items-center gap-2">
            <MapPin className="h-5 w-5" />
            Find a Shelter
          </CardTitle>

          <fieldset className="flex items-center flex-wrap" style={{ columnGap: 20 }}>
            <legend style={{ position: 'absolute', width: 1, height: 1, overflow: 'hidden', clip: 'rect(0 0 0 0)' }}>Map layers</legend>
            <label className="flex items-center gap-2 cursor-pointer text-sm" style={TOUCH}>
              <input
                type="checkbox"
                checked={showEvacZones}
                onChange={(e) => setShowEvacZones(e.target.checked)}
                className="w-4 h-4 cursor-pointer"
                style={{ accentColor: '#dc2626' }}
              />
              <span className="font-medium">Evacuation zones</span>
            </label>
            <label className="flex items-center gap-2 cursor-pointer text-sm" style={TOUCH}>
              <input
                type="checkbox"
                checked={showFires}
                onChange={(e) => setShowFires(e.target.checked)}
                className="w-4 h-4 cursor-pointer"
                style={{ accentColor: '#c2410c' }}
              />
              <span className="font-medium">Active fires</span>
            </label>
            <label className="flex items-center gap-2 cursor-pointer text-sm" style={TOUCH}>
              <input
                type="checkbox"
                checked={smallDots}
                onChange={(e) => setSmallDots(e.target.checked)}
                className="w-4 h-4 cursor-pointer"
              />
              <span className="font-medium">Small icons</span>
            </label>
          </fieldset>
        </CardHeader>
        <CardContent>
          {/* Google Map with Deck.gl Overlay */}
          <div className="w-full h-96 rounded-lg overflow-hidden border">
            <Map
              style={{ width: '100%', height: '100%' }}
              defaultCenter={{ lat: 34.0549, lng: -118.2426 }}
              defaultZoom={8}
              gestureHandling={coarsePointer ? 'cooperative' : 'greedy'}
              disableDefaultUI={false}
              clickableIcons={false}  // owner 2026-11-30: no Google place icons; only shelters, zones and fires are clickable
              styles={SHELTER_MAP_STYLES}
            >
              <FireFacilitiesOverlay
                smallDots={smallDots}
                onRouteTo={handleRouteTo}
                showFires={showFires}
                showEvacZones={showEvacZones}
                onZonesLoaded={setEvacCounts}
                fitBoundsRef={fitZonesRef}
                onSheltersLoaded={setShelterFeed}
                fitSheltersRef={fitSheltersRef}
                onFiresLoaded={setActiveFireCount}
                redFlag={redFlag.data}
              />
              <SavedLocationsOverlay clickable={false} />
            </Map>
          </div>

          {/* Directions sit right under the map they draw on (they used to open
              above the status banners, off-screen from the "Route" tap). */}
          <DirectionsPanel
            open={directionsOpen}
            onClose={() => {
              setDirectionsOpen(false);
              setRouteTarget(null);
            }}
            routeTarget={routeTarget}
          />

          {/* Map legend — extracted to a shared <MapLegend> so the research
              page renders the exact same icons + colors. */}
          <div className="mt-4">
            <MapLegend showHowTo={true} showCluster={true} />
          </div>
        </CardContent>
      </Card>

      {/* Evacuation Zones and Assembly Points Grid */}
      {/* COMMENTED OUT - Uncomment when ready to use
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Evacuation Zones */}
        {/* <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Shield className="h-5 w-5" />
              Evacuation Zones
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {evacuationZones.map((zone) => (
              <div
                key={zone.id}
                className={`p-4 rounded-lg border-2 cursor-pointer transition-all ${
                  selectedZone === zone.id
                    ? 'border-blue-500 bg-blue-50'
                    : 'border-gray-200 hover:border-gray-300'
                }`}
                onClick={() => setSelectedZone(selectedZone === zone.id ? null : zone.id)}
              >
                <div className="flex items-center justify-between mb-3">
                  <div className="flex items-center gap-3">
                    <div className={`w-4 h-4 rounded-full ${zone.color}`}></div>
                    <div>
                      <h3 className="font-medium">{zone.name}</h3>
                      <p className="text-sm text-muted-foreground">
                        {zone.population.toLocaleString()} residents
                      </p>
                    </div>
                  </div>
                  {getStatusBadge(zone.status)}
                </div>

                <div className="grid grid-cols-2 gap-4 text-sm">
                  <div className="flex items-center gap-2">
                    <Clock className="h-4 w-4 text-muted-foreground" />
                    <span>{zone.estimatedTime}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <Car className="h-4 w-4 text-muted-foreground" />
                    <span>{zone.routes.length} routes</span>
                  </div>
                </div>

                {selectedZone === zone.id && (
                  <div className="mt-4 pt-4 border-t">
                    <h4 className="font-medium mb-2">Recommended Routes:</h4>
                    <ul className="space-y-1">
                      {zone.routes.map((route, index) => (
                        <li key={index} className="text-sm text-muted-foreground flex items-center gap-2">
                          <Navigation className="h-3 w-3" />
                          {route}
                        </li>
                      ))}
                    </ul>
                    <Button size="sm" className="mt-3">
                      <Navigation className="h-4 w-4 mr-2" />
                      Get Route Directions
                    </Button>
                  </div>
                )}
              </div>
            ))}
          </CardContent>
        </Card> */}

        {/* Assembly Points */}
        {/* <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Users className="h-5 w-5" />
              Assembly Points
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {assemblyPoints.map((point, index) => (
              <div key={index} className="p-4 rounded-lg border">
                <div className="flex items-start justify-between mb-2">
                  <div>
                    <h3 className="font-medium">{point.name}</h3>
                    <p className="text-sm text-muted-foreground">{point.address}</p>
                  </div>
                  <Badge variant="outline" className="text-xs">
                    {point.distance}
                  </Badge>
                </div>

                <div className="flex items-center gap-4 text-sm text-muted-foreground mb-3">
                  <div className="flex items-center gap-1">
                    <Users className="h-4 w-4" />
                    <span>{point.capacity} capacity</span>
                  </div>
                </div>

                <div className="flex flex-wrap gap-1 mb-3">
                  {point.amenities.map((amenity, i) => (
                    <Badge key={i} variant="secondary" className="text-xs">
                      {amenity}
                    </Badge>
                  ))}
                </div>

                <Button size="sm" variant="outline" className="w-full">
                  <Navigation className="h-4 w-4 mr-2" />
                  Get Directions
                </Button>
              </div>
            ))}
          </CardContent>
        </Card> */}
      {/* </div> */}
      {/* END COMMENTED OUT SECTION */}

      {/* Safety Checklist and Emergency Contacts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Safety Checklist */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <CheckCircle className="h-5 w-5" />
              Evacuation Checklist
            </CardTitle>
          </CardHeader>
          <CardContent>
            {/* Level Selector. Inline colors: the old active Fire Watch / Warning
                tabs put white text on amber/orange (1.7:1 and 2.8:1). */}
            <div className="grid grid-cols-2 gap-2 mb-3" role="group" aria-label="Checklist stage">
              {CHECKLIST_LEVELS.map((lv) => {
                const active = checklistLevel === lv.key;
                return (
                  <button
                    key={lv.key}
                    type="button"
                    aria-pressed={active}
                    onClick={() => setChecklistLevel(lv.key)}
                    className="text-xs font-medium rounded-md border flex flex-col items-center py-2 px-2 transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 outline-none"
                    style={{
                      minHeight: 52,
                      ...(active
                        ? { background: lv.activeBg, color: lv.activeFg, borderColor: lv.activeBg }
                        : { ...toneBox(lv.tone), color: TONE[lv.tone].text }),
                    }}
                  >
                    <span className="flex items-center gap-1">
                      <lv.icon size={14} aria-hidden="true" />
                      <span>{lv.label}</span>
                    </span>
                    <span style={{ fontSize: 11, marginTop: 2 }}>
                      {getCompletionCount(lv.key)} done
                    </span>
                  </button>
                );
              })}
            </div>
            <p className="text-sm text-muted-foreground mb-3">
              {CHECKLIST_LEVELS.find((lv) => lv.key === checklistLevel)?.hint}
            </p>

            {/* Checklist Items: real buttons so keyboard and screen-reader users can tick them. */}
            <div className="space-y-1">
              {safetyChecklist[checklistLevel].map((item, index) => {
                const key = `${checklistLevel}-${index}`;
                const isChecked = !!checkedItems[key];

                return (
                  <button
                    key={key}
                    type="button"
                    role="checkbox"
                    aria-checked={isChecked}
                    className="w-full text-left flex items-start gap-3 p-2 rounded hover:bg-muted/50 cursor-pointer transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 outline-none"
                    style={TOUCH}
                    onClick={() => toggleCheckbox(checklistLevel, index)}
                  >
                    <span
                      aria-hidden="true"
                      className="w-5 h-5 rounded border-2 flex items-center justify-center shrink-0"
                      style={{ marginTop: 1, ...(isChecked ? { background: '#15803d', borderColor: '#15803d' } : { borderColor: MUTED }) }}
                    >
                      {isChecked && (
                        <svg
                          className="w-3 h-3 text-white"
                          fill="none"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          strokeWidth="3"
                          viewBox="0 0 24 24"
                          stroke="currentColor"
                        >
                          <path d="M5 13l4 4L19 7"></path>
                        </svg>
                      )}
                    </span>
                    <span className={`text-sm ${isChecked ? 'line-through text-muted-foreground' : ''}`}>
                      {item}
                    </span>
                  </button>
                );
              })}
            </div>

            {/*<Button className="w-full mt-4" variant="outline">
              Download Full Emergency Plan
            </Button>*/}
          </CardContent>
        </Card>

        {/* Emergency Contacts. The old list showed placeholder (555) numbers on
            buttons that did nothing; only real, statewide numbers remain, as tel: links. */}
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Phone className="h-5 w-5" />
              Emergency Contacts
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-3">
              {EMERGENCY_CONTACTS.map((c) => (
                <div
                  key={c.tel}
                  className="flex items-center justify-between gap-3 flex-wrap p-3 rounded-lg border"
                  style={c.urgent ? toneBox('red') : undefined}
                >
                  <div className="min-w-0" style={{ flex: '1 1 12rem' }}>
                    <h3 className="font-medium" style={c.urgent ? { color: TONE.red.text } : undefined}>{c.name}</h3>
                    <p className="text-sm text-muted-foreground">{c.desc}</p>
                  </div>
                  <Button asChild size="sm" variant={c.urgent ? 'destructive' : 'outline'} style={TOUCH}>
                    <a href={`tel:${c.tel}`} aria-label={`Call ${c.name}: ${c.display}`}>
                      <Phone className="h-4 w-4 mr-2" />
                      {c.display}
                    </a>
                  </Button>
                </div>
              ))}
            </div>

            <p className="text-sm text-muted-foreground">
              For non-urgent questions, use your local fire department's non-emergency line (listed on your city or county website).
            </p>

            <Alert role="note">
              <Warning className="h-4 w-4" />
              <AlertDescription className="text-sm">
                Save these numbers in your phone and write them down.
                Cell towers may be overloaded during emergencies.
              </AlertDescription>
            </Alert>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
