import { useEffect, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { CircleNotch } from "@phosphor-icons/react";
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
  AreaChart, Area,
} from "recharts";
import { apiFetch } from "../services/api";
import { fetchOpenMeteo } from "../lib/openMeteoCache";

interface DayData {
  day: string;
  risk: number;
  temperature: number;
  humidity: number;
  wind: number;
}

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

type ApiZoneKey = "county" | "zip" | "neighborhood" | "census_tract";

interface RiskChartProps {
  title: string;
  type?: "line" | "area";
  lat?: number;
  lon?: number;
  // When provided, baseline risk comes from the saved location's cached
  // zone risk so it matches the map + Dashboard badge. When omitted, falls
  // back to LA County (matches the default "showing data for LA" hint).
  locationId?: number;
  // Which zone's risk to use as the baseline. Driven by the map's selector
  // so the chart's day-0 lines up with whichever polygon the user picked.
  zoneKey?: ApiZoneKey;
}

export function RiskChart({ title, type = "line", lat = 34.0522, lon = -118.2437, locationId, zoneKey = "county" }: RiskChartProps) {
  const [data, setData] = useState<DayData[]>([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    async function fetchForecast() {
      setLoading(true);
      setFailed(false);
      try {
        // PARALLEL: Open-Meteo 7-day forecast + cached county risk for the
        // baseline. Day-0 of the chart should equal what the map and badge
        // show for the same county (no more /predict drift). Per-day
        // variation is layered on from the weather forecast as before.
        const url =
          `https://api.open-meteo.com/v1/forecast` +
          `?latitude=${lat}&longitude=${lon}` +
          `&daily=temperature_2m_max,relative_humidity_2m_mean,wind_speed_10m_max` +
          `&temperature_unit=fahrenheit&wind_speed_unit=mph` +
          `&timezone=auto&forecast_days=7`;

        const baselinePromise: Promise<number | null> = (async () => {
          try {
            if (locationId && locationId > 0) {
              const r = await apiFetch(`/me/locations/${locationId}/risk-by-all-zones`);
              if (!r.ok) return null;
              const j = await r.json();
              const pct = j?.[zoneKey]?.risk_pct;
              return typeof pct === "number" ? pct / 100 : null;
            }
            // Default LA case — county-only fallback (we don't know which
            // ZIP/neighborhood/tract the user is "in" without a saved point).
            const r = await apiFetch("/research/risk-by-county");
            if (!r.ok) return null;
            const j = await r.json();
            const s = j?.counties?.["Los Angeles"]?.risk_score;
            return typeof s === "number" ? s : null;
          } catch { return null; }
        })();

        const [forecastRes, baseRisk] = await Promise.all([
          // Bounded wait so a hung Open-Meteo request ends in the error state, not an endless spinner.
          Promise.race([
            fetchOpenMeteo<any>(url),
            new Promise<never>((_, reject) => setTimeout(() => reject(new Error("Open-Meteo timeout")), 15000)),
          ]),
          baselinePromise,
        ]);

        if (forecastRes.daily) {
          const days: DayData[] = [];
          for (let i = 0; i < 7; i++) {
            // "YYYY-MM-DD" alone parses as UTC midnight, i.e. the previous day in Pacific time.
            const date = new Date(`${forecastRes.daily.time[i]}T12:00`);
            const temp = forecastRes.daily.temperature_2m_max[i];
            const hum = forecastRes.daily.relative_humidity_2m_mean[i];
            const wind = forecastRes.daily.wind_speed_10m_max[i];

            // Use the ML base risk if we got it; otherwise fall back to a
            // weather-only heuristic so the chart still renders during outages.
            // The model emits a probability in [0,1] — ×10 puts it on the
            // familiar 0–10 "rate it" scale that the y-axis renders.
            let risk = baseRisk !== null
              ? baseRisk * 10
              : Math.max(0, Math.min(10,
                  ((temp - 60) / 20 + (30 - hum) / 30 + wind / 40) * 4));

            // Per-day adjustment from local weather variation.
            // Coefficient is sized for the 0–10 range (was 0.5 on the old 0–5 range).
            const weatherFactor = ((temp - 70) / 30 + (50 - hum) / 50 + wind / 50);
            const adjustedRisk = Math.max(0, Math.min(10, risk + weatherFactor));

            days.push({
              day: DAYS[date.getDay()],
              risk: Math.round(adjustedRisk * 10) / 10,
              temperature: Math.round(temp),
              humidity: Math.round(hum),
              wind: Math.round(wind),
            });
          }
          setData(days);
        }
      } catch {
        // No forecast: show an error instead of a fabricated all-zero line.
        setData([]);
        setFailed(true);
      }
      setLoading(false);
    }
    fetchForecast();
  }, [lat, lon, locationId, zoneKey]);

  const CustomTooltip = ({ active, payload, label }: any) => {
    if (active && payload && payload.length) {
      return (
        <div className="bg-background border rounded-lg shadow-lg p-3">
          <p className="font-medium">{label}</p>
          <p className="text-sm text-red-600">Risk (0–10): {payload[0].value}</p>
          <p className="text-sm text-orange-600">Temperature: {payload[0].payload.temperature}°F</p>
          <p className="text-sm text-blue-600">Humidity: {payload[0].payload.humidity}%</p>
          <p className="text-sm text-purple-600">Wind: {payload[0].payload.wind} mph</p>
        </div>
      );
    }
    return null;
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          {title}
          {loading && <CircleNotch className="h-4 w-4 animate-spin text-muted-foreground" />}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <p className="text-sm text-muted-foreground mb-3">
          Daily wildfire risk for the next 7 days on a 0 to 10 scale. Higher means hotter, drier or windier days on top of local conditions.
        </p>
        {failed ? (
          <div className="flex items-center justify-center text-center text-sm text-muted-foreground border rounded-md px-4" style={{ height: 300 }}>
            The forecast could not be loaded right now. Try again in a few minutes.
          </div>
        ) : (
        <ResponsiveContainer width="100%" height={300}>
          {type === "area" ? (
            <AreaChart data={data}>
              <CartesianGrid strokeDasharray="3 3" className="stroke-muted" />
              <XAxis dataKey="day" className="text-xs" tick={{ fontSize: 12 }} />
              <YAxis domain={[0, 10]} className="text-xs" tick={{ fontSize: 12 }} />
              <Tooltip content={<CustomTooltip />} />
              <Area type="monotone" dataKey="risk" stroke="#ef4444" fill="#fecaca" strokeWidth={2} />
            </AreaChart>
          ) : (
            <LineChart data={data}>
              <CartesianGrid strokeDasharray="3 3" className="stroke-muted" />
              <XAxis dataKey="day" className="text-xs" tick={{ fontSize: 12 }} />
              <YAxis domain={[0, 10]} className="text-xs" tick={{ fontSize: 12 }} />
              <Tooltip content={<CustomTooltip />} />
              <Line type="monotone" dataKey="risk" stroke="#ef4444" strokeWidth={3}
                dot={{ fill: "#ef4444", strokeWidth: 2, r: 4 }}
                activeDot={{ r: 6, stroke: "#ef4444", strokeWidth: 2 }}
              />
            </LineChart>
          )}
        </ResponsiveContainer>
        )}

        <details className="mt-4 text-xs text-muted-foreground leading-relaxed">
          <summary className="cursor-pointer font-medium text-foreground" style={{ paddingBlock: 14 }}>
            How this forecast is calculated
          </summary>
          <div className="space-y-2">
          <p>
            <span className="font-medium text-foreground">The model.</span>{" "}
            A baseline risk for this location is produced by FireScope's calibrated machine-learning
            model (a gradient-boosted model with built-in physical constraints, six inputs: vegetation
            greenness, temperature, wind, humidity, elevation, and the Keetch-Byram drought index). That baseline is then nudged up or down
            for each of the next 7 days using the local Open-Meteo weather forecast: hotter, drier,
            and windier days push the line higher.
          </p>
          <p>
            <span className="font-medium text-foreground">Why it's on a 0–10 scale.</span>{" "}
            The model emits a probability between 0 and 1. The chart multiplies by 10 so the line
            reads on the familiar 0–10 "rate it" scale and small day-to-day shifts in the forecast
            are easy to see. This is a display scale only; it isn't tied to the Low to Extreme
            labels used on the risk maps.
          </p>
          <p>
            <span className="font-medium text-foreground">Reading the line.</span>{" "}
            A flat or low line (≲ 4) means the location's underlying conditions are mild and the
            week's weather isn't expected to make things worse. A line trending upward (≳ 6) means
            the forecast is loading on heat, low humidity, or wind on top of an already dry,
            high-vegetation, or drought-stressed location; the days at the top of the curve are
            the days to watch.
          </p>
          </div>
        </details>
      </CardContent>
    </Card>
  );
}
