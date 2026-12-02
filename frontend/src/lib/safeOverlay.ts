// GoogleMapsOverlay that ignores a late onAdd. Google calls onAdd asynchronously after setMap(map); if the overlay
// was removed first (setMap(null) on unmount, e.g. switching the zone level before the map finished loading),
// deck.gl's onAdd ran with a null map and threw "Cannot read properties of null (reading 'addListener')".
// Likewise a draw can arrive after the map's container is gone (page reload / unmount): deck.gl reads
// map.getDiv().firstChild and threw "Cannot read properties of undefined (reading 'firstChild')"; skip that draw.
import { GoogleMapsOverlay } from '@deck.gl/google-maps';

export class SafeGoogleMapsOverlay extends GoogleMapsOverlay {
  _onAdd() {
    if (!(this as any)._map) return;
    super._onAdd();
  }
  _onDrawRaster() {
    if (!(this as any)._map?.getDiv?.()?.firstChild) return;
    super._onDrawRaster();
  }
}
