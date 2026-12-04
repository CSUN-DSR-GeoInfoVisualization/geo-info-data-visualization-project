// NWS Red Flag Warnings / Fire Weather Watches for California, as one line of text beside a map (Risk map, Dashboard,
// Shelter & Evac). The map polygons carry the shape; this line carries the words, so meaning never rests on color alone.
// "down" says unknown, never "none" (the ops-feeds rule).
import { Flag, Warning } from "@phosphor-icons/react";
import type { Feed } from "./ops-feeds";

// NWS hazard colors (same as the map layer): Red Flag Warning deep pink, Fire Weather Watch navajo white.
const SWATCH: Record<string, string> = { "Red Flag Warning": "#ff1493", "Fire Weather Watch": "#ffdead" };

const pst = (iso?: string) =>
  iso ? new Date(iso).toLocaleString("en-US", { timeZone: "America/Los_Angeles", weekday: "short", hour: "2-digit", minute: "2-digit", hour12: false }) + " PST" : "";

export function RedFlagStatus({ feed, error }: { feed: Feed | null; error?: string }) {
  if (!feed && !error) return null; // first load: say nothing rather than flash "none"
  if (error || feed?.status === "down") {
    return (
      <p className="flex items-start gap-2 text-sm text-muted-foreground" role="status">
        <Warning className="h-4 w-4 shrink-0" style={{ marginTop: 2 }} aria-hidden="true" />
        Red Flag Warnings unavailable right now (NWS feed down), so none shown here does not mean none issued.
      </p>
    );
  }
  const alerts = feed!.features;
  if (!alerts.length) {
    return (
      <p className="flex items-start gap-2 text-sm text-muted-foreground" role="status">
        <Flag className="h-4 w-4 shrink-0" style={{ marginTop: 2 }} aria-hidden="true" />
        No Red Flag Warnings or Fire Weather Watches in California now (National Weather Service).
      </p>
    );
  }
  const warnings = alerts.filter((a) => /red flag/i.test(a.event)).length;
  return (
    <div className="rounded-lg border text-sm" role="status" style={{ borderColor: "rgba(255,20,147,0.45)", background: "rgba(255,20,147,0.06)", padding: "10px 12px" }}>
      <p className="flex items-center gap-2 font-semibold">
        <Flag className="h-4 w-4 shrink-0" style={{ color: "#c2006b" }} aria-hidden="true" />
        {warnings ? "Red Flag Warning in effect" : "Fire Weather Watch in effect"}
        {feed!.status === "degraded" && <span className="font-normal text-muted-foreground">· some zone outlines missing from the map</span>}
      </p>
      <ul className="mt-2 space-y-1.5">
        {alerts.map((a) => (
          <li key={a.id ?? a.headline} className="flex items-start gap-2">
            <span className="inline-block h-3 w-3 shrink-0 rounded-sm border" style={{ background: SWATCH[a.event] ?? "#8b0000", marginTop: 4 }} aria-hidden="true" />
            <span>
              <strong className="font-medium">{a.event}</strong>
              {(a.ends || a.expires) && <span className="text-muted-foreground"> until {pst(a.ends || a.expires)}</span>}
              {a.areas && <span className="block text-muted-foreground">{a.areas}</span>}
            </span>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-xs text-muted-foreground">Official NWS product. Always follow it and local fire officials over FireScope.</p>
    </div>
  );
}
