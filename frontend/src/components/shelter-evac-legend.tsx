import { ShieldWarning, Fire, Buildings, PersonSimpleRun, HouseLine, Bank } from "@phosphor-icons/react";

/**
 * Shared legend for any page that renders FireScope shelter + evacuation
 * imagery (Shelters & Evacuation, Research page). Single source of visual
 * truth so the same colors / icons mean the same thing everywhere.
 *
 * Pass `variant="compact"` for the dashboard sidebar; default is the full
 * card used on the actual map pages.
 *
 * Colors match the deck.gl layers in evacuation-routes.tsx exactly. Styles are
 * inline because the precompiled Tailwind CSS has no zinc-* text colors,
 * font-semibold, uppercase or arbitrary-value classes.
 */
interface ShelterEvacLegendProps {
  variant?: "default" | "compact";
  showShelters?: boolean;
  showEvacZones?: boolean;
}

const SHELTER_ICON_OPEN = "#16a34a";    // green-600
const SHELTER_ICON_CLOSED = "#9ca3af";  // zinc-400
const EVAC_ORDER = "#dc2626";           // red-600, matches the zone layer
const EVAC_WARNING = "#f97316";         // orange-500, matches the zone layer
const EVAC_ADVISORY = "#facc15";        // yellow-400, matches the zone layer
const EVAC_SHELTER_IN_PLACE = "#9333ea"; // purple-600, matches the zone layer

const TEXT = "#334155";
const HEADING = "#0f172a";
const SUB = "#475569";

export function ShelterEvacLegend({
  variant = "default",
  showShelters = true,
  showEvacZones = true,
}: ShelterEvacLegendProps) {
  const compact = variant === "compact";

  return (
    <div
      className={compact ? "text-xs space-y-1" : "bg-white/95 border rounded-lg shadow-sm p-3 text-xs space-y-2"}
      style={{ color: TEXT, ...(compact ? {} : { maxWidth: 220, borderColor: "#e2e8f0" }) }}
    >
      {!compact && <div className="font-bold" style={{ color: HEADING, fontSize: 12 }}>Map key</div>}

      {showEvacZones && (
        <div className={compact ? "" : "space-y-1.5"}>
          {!compact && <div className="font-medium" style={{ color: SUB }}>Evacuation zones</div>}
          <LegendRow swatchColor={EVAC_ORDER}            icon={<ShieldWarning className="h-3 w-3 text-white" />} label="Order: leave now" />
          <LegendRow swatchColor={EVAC_WARNING}          icon={<ShieldWarning className="h-3 w-3 text-white" />} label="Warning: be ready to leave" />
          <LegendRow swatchColor={EVAC_SHELTER_IN_PLACE} icon={<ShieldWarning className="h-3 w-3 text-white" />} label="Shelter in place: stay indoors" />
          <LegendRow swatchColor={EVAC_ADVISORY}         icon={<ShieldWarning className="h-3 w-3 text-white" />} label="Advisory" />
        </div>
      )}

      {showShelters && (
        <div className={compact ? "" : "space-y-1.5"}>
          {!compact && <div className="font-medium" style={{ color: SUB }}>Open shelters</div>}
          <LegendRow swatchColor="rgb(59, 130, 246)" icon={<PersonSimpleRun className="h-3 w-3 text-white" />} label="Evacuation shelter" />
          <LegendRow swatchColor="rgb(34, 197, 94)"  icon={<HouseLine className="h-3 w-3 text-white" />} label="Post-impact shelter" />
          <LegendRow swatchColor="rgb(147, 51, 234)" icon={<Bank className="h-3 w-3 text-white" />} label="Both uses" />
          {!compact && <LegendRow swatchColor="#dc2626" icon={<Fire className="h-3 w-3 text-white" />}    label="Active fire area" />}
          {!compact && <LegendRow swatchColor="#9ca3af" icon={<Buildings className="h-3 w-3 text-white" />} label="Other facility" />}
        </div>
      )}
    </div>
  );
}

function LegendRow({ swatchColor, icon, label }: { swatchColor: string; icon: React.ReactNode; label: string }) {
  return (
    <div className="flex items-center gap-2">
      <span
        className="inline-flex h-4 w-4 items-center justify-center rounded-sm shrink-0"
        style={{ background: swatchColor }}
        aria-hidden="true"
      >
        {icon}
      </span>
      <span>{label}</span>
    </div>
  );
}

/** Color constants exported so layer code stays in sync with the legend. */
export const SHELTER_EVAC_COLORS = {
  SHELTER_ICON_OPEN,
  SHELTER_ICON_CLOSED,
  EVAC_ORDER,
  EVAC_WARNING,
  EVAC_ADVISORY,
  EVAC_SHELTER_IN_PLACE,
} as const;
