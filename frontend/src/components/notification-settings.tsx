import { useEffect, useId, useState } from "react";
import { BellSlash, BellRinging, Fire, Newspaper, Siren, MapPin, WarningCircle, CheckCircle } from "@phosphor-icons/react";
import { Button } from "./ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "./ui/card";
import { Input } from "./ui/input";
import { Badge } from "./ui/badge";
import { Switch } from "./ui/switch";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "./ui/dialog";
import { apiFetch } from "../services/api";
import { type NotificationPreference } from "../services/AuthService";

// index.css is a precompiled Tailwind snapshot: classes it lacks (font-semibold,
// max-w-2xl, text-red-700, divide-y, ...) silently do nothing, so those values are inline.
const SEMIBOLD = { fontWeight: 600 } as const;
const ERROR_TEXT = { color: "#b91c1c" } as const; // red-700, 6.5:1 on white
const SUCCESS_TEXT = { color: "#047857" } as const; // emerald-700, 5.5:1 on white
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

type NotificationSettingsProps = {
  token: string;
  onNavigateToLocations?: () => void;
};

type Prefs = {
  opted_in: boolean;
  email_enabled: boolean;
  contact_email: string;
  breaking_news_enabled: boolean;
  high_risk_enabled: boolean;
  evacuation_enabled: boolean;
  fire_alerts_enabled: boolean;
};

const DEFAULT_PREFS: Prefs = {
  opted_in: false,
  email_enabled: true,
  contact_email: "",
  breaking_news_enabled: false,
  high_risk_enabled: true,
  evacuation_enabled: true,
  fire_alerts_enabled: false,
};

function fromServer(p: NotificationPreference): Prefs {
  return {
    opted_in: p.opted_in,
    email_enabled: p.email_enabled,
    contact_email: p.contact_email || "",
    breaking_news_enabled: p.breaking_news_enabled,
    high_risk_enabled: p.high_risk_enabled,
    evacuation_enabled: p.evacuation_enabled,
    fire_alerts_enabled: p.fire_alerts_enabled,
  };
}

function formatPacific(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat("en-US", {
    timeZone: "America/Los_Angeles", month: "short", day: "numeric", year: "numeric",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).format(d) + " PT";
}

export function NotificationSettings({ onNavigateToLocations }: NotificationSettingsProps) {
  const [prefs, setPrefs] = useState<Prefs>(DEFAULT_PREFS);
  const [original, setOriginal] = useState<Prefs>(DEFAULT_PREFS);
  const [lastSentAt, setLastSentAt] = useState<string | null>(null);
  const [locationCount, setLocationCount] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [needLocationDialog, setNeedLocationDialog] = useState(false);
  const masterId = useId();
  const emailId = useId();

  // Initial load: prefs + saved location count (gates the location-based channels).
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setLoadError(false);
    Promise.all([
      apiFetch("/me/notifications").then(r => (r.ok ? r.json() : null)).catch(() => null),
      apiFetch("/me/locations").then(r => (r.ok ? r.json() : null)).catch(() => null),
    ]).then(([prefData, locs]) => {
      if (cancelled) return;
      if (prefData && prefData.user_id != null) {
        const p = fromServer(prefData);
        setPrefs(p);
        setOriginal(p);
        setLastSentAt(prefData.last_sent_at ?? null);
      } else {
        // Never show defaults as if they were the user's saved settings:
        // saving them would silently overwrite what is on the server.
        setLoadError(true);
      }
      // Unknown (null) when the request failed, so we don't wrongly claim "no locations".
      setLocationCount(Array.isArray(locs) ? locs.length : null);
      setLoading(false);
    });
    return () => { cancelled = true; };
  }, [reloadKey]);

  const dirty =
    prefs.opted_in !== original.opted_in ||
    prefs.email_enabled !== original.email_enabled ||
    prefs.contact_email !== original.contact_email ||
    prefs.breaking_news_enabled !== original.breaking_news_enabled ||
    prefs.high_risk_enabled !== original.high_risk_enabled ||
    prefs.evacuation_enabled !== original.evacuation_enabled ||
    prefs.fire_alerts_enabled !== original.fire_alerts_enabled;

  const noLocations = locationCount === 0;
  const on = prefs.opted_in && prefs.email_enabled;
  const trimmedEmail = prefs.contact_email.trim();
  const emailInvalid = on && trimmedEmail !== "" && !EMAIL_RE.test(trimmedEmail);

  function update(patch: Partial<Prefs>) {
    setPrefs({ ...prefs, ...patch });
    setMessage(null);
  }

  function tryToggleHighRisk(checked: boolean) {
    if (checked && noLocations) {
      setNeedLocationDialog(true);
      return;
    }
    update({ high_risk_enabled: checked });
  }

  function tryToggleFireAlerts(checked: boolean) {
    // Wildfires-in-your-county requires a saved location to compute the
    // county overlap — same gate as high-risk.
    if (checked && noLocations) {
      setNeedLocationDialog(true);
      return;
    }
    update({ fire_alerts_enabled: checked });
  }

  async function onSave() {
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const res = await apiFetch("/me/notifications", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          opted_in: prefs.opted_in,
          email_enabled: prefs.email_enabled,
          contact_email: trimmedEmail || null,
          breaking_news_enabled: prefs.breaking_news_enabled,
          high_risk_enabled: prefs.high_risk_enabled,
          evacuation_enabled: prefs.evacuation_enabled,
          fire_alerts_enabled: prefs.fire_alerts_enabled,
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.error || `Save failed (HTTP ${res.status})`);
      }
      const body = await res.json();
      const next = fromServer(body);
      setPrefs(next);
      setOriginal(next);
      setMessage("Alert settings saved.");
    } catch (e) {
      setError(
        `${(e instanceof Error ? e.message : "Save failed").replace(/\.$/, "")}. Your changes are still here; try again.`,
      );
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return (
      <div role="status" className="mx-auto py-8 text-center text-muted-foreground" style={{ maxWidth: "42rem" }}>
        Loading alert settings…
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="mx-auto space-y-6" style={{ maxWidth: "42rem" }}>
        <h1 className="text-2xl font-bold">Alert Settings</h1>
        <div role="alert" className="rounded-xl border bg-card p-4 space-y-3">
          <div className="flex items-start gap-2" style={ERROR_TEXT}>
            <WarningCircle className="h-5 w-5 shrink-0" aria-hidden="true" />
            <div>
              <div style={SEMIBOLD}>We couldn't load your alert settings.</div>
              <p className="text-sm text-muted-foreground mt-1">
                Nothing was changed. Your saved settings are still in place on our server.
              </p>
            </div>
          </div>
          <Button onClick={() => setReloadKey(k => k + 1)} style={{ minHeight: 44 }}>
            Try again
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto space-y-6" style={{ maxWidth: "42rem" }}>
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold">Alert Settings</h1>
          <p className="text-muted-foreground mt-1">
            Choose which wildfire emails FireScope sends you. Changes apply after you save.
          </p>
          {lastSentAt && formatPacific(lastSentAt) && (
            <p className="text-sm text-muted-foreground mt-1">
              Last alert emailed: {formatPacific(lastSentAt)}
            </p>
          )}
        </div>
        <Badge
          variant="outline"
          className="px-3 py-1.5 text-sm font-medium"
          style={on
            ? { ...SUCCESS_TEXT, borderColor: "#a7f3d0", backgroundColor: "#ecfdf5" }
            : { color: "#3f3f46", borderColor: "#e4e4e7", backgroundColor: "#fafafa" }}
        >
          {on ? (
            <BellRinging className="h-4 w-4 mr-1" aria-hidden="true" />
          ) : (
            <BellSlash className="h-4 w-4 mr-1" aria-hidden="true" />
          )}
          {on ? "Email alerts on" : "Email alerts off"}
        </Badge>
      </div>

      {/* Master switch + contact email */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base" style={SEMIBOLD}>Email alerts</CardTitle>
          <CardDescription>
            The main switch. Turning it off pauses every alert below; your choices are kept.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex items-center justify-between gap-4">
            <label htmlFor={masterId} className="font-medium cursor-pointer">
              Send me wildfire alerts by email
            </label>
            <SwitchTarget id={masterId}>
              <Switch
                id={masterId}
                checked={on}
                onCheckedChange={(checked) => update({ opted_in: checked, email_enabled: checked })}
              />
            </SwitchTarget>
          </div>

          <div className="space-y-1">
            <label htmlFor={emailId} className="text-sm font-medium block">Send alerts to</label>
            <Input
              id={emailId}
              type="email"
              autoComplete="email"
              inputMode="email"
              placeholder="you@example.com"
              value={prefs.contact_email}
              onChange={(e) => update({ contact_email: e.target.value })}
              disabled={!on}
              aria-invalid={emailInvalid || undefined}
              aria-describedby={`${emailId}-help`}
              style={{ minHeight: 44 }}
            />
            <p id={`${emailId}-help`} className="text-xs" style={emailInvalid ? ERROR_TEXT : undefined}>
              {emailInvalid
                ? "Enter a full email address, like name@example.com, or leave it blank."
                : <span className="text-muted-foreground">Leave blank to use the email on your account.</span>}
            </p>
          </div>
        </CardContent>
      </Card>

      {/* Channels */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base" style={SEMIBOLD}>What to alert me about</CardTitle>
          <CardDescription>
            {on
              ? "Pick the kinds of fire news and risk you want emailed."
              : "Turn on email alerts above to choose these."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <ChannelRow
            first
            icon={<Fire className="h-4 w-4 text-red-500" aria-hidden="true" />}
            title="High fire risk at my saved places"
            summary="Email when fire risk at one of your saved places reaches High or above."
            details="Checked every 30 min. Triggers when any of the 4 zone types (county, ZIP code, city or neighborhood, census tract) reaches High (40%+) on the 5-tier NFDRS scale: Low, Moderate, High, Very High, Extreme. Every email lists all 4 zones."
            checked={prefs.high_risk_enabled && on}
            onChange={tryToggleHighRisk}
            disabled={!on}
            badge={noLocations ? "Needs a saved place" : null}
          />

          <ChannelRow
            icon={<Newspaper className="h-4 w-4 text-orange-600" aria-hidden="true" />}
            title="Breaking fire news"
            summary="Email when a new breaking wildfire story is published."
            details="Checked every hour. Sources: NWS Red Flag Warnings and the GNews wildfire feed."
            checked={prefs.breaking_news_enabled && on}
            onChange={(c) => update({ breaking_news_enabled: c })}
            disabled={!on}
            badge={null}
          />

          <ChannelRow
            icon={<Siren className="h-4 w-4 text-orange-600" aria-hidden="true" />}
            title="Evacuation warnings and orders"
            summary="Email when an evacuation warning or order covers one of your saved places or its county."
            details="Checked every 10 min against active CalOES evacuation zones. The email includes up to 3 of the nearest open shelters."
            checked={prefs.evacuation_enabled && on}
            onChange={(c) => update({ evacuation_enabled: c })}
            disabled={!on}
            badge={null}
          />

          <ChannelRow
            icon={<Fire className="h-4 w-4 text-orange-500" aria-hidden="true" />}
            title="Wildfires in my saved places' counties"
            summary="Email when CAL FIRE reports an active wildfire in a county with one of your saved places, and when it changes."
            details="Checked every 10 min. Updates go out for every 10% of containment, each new 100-acre size bracket, or a status change. One email per county, with a link to the live fire perimeter map."
            checked={prefs.fire_alerts_enabled && on}
            onChange={tryToggleFireAlerts}
            disabled={!on}
            badge={noLocations ? "Needs a saved place" : null}
          />
        </CardContent>
      </Card>

      {/* Save bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="text-sm min-w-0" aria-live="polite">
          {error ? (
            <span role="alert" className="flex items-start gap-1" style={ERROR_TEXT}>
              <WarningCircle className="h-4 w-4 shrink-0 mt-1" aria-hidden="true" /> {error}
            </span>
          ) : message && !dirty ? (
            <span className="flex items-center gap-1" style={SUCCESS_TEXT}>
              <CheckCircle className="h-4 w-4 shrink-0" aria-hidden="true" /> {message}
            </span>
          ) : dirty ? (
            <span className="text-muted-foreground">You have unsaved changes.</span>
          ) : null}
        </div>
        <Button onClick={onSave} disabled={!dirty || saving || emailInvalid} style={{ minHeight: 44 }}>
          {saving ? "Saving…" : "Save changes"}
        </Button>
      </div>

      {/* No-locations dialog (gates the location-based channels) */}
      <Dialog open={needLocationDialog} onOpenChange={setNeedLocationDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <MapPin className="h-5 w-5 text-red-500" aria-hidden="true" /> Add a saved place first
            </DialogTitle>
            <DialogDescription>
              This alert watches the places that matter to you, such as home or work.
              {onNavigateToLocations
                ? " Save at least one place before turning it on."
                : " Open Settings (gear icon, top right), then My Locations, to save one."}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setNeedLocationDialog(false)} style={{ minHeight: 44 }}>
              {onNavigateToLocations ? "Cancel" : "Close"}
            </Button>
            {onNavigateToLocations && (
              <Button
                style={{ minHeight: 44 }}
                onClick={() => {
                  setNeedLocationDialog(false);
                  onNavigateToLocations();
                }}
              >
                Add a place
              </Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// The shared Switch is 32x18 px; this label gives it a 44x44 px tap area
// (WCAG 2.5.8 / HIG) without changing the shared component.
function SwitchTarget({ id, children }: { id: string; children: React.ReactNode }) {
  return (
    <label
      htmlFor={id}
      className="inline-flex items-center justify-center shrink-0 cursor-pointer"
      style={{ minWidth: 44, minHeight: 44, margin: "-13px -6px -13px 0" }}
    >
      {children}
    </label>
  );
}

function ChannelRow(props: {
  icon: React.ReactNode;
  title: string;
  summary: string;
  details: string;
  checked: boolean;
  onChange: (c: boolean) => void;
  disabled?: boolean;
  badge?: string | null;
  first?: boolean;
}) {
  const id = useId();
  return (
    <div
      className={`flex items-start justify-between gap-4 ${props.first ? "" : "border-t"}`}
      style={{ paddingTop: props.first ? 0 : 16, paddingBottom: 16 }}
    >
      <div className="flex gap-3 flex-1 min-w-0">
        <div className="mt-1 rounded-lg bg-muted p-2 shrink-0" style={{ alignSelf: "flex-start" }}>{props.icon}</div>
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <label id={`${id}-title`} htmlFor={id} className="font-medium cursor-pointer">{props.title}</label>
            {props.badge && (
              <Badge variant="outline" className="text-xs text-muted-foreground">
                {props.badge}
              </Badge>
            )}
          </div>
          <p id={`${id}-summary`} className="text-sm mt-1">{props.summary}</p>
          <p id={`${id}-details`} className="text-xs text-muted-foreground mt-1 leading-relaxed">{props.details}</p>
        </div>
      </div>
      <SwitchTarget id={id}>
        <Switch
          id={id}
          checked={props.checked}
          onCheckedChange={props.onChange}
          disabled={props.disabled}
          aria-describedby={`${id}-summary ${id}-details`}
        />
      </SwitchTarget>
    </div>
  );
}
