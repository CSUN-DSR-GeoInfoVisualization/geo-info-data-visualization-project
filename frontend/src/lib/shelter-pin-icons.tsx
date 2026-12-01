import { renderToStaticMarkup } from "react-dom/server";
import { Bank, Buildings, HouseLine, PersonSimpleRun, type Icon } from "@phosphor-icons/react";

/**
 * Shelter map pins are deck.gl IconLayer SVG data URLs, so the Phosphor Duotone
 * glyphs are rendered to static SVG markup once and nested inside the pin circle.
 * Same icons as the React legends (shelter-evac-legend, map-legend).
 */
const SHELTER_ICONS: Record<string, Icon> = {
  EVAC: PersonSimpleRun, // evacuation shelter
  POST: HouseLine,       // post-impact shelter
  BOTH: Bank,            // both uses
};

const cache = new Map<string, string>();

/** Duotone glyph SVG for a facility_usage_code, white, `size` px square. */
export function shelterGlyphSvg(usageCode: string, size: number): string {
  const key = `${(usageCode || "").toUpperCase()}:${size}`;
  let svg = cache.get(key);
  if (!svg) {
    const Glyph = SHELTER_ICONS[(usageCode || "").toUpperCase()] ?? Buildings;
    svg = renderToStaticMarkup(<Glyph size={size} color="white" weight="duotone" />);
    cache.set(key, svg);
  }
  return svg;
}

/** Circle pin with the glyph centred, as one standalone SVG document string. */
export function shelterPinSvg(usageCode: string, fill: string, size: number, radius: number, glyph: number): string {
  const off = (size - glyph) / 2;
  return (
    `<svg width="${size}" height="${size}" xmlns="http://www.w3.org/2000/svg">` +
    `<circle cx="${size / 2}" cy="${size / 2}" r="${radius}" fill="${fill}" stroke="white" stroke-width="2"/>` +
    `<g transform="translate(${off},${off})">${shelterGlyphSvg(usageCode, glyph)}</g>` +
    `</svg>`
  );
}
