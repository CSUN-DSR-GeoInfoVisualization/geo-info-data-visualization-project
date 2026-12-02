/**
 * ZIP code risk zone overlay for Google Maps.
 * Loads boundaries + bulk risk from dedicated backend endpoint.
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
  onZoneClick?: (zip: string, risk: ZoneRisk) => void;
}

let _cachedGeo: any = null;
let _cachedRisk: Record<string, ZoneRisk> = {};

export function ZipCodeRiskOverlay({ onZoneClick, visible = true }: Props) {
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
      setGeoData(_cachedGeo);
      setRiskData(_cachedRisk);
      return;
    }
    Promise.all([
      _cachedGeo ? Promise.resolve(_cachedGeo) : apiFetch("/research/boundaries/zip-codes").then((r) => r.json()),
      Object.keys(_cachedRisk).length > 0 ? Promise.resolve({ zones: _cachedRisk }) : apiFetch("/research/risk-by-zone/zip-codes").then((r) => r.json()),
    ])
      .then(([geo, risk]) => {
        if (geo?.features) { _cachedGeo = geo; setGeoData(geo); }
        if (risk?.zones) { _cachedRisk = risk.zones; setRiskData(risk.zones); }
      })
      .catch((e) => console.warn("ZIP overlay load failed:", e));
  }, []);

  // Create overlay once per map
  useEffect(() => {
    if (!map) return;
    const overlay = new SafeGoogleMapsOverlay({ layers: [], style: { zIndex: '0' } }) // zones always below fires and ops layers;
    overlay.setMap(map);
    overlayRef.current = overlay;
    return () => { overlay.setMap(null); overlay.finalize(); overlayRef.current = null; };
  }, [map]);

  // Swap layers in-place when data changes
  useEffect(() => {
    if (!overlayRef.current || !geoData?.features || Object.keys(riskData).length === 0) return;
    const enriched = {
      ...geoData,
      features: geoData.features.map((f: any) => {
        const zip = f.properties?.zip || "";
        const risk = riskData[zip] || { risk_score: 0, label: "Low" };
        return { ...f, properties: { ...f.properties, risk_score: risk.risk_score, risk_label: risk.label } };
      }),
    };
    overlayRef.current.setProps({
      layers: [(layerRef.current = new GeoJsonLayer({
        visible,
        id: "zip-risk-zones",
        data: enriched,
        pickable: true, stroked: true, filled: true,
        lineWidthMinPixels: 0.5,
        getLineColor: [255, 255, 255, 120],
        getLineWidth: 0.5,
        getFillColor: (f: any) => getRiskColor(f.properties.risk_score || 0),
        onClick: (info: any) => {
          const cb = onClickRef.current;
          if (cb && info.object) {
            const zip = info.object.properties?.zip || "";
            const r = riskDataRef.current[zip];
            // pass the whole zone payload (inputs, official indices, percentile...) like the county overlay
            cb(`ZIP ${zip}`, {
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
