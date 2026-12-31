import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { Newspaper, Clock, ArrowSquareOut, Warning, Fire, Shield, BookOpen, MagnifyingGlass, CircleNotch } from "@phosphor-icons/react";
import { Card, CardContent, CardHeader } from "./ui/card";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Alert, AlertDescription } from "./ui/alert";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "./ui/dropdown-menu";
import {
  fetchNews,
  isCurrentBreaking,
  EXTERNAL_SOURCE_LINKS,
  SOURCE_BUCKET_COPY,
  TRUSTED_SOURCE_HOME,
  type NewsArticleDTO,
  type TabCategory,
} from "../services/newsApi";

function daysAgo(n: number): string {
  return new Date(Date.now() - n * 24 * 60 * 60 * 1000).toISOString();
}

const FALLBACK_NEWS: NewsArticleDTO[] = [
  {
    id: "fb-1", title: "Red Flag Warning Issued for Southern California", summary: "The National Weather Service has issued a Red Flag Warning for Los Angeles, Ventura, and Santa Barbara counties due to strong Santa Ana winds and critically low humidity. Residents in fire-prone areas are urged to stay alert and have evacuation plans ready.",
    url: "https://www.weather.gov/alerts/", published_at: daysAgo(0), category: "breaking", source_bucket: "nws", source_label: "NWS Los Angeles", is_breaking: true,
  },
  {
    id: "fb-2", title: "CAL FIRE Reports 95% Containment on Creek Fire", summary: "Firefighters have achieved 95% containment on the Creek Fire in Fresno County. The fire burned approximately 3,200 acres before crews established full perimeter control. Evacuation orders have been lifted for most areas.",
    url: "https://www.fire.ca.gov/incidents/", published_at: daysAgo(1), category: "updates", source_bucket: "cal_fire", source_label: "CAL FIRE", is_breaking: false,
  },
  {
    id: "fb-3", title: "New Evacuation Routes Published for San Fernando Valley", summary: "Los Angeles Fire Department has updated evacuation route maps for the San Fernando Valley following recent wildfire activity. Residents can now access interactive maps showing primary and alternative routes.",
    url: "https://lafd.org/", published_at: daysAgo(2), category: "safety", source_bucket: "local_fire", source_label: "LAFD", is_breaking: false,
  },
  {
    id: "fb-4", title: "Fire Season Outlook: Above-Average Risk Through October", summary: "NOAA's seasonal outlook predicts above-average wildfire risk for California through October due to persistent drought conditions and forecast wind events. Agencies are pre-positioning resources across high-risk areas.",
    url: "https://www.weather.gov/alerts/", published_at: daysAgo(3), category: "research", source_bucket: "nws", source_label: "NOAA", is_breaking: false,
  },
  {
    id: "fb-5", title: "Brush Fire Contained in Malibu Hills", summary: "A 50-acre brush fire in the Malibu Hills area has been fully contained. No structures were damaged and no injuries were reported. LA County Fire credits early air response for the quick containment.",
    url: "https://www.fire.ca.gov/incidents/", published_at: daysAgo(5), category: "updates", source_bucket: "cal_fire", source_label: "CAL FIRE", is_breaking: false,
  },
  {
    id: "fb-6", title: "Cal OES Activates Emergency Operations for Heat Wave", summary: "The California Governor's Office of Emergency Services has activated its State Operations Center in response to an extreme heat wave affecting inland valleys. Cooling centers have been opened across affected counties.",
    url: "https://www.news.caloes.ca.gov/", published_at: daysAgo(8), category: "breaking", source_bucket: "emergency", source_label: "Cal OES", is_breaking: false,
  },
  {
    id: "fb-7", title: "USFS Study: Post-Fire Vegetation Recovery in Sierra Nevada", summary: "A new U.S. Forest Service study examines vegetation recovery patterns in areas burned during the 2020-2023 fire seasons. Findings suggest that managed forests show significantly faster recovery than unmanaged areas.",
    url: "https://www.fs.usda.gov/", published_at: daysAgo(12), category: "research", source_bucket: "nws", source_label: "USFS Research", is_breaking: false,
  },
  {
    id: "fb-8", title: "Defensible Space Inspections Begin in High-Risk Zones", summary: "Fire departments across Southern California have begun annual defensible space inspections. Property owners in Very High Fire Hazard Severity Zones must maintain 100 feet of defensible space around structures.",
    url: "https://lafd.org/", published_at: daysAgo(15), category: "safety", source_bucket: "local_fire", source_label: "LA County Fire", is_breaking: false,
  },
];

function formatRelativeTime(iso: string): string {
  const then = new Date(iso).getTime();
  const now = Date.now();
  const sec = Math.round((now - then) / 1000);
  if (sec < 60) return "just now";
  const min = Math.floor(sec / 60);
  if (min < 60) return `${min} min ago`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr} hour${hr === 1 ? "" : "s"} ago`;
  const day = Math.floor(hr / 24);
  if (day < 7) return `${day} day${day === 1 ? "" : "s"} ago`;
  return new Date(iso).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "America/Los_Angeles",
  });
}

// Exact publish time, always Pacific and 24-hour (site convention).
function formatPacific(iso: string): string {
  return (
    new Date(iso).toLocaleString("en-US", {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
      timeZone: "America/Los_Angeles",
    }) + " PT"
  );
}

// The precompiled Tailwind CSS (src/index.css) has no line-clamp-N, sm:*, font-semibold,
// scroll-mt-* or amber utilities, so those are inline styles here.
const clampLines = (n: number): CSSProperties => ({
  display: "-webkit-box",
  WebkitLineClamp: n,
  WebkitBoxOrient: "vertical",
  overflow: "hidden",
});
const TAP: CSSProperties = { minHeight: 44 };
const SEMIBOLD: CSSProperties = { fontWeight: 600 };
const LONG_SUMMARY = 280;

const TRUSTED_GRID_BUCKETS = [
  "cal_fire",
  "nws",
  "local_fire",
  "emergency",
] as const;

export function FireNews() {
  const [selectedCategory, setSelectedCategory] = useState<"all" | TabCategory>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [items, setItems] = useState<NewsArticleDTO[]>([]);
  const [hasMoreToLoad, setHasMoreToLoad] = useState(false);
  const [loadingRecent, setLoadingRecent] = useState(true);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [usingFallback, setUsingFallback] = useState(false);
  const [showOlder, setShowOlder] = useState(false);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const deepLinkDone = useRef(false);

  const loadRecent = useCallback(async () => {
    setLoadingRecent(true);
    setError(null);
    setItems([]);
    setUsingFallback(false);
    try {
      const data = await fetchNews("recent", selectedCategory, { offset: 0 });
      setItems(data.items);
      setHasMoreToLoad(data.has_more);
      if (data.has_more) {
        // the rest of the last 30 days in ONE background request, so "Load last 30 days" is instant
        fetchNews("recent", selectedCategory, { offset: data.items.length, limit: 500 }).then((more) => {
          setItems((prev) => {
            const ids = new Set(prev.map((x) => x.id));
            return [...prev, ...more.items.filter((x) => !ids.has(x.id))];
          });
          setHasMoreToLoad(more.has_more);
        }, () => { /* the button still loads it on demand */ });
      }
    } catch {
      setUsingFallback(true);
      setItems(FALLBACK_NEWS.filter(
        (a) => selectedCategory === "all" || a.category === selectedCategory
      ));
      setHasMoreToLoad(false);
    } finally {
      setLoadingRecent(false);
    }
  }, [selectedCategory]);

  useEffect(() => {
    loadRecent();
  }, [loadRecent]);

  // Deep-link to a specific article via `#article-<id>` (set by breaking-news
  // alert emails). Wait until the relevant card has rendered, then scroll it
  // into view once and outline it so the user can find it.
  useEffect(() => {
    if (typeof window === "undefined" || deepLinkDone.current) return;
    const hash = window.location.hash;
    if (!hash.startsWith("#article-")) return;
    if (items.length === 0) return; // wait for the list to render
    const id = hash.slice("#article-".length);
    const el = document.getElementById(`article-${id}`);
    if (!el) {
      // Articles 7+ days old are collapsed by default; open them so the card renders.
      if (!showOlder && items.some((a) => a.id === id)) setShowOlder(true);
      return;
    }
    deepLinkDone.current = true;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
    el.style.outline = "3px solid #dc2626";
    el.style.outlineOffset = "2px";
    const clear = () => {
      el.style.outline = "";
      el.style.outlineOffset = "";
    };
    const t = setTimeout(clear, 4000);
    return () => {
      clearTimeout(t);
      clear();
    };
  }, [items, showOlder]);

  const loadOlder = useCallback(async () => {
    if (!hasMoreToLoad) return;
    setLoadingOlder(true);
    setError(null);
    try {
      const data = await fetchNews("recent", selectedCategory, {
        offset: items.length,
        limit: 500,
      });
      setItems((prev) => {
        const ids = new Set(prev.map((x) => x.id));
        const merged = [...prev];
        for (const item of data.items) {
          if (!ids.has(item.id)) {
            ids.add(item.id);
            merged.push(item);
          }
        }
        return merged;
      });
      setHasMoreToLoad(data.has_more);
    } catch {
      // The raw response body can be an HTML error page; show a plain, actionable message.
      setError("Couldn't load older articles. Check your connection, then press Load more to try again.");
    } finally {
      setLoadingOlder(false);
    }
  }, [selectedCategory, hasMoreToLoad, items.length]);

  const categories = [
    { id: "all" as const, label: "All News", icon: Newspaper },
    { id: "breaking" as const, label: "Breaking", icon: Warning },
    { id: "updates" as const, label: "Updates", icon: Fire },
    { id: "safety" as const, label: "Safety", icon: Shield },
    { id: "research" as const, label: "Research", icon: BookOpen },
  ];

  const filteredArticles = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (article) =>
        article.title.toLowerCase().includes(q) ||
        article.summary.toLowerCase().includes(q) ||
        article.source_label.toLowerCase().includes(q)
    );
  }, [items, searchQuery]);

  const getCategoryBadge = (category: TabCategory) => {
    const configs: Record<TabCategory, { label: string; className: string }> = {
      breaking: { label: "Breaking", className: "bg-red-100 text-red-800 border-red-200" },
      updates: { label: "Updates", className: "bg-orange-100 text-orange-800 border-orange-200" },
      safety: { label: "Safety", className: "bg-green-100 text-green-800 border-green-200" },
      research: { label: "Research", className: "bg-purple-100 text-purple-800 border-purple-200" },
    };
    const config = configs[category];
    return (
      <Badge variant="outline" className={config.className}>
        {config.label}
      </Badge>
    );
  };

  const now = Date.now();
  const SEVEN_DAYS = 7 * 24 * 60 * 60 * 1000;
  // Research and Safety are ranked by relevance to FireScope on the server, not by date (2026-12-01)
  const ranked = selectedCategory === "research" || selectedCategory === "safety";

  const breakingNews = filteredArticles.filter((a) => isCurrentBreaking(a));

  const importantRecent = filteredArticles.filter((a) => {
    const age = now - new Date(a.published_at).getTime();
    return age < SEVEN_DAYS && (a.is_breaking || a.category === "breaking");
  });

  const last7Days = filteredArticles.filter((a) => {
    const age = now - new Date(a.published_at).getTime();
    return age < SEVEN_DAYS && !a.is_breaking && a.category !== "breaking";
  });

  const olderArticles = filteredArticles.filter((a) => {
    const age = now - new Date(a.published_at).getTime();
    return age >= SEVEN_DAYS;
  });

  // Source + further-coverage links, shared by the breaking banner and each card.
  // Each link is a 44px-tall tap target; spacing replaces the old "|" separators.
  const renderSourceLinks = (article: NewsArticleDTO, withCalFire: boolean) => {
    const q = encodeURIComponent(article.title);
    const links = [
      { label: "Google News", href: `https://news.google.com/search?q=${q}` },
      { label: "AP News", href: `https://apnews.com/search#?q=${q}` },
      ...(withCalFire ? [{ label: "CAL FIRE incidents", href: "https://www.fire.ca.gov/incidents/" }] : []),
    ];
    const linkClass = "inline-flex items-center text-sm text-blue-600 hover:underline";
    return (
      <div className="flex flex-wrap items-center" style={{ columnGap: 16 }}>
        {article.url ? (
          <a href={article.url} target="_blank" rel="noopener noreferrer" className={`${linkClass} font-medium`} style={TAP}>
            Read the original source
          </a>
        ) : (
          <span className="text-sm font-medium" style={{ color: "#92400e" }}>
            No news coverage yet; the fire is active
          </span>
        )}
        {links.map((link) => (
          <a key={link.label} href={link.href} target="_blank" rel="noopener noreferrer" className={linkClass} style={TAP}>
            {link.label}
          </a>
        ))}
      </div>
    );
  };

  const renderArticleCard = (article: NewsArticleDTO) => {
    const bucket = SOURCE_BUCKET_COPY[article.source_bucket] ?? SOURCE_BUCKET_COPY.emergency;
    const isLong = article.summary.length > LONG_SUMMARY;
    const isOpen = expanded.has(article.id);
    const summaryId = `summary-${article.id}`;
    return (
      <Card
        key={article.id}
        id={`article-${article.id}`}
        className={article.is_breaking ? "border-red-200 bg-red-50/30" : ""}
        style={{ scrollMarginTop: 88 }}
      >
        <CardHeader>
          <div className="min-w-0">
            <div className="flex items-center gap-2 mb-2 flex-wrap">
              {getCategoryBadge(article.category)}
              {article.is_fallback && (
                <Badge variant="outline" className="text-xs" style={{ borderColor: "#fcd34d", background: "#fffbeb" }} title="Found by web search, not posted by an agency">Web discovery</Badge>
              )}
              {article.is_breaking && article.category !== "breaking" && (
                <Badge className="bg-red-100 text-red-800 border-red-200">Breaking</Badge>
              )}
            </div>
            <h3 className="text-xl font-medium mb-2" style={{ lineHeight: 1.3, overflowWrap: "anywhere" }}>
              {article.title}
            </h3>
            <div className="flex flex-wrap items-center text-sm text-muted-foreground" style={{ columnGap: 16, rowGap: 4 }}>
              <span className="flex items-center gap-1">
                <Clock className="h-4 w-4 shrink-0" aria-hidden="true" />
                <time dateTime={article.published_at}>
                  {article.evergreen ? "Guide" : `${formatRelativeTime(article.published_at)} · ${formatPacific(article.published_at)}`}
                </time>
              </span>
              <span>
                {bucket.title}
                {article.source_label && article.source_label !== bucket.title ? ` · ${article.source_label}` : ""}
              </span>
            </div>
            <p className="text-xs text-muted-foreground mt-1">{bucket.subtitle}</p>
          </div>
        </CardHeader>
        <CardContent>
          <p
            id={summaryId}
            className="text-muted-foreground"
            style={{ maxWidth: "75ch", overflowWrap: "anywhere", ...(isLong && !isOpen ? clampLines(4) : {}) }}
          >
            {article.summary}
          </p>
          {isLong && (
            <button
              type="button"
              className="text-sm font-medium text-blue-600 hover:underline"
              style={TAP}
              aria-expanded={isOpen}
              aria-controls={summaryId}
              onClick={() =>
                setExpanded((prev) => {
                  const next = new Set(prev);
                  if (next.has(article.id)) next.delete(article.id);
                  else next.add(article.id);
                  return next;
                })
              }
            >
              {isOpen ? "Show less" : "Show full notice"}
            </button>
          )}
          <div className="mt-3">
            <p className="text-xs text-muted-foreground font-medium">
              Source type: {article.source_bucket === "cal_fire" ? "State fire agency"
                : article.source_bucket === "nws" ? "Weather service"
                : article.source_bucket === "emergency" ? "Emergency services"
                : article.source_bucket === "web_discovery" ? "Web search"
                : "Local fire department"}
            </p>
            {renderSourceLinks(article, true)}
          </div>
        </CardContent>
      </Card>
    );
  };

  const emptyAfterFilters =
    !loadingRecent && filteredArticles.length === 0 && items.length > 0;

  const showArticleList =
    !loadingRecent && (items.length > 0 || hasMoreToLoad || error);

  return (
    <div className="space-y-8">
      <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold mb-2">Fire News & Updates</h1>
          <p className="text-muted-foreground" style={{ maxWidth: "75ch" }}>
            Warnings and updates from CAL FIRE, the National Weather Service, Cal OES and local fire
            departments. Breaking news first, then the past 7 days. Times are Pacific.
          </p>
        </div>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="outline" type="button" style={TAP}>
              <ArrowSquareOut className="h-4 w-4 shrink-0" />
              Official agency sites
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" style={{ minWidth: "14rem" }}>
            {EXTERNAL_SOURCE_LINKS.map((link) => (
              <DropdownMenuItem key={link.href} asChild>
                <a href={link.href} target="_blank" rel="noopener noreferrer" className="cursor-pointer">
                  <ArrowSquareOut className="h-4 w-4" />
                  {link.label}
                </a>
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {usingFallback && (
        <Alert style={{ borderColor: "#fde68a", background: "#fffbeb" }}>
          <Warning className="h-4 w-4" style={{ color: "#b45309" }} />
          <AlertDescription style={{ color: "#92400e" }}>
            <strong>Live news is unavailable right now, so these are sample articles, not real events.</strong>{" "}
            For current warnings, use the official agency sites above, or reload this page to try again.
          </AlertDescription>
        </Alert>
      )}

      {/* Sample data never gets the "Live" banner: a fake breaking warning would mislead. */}
      {breakingNews.length > 0 && !usingFallback && (
        <Alert className="border-red-200 bg-red-50">
          <Warning className="h-4 w-4" />
          <AlertDescription>
            <div className="flex items-start justify-between gap-2 w-full">
              <div className="min-w-0 flex-1">
                <p className="text-foreground" style={{ overflowWrap: "anywhere" }}>
                  <strong>Breaking:</strong> {breakingNews[0].title}
                </p>
                {breakingNews[0].summary?.trim() ? (
                  <p className="mt-2 text-sm text-foreground" style={{ ...clampLines(3), maxWidth: "75ch", overflowWrap: "anywhere" }}>
                    {breakingNews[0].summary}
                  </p>
                ) : null}
                <div className="mt-1">{renderSourceLinks(breakingNews[0], false)}</div>
              </div>
              <Badge className="bg-red-100 text-red-800 border-red-200 shrink-0">Live</Badge>
            </div>
          </AlertDescription>
        </Alert>
      )}

      <Card>
        <CardContent className="pt-6">
          <div className="flex flex-col md:flex-row gap-4">
            <div className="relative flex-1">
              <MagnifyingGlass className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-muted-foreground pointer-events-none" />
              <Input
                type="search"
                aria-label="Search loaded articles by title, text or source"
                placeholder="Search titles, text or source"
                className="pl-10"
                style={TAP}
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
            </div>
            <div className="flex gap-2 flex-wrap" role="group" aria-label="Filter by category">
              {categories.map((category) => {
                const Icon = category.icon;
                return (
                  <Button
                    key={category.id}
                    variant={selectedCategory === category.id ? "default" : "outline"}
                    size="sm"
                    onClick={() => setSelectedCategory(category.id)}
                    className="flex items-center gap-2"
                    style={TAP}
                    aria-pressed={selectedCategory === category.id}
                    type="button"
                  >
                    <Icon className="h-4 w-4" />
                    {category.label}
                  </Button>
                );
              })}
            </div>
          </div>
        </CardContent>
      </Card>

      {loadingRecent ? (
        <div className="flex flex-col items-center gap-3 py-16 text-muted-foreground" role="status">
          <CircleNotch className="h-10 w-10 animate-spin" aria-hidden="true" />
          <p className="text-sm">Loading fire news…</p>
        </div>
      ) : (
        <div className="space-y-6">
          {!loadingRecent && items.length === 0 && !hasMoreToLoad && !error && (
            <Card>
              <CardContent className="pt-6 text-center">
                <Newspaper className="h-12 w-12 text-muted-foreground mx-auto mb-4" />
                <h2 className="text-lg font-medium mb-2">No fire news in the last 30 days</h2>
                <p className="text-muted-foreground">
                  {selectedCategory === "all"
                    ? "No agency has posted a fire warning or update in this period."
                    : "Nothing in this category. Try All News."}
                </p>
              </CardContent>
            </Card>
          )}

          {emptyAfterFilters && (
            <Card>
              <CardContent className="pt-6 text-center">
                <Newspaper className="h-12 w-12 text-muted-foreground mx-auto mb-4" />
                <h2 className="text-lg font-medium mb-2">No articles match "{searchQuery.trim()}"</h2>
                <p className="text-muted-foreground mb-3">
                  Search only covers articles already loaded on this page.
                </p>
                <Button variant="outline" type="button" style={TAP} onClick={() => setSearchQuery("")}>
                  Clear search
                </Button>
              </CardContent>
            </Card>
          )}

          {showArticleList && ranked && filteredArticles.length > 0 && (
            <div className="space-y-4">
              <div className="flex items-center gap-2">
                <h2 className="text-lg" style={SEMIBOLD}>Most relevant to FireScope</h2>
                <Badge variant="outline" className="text-xs">{filteredArticles.length}</Badge>
              </div>
              <p className="text-sm text-muted-foreground">
                {selectedCategory === "research"
                  ? "Studies and news on wildfire risk prediction, fire danger rating, fire weather and satellite fire detection, most relevant first."
                  : "Evacuation readiness, defensible space, smoke and power shutoff guidance for California, most relevant first."}
              </p>
              {filteredArticles.map((article) => renderArticleCard(article))}
            </div>
          )}

          {showArticleList && !ranked && importantRecent.length > 0 && (
            <div className="space-y-4">
              <div className="flex items-center gap-2">
                <div className="rounded-lg bg-red-100" style={{ padding: 6 }}>
                  <Warning className="h-4 w-4 text-red-600" aria-hidden="true" />
                </div>
                <h2 className="text-lg" style={SEMIBOLD}>Breaking, past 7 days</h2>
                <Badge variant="outline" className="bg-red-50 border-red-200 text-xs" style={{ color: "#b91c1c" }}>
                  {importantRecent.length}
                </Badge>
              </div>
              {importantRecent.map((article) => renderArticleCard(article))}
            </div>
          )}

          {showArticleList && !ranked && last7Days.length > 0 && (
            <div className="space-y-4">
              <div className="flex items-center gap-2">
                <div className="rounded-lg bg-blue-100" style={{ padding: 6 }}>
                  <Clock className="h-4 w-4 text-blue-600" aria-hidden="true" />
                </div>
                <h2 className="text-lg" style={SEMIBOLD}>Other updates, past 7 days</h2>
                <Badge variant="outline" className="text-xs">
                  {last7Days.length}
                </Badge>
              </div>
              {last7Days.map((article) => renderArticleCard(article))}
            </div>
          )}

          {showArticleList && !ranked && (olderArticles.length > 0 || hasMoreToLoad) && (
            <div className="space-y-4">
              {!showOlder ? (
                <div className="text-center border rounded-xl bg-muted/30" style={{ padding: "24px 16px" }}>
                  <p className="text-sm text-muted-foreground mb-3">
                    {olderArticles.length > 0
                      ? `${olderArticles.length} older article${olderArticles.length === 1 ? "" : "s"} (7 to 30 days old) hidden`
                      : "Articles from 7 to 30 days ago are not loaded yet"}
                  </p>
                  <Button
                    variant="outline"
                    type="button"
                    style={TAP}
                    onClick={() => {
                      setShowOlder(true);
                      if (hasMoreToLoad) void loadOlder();
                    }}
                  >
                    <Clock className="h-4 w-4 mr-2" />
                    Load last 30 days
                  </Button>
                </div>
              ) : (
                <>
                  <div className="flex items-center gap-2">
                    <div className="rounded-lg bg-gray-100" style={{ padding: 6 }}>
                      <Clock className="h-4 w-4 text-gray-600" aria-hidden="true" />
                    </div>
                    <h2 className="text-lg" style={SEMIBOLD}>7 to 30 days ago</h2>
                    <Badge variant="outline" className="text-xs">
                      {olderArticles.length}
                    </Badge>
                  </div>
                  {olderArticles.map((article) => renderArticleCard(article))}
                  {error && (
                    <Alert variant="destructive" role="alert">
                      <AlertDescription>{error}</AlertDescription>
                    </Alert>
                  )}
                  {hasMoreToLoad && (
                    <div className="text-center" style={{ paddingTop: 8 }}>
                      <Button
                        variant="outline"
                        type="button"
                        style={TAP}
                        onClick={() => void loadOlder()}
                        disabled={loadingOlder}
                        aria-busy={loadingOlder}
                      >
                        {loadingOlder ? (
                          <>
                            <CircleNotch className="h-4 w-4 mr-2 animate-spin inline" aria-hidden="true" />
                            Loading…
                          </>
                        ) : (
                          "Load more"
                        )}
                      </Button>
                    </div>
                  )}
                  {!hasMoreToLoad && !loadingOlder && olderArticles.length === 0 && !error && (
                    <p className="text-sm text-muted-foreground text-center">
                      No articles from 7 to 30 days ago.
                    </p>
                  )}
                </>
              )}
            </div>
          )}

        </div>
      )}

      <Card>
        <CardHeader>
          <h2 className="flex items-center gap-2 text-lg" style={SEMIBOLD}>
            <Newspaper className="h-5 w-5" aria-hidden="true" />
            Where this news comes from
          </h2>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            {TRUSTED_GRID_BUCKETS.map((key) => {
              const s = SOURCE_BUCKET_COPY[key];
              const href = TRUSTED_SOURCE_HOME[key];
              return (
                <a
                  key={key}
                  href={href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-center p-4 border rounded-lg hover:bg-muted transition-colors block"
                >
                  <h3 className="font-medium mb-1">{s.title}</h3>
                  <p className="text-xs text-muted-foreground">{s.subtitle}</p>
                </a>
              );
            })}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
