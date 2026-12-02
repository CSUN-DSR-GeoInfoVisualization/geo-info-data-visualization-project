/**
 * "Cities & neighborhoods" risk zone overlay for Google Maps: every California city and town, with
 * 25 cities split into their real neighborhoods (scripts/build_cities_neighborhoods.py). Zones key
 * by the unique `zone` property.
 */
import { useEffect, useRef, useState } from "react";
import { useMap } from "@vis.gl/react-google-maps";
import { GoogleMapsOverlay } from "@deck.gl/google-maps";
import { SafeGoogleMapsOverlay } from '../lib/safeOverlay';
import { GeoJsonLayer } from "@deck.gl/layers";
import { apiFetch } from "../services/api";

import { riskRgba } from "../lib/riskTiers";

const getRiskColor = riskRgba;

interface ZoneRisk {
  risk_score: number;
  label: string;
  features?: { evi: number; lst: number; wind: number; elevation: number };
  [k: string]: any;  // v3.5+ fields: inputs, official, percentile, probability, model
}
interface Props {
  /** false hides the zones in place (layer clone, no overlay rebuild). */
  visible?: boolean;
  onZoneClick?: (name: string, risk: ZoneRisk) => void;
  zoneType?: "neighborhoods";
}

const _cache: Record<string, { geo: any; risk: Record<string, ZoneRisk> }> = {
  neighborhoods: { geo: null, risk: {} },
};

export function NeighborhoodRiskOverlay({ onZoneClick, zoneType = "neighborhoods", visible = true }: Props) {
  const c = _cache[zoneType];
  let _cachedGeo = c.geo;
  let _cachedRisk = c.risk;
  const map = useMap();
  const overlayRef = useRef<GoogleMapsOverlay | null>(null);
  const layerRef = useRef<GeoJsonLayer | null>(null);
  const riskDataRef = useRef<Record<string, ZoneRisk>>(_cachedRisk);
  const onClickRef = useRef(onZoneClick);
  const [geoData, setGeoData] = useState<any>(_cachedGeo);
  const [riskData, setRiskData] = useState(_cachedRisk);

  useEffect(() => { onClickRef.current = onZoneClick; }, [onZoneClick]);
  useEffect(() => { riskDataRef.current = riskData; }, [riskData]);

  useEffect(() => {
    if (_cachedGeo && Object.keys(_cachedRisk).length > 0) {
      setGeoData(_cachedGeo); setRiskData(_cachedRisk); return;
    }
    Promise.all([
      _cachedGeo ? Promise.resolve(_cachedGeo) : apiFetch(`/research/boundaries/${zoneType}`).then((r) => r.json()),
      Object.keys(_cachedRisk).length > 0 ? Promise.resolve({ zones: _cachedRisk }) : apiFetch(`/research/risk-by-zone/${zoneType}`).then((r) => r.json()),
    ])
      .then(([geo, risk]) => {
        if (geo?.features) { c.geo = _cachedGeo = geo; setGeoData(geo); }
        if (risk?.zones) { c.risk = _cachedRisk = risk.zones; setRiskData(risk.zones); }
      })
      .catch((e) => console.warn(`${zoneType} overlay load failed:`, e));
  }, [zoneType]);

  useEffect(() => {
    if (!map) return;
    const overlay = new SafeGoogleMapsOverlay({ layers: [], style: { zIndex: '0' } }) // zones always below fires and ops layers;
    overlay.setMap(map);
    overlayRef.current = overlay;
    return () => { overlay.setMap(null); overlay.finalize(); overlayRef.current = null; };
  }, [map]);

  useEffect(() => {
    if (!overlayRef.current || !geoData?.features || Object.keys(riskData).length === 0) return;
    const enriched = {
      ...geoData,
      features: geoData.features.map((f: any) => {
        const name = f.properties?.zone || f.properties?.name || "";
        const risk = riskData[name] || { risk_score: 0, label: "Low" };
        return { ...f, properties: { ...f.properties, risk_score: risk.risk_score, risk_label: risk.label } };
      }),
    };
    overlayRef.current.setProps({
      layers: [(layerRef.current = new GeoJsonLayer({
        visible,
        id: "neighborhood-risk-zones",
        data: enriched,
        pickable: true, stroked: true, filled: true,
        lineWidthMinPixels: 0.5,
        getLineColor: [255, 255, 255, 140],
        getLineWidth: 0.5,
        getFillColor: (f: any) => getRiskColor(f.properties.risk_score || 0),
        onClick: (info: any) => {
          const cb = onClickRef.current;
          if (cb && info.object) {
            const name = info.object.properties?.zone || info.object.properties?.name || "";
            const r = riskDataRef.current[name];
            // pass the whole zone payload (inputs, official indices, percentile...) like the county overlay
            cb(name, {
              ...r,
              risk_score: r?.risk_score ?? info.object.properties?.risk_score ?? 0,
              label: r?.label ?? info.object.properties?.risk_label ?? "Low",
            });
          }
        },
        updateTriggers: { getFillColor: [Object.keys(riskData).length] },
      }))],
    });
  }, [geoData, riskData]);

  useEffect(() => {
    const l = layerRef.current;
    if (l && overlayRef.current && l.props.visible !== visible) overlayRef.current.setProps({ layers: [(layerRef.current = l.clone({ visible }))] });
  }, [visible]);

  return null;
}
