import { useEffect, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { Alert, AlertDescription } from "./ui/alert";
import { Badge } from "./ui/badge";
import { AlertTriangle, Flame, Wind, Loader2 } from "lucide-react";
import { fetchNews, type NewsArticleDTO } from "../services/newsApi";

function formatTimeAgo(iso: string): string {
  const sec = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (sec < 3600) return `${Math.floor(sec / 60)} min ago`;
  const n = sec < 86400 ? Math.floor(sec / 3600) : Math.floor(sec / 86400);
  return `${n} ${sec < 86400 ? "hour" : "day"}${n === 1 ? "" : "s"} ago`;
}

const PACIFIC_TIME = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/Los_Angeles", month: "short", day: "numeric",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});

// The 3-line clamp lives inline: `line-clamp-*` beyond 1 is not in the compiled CSS.
const CLAMP_3 = { display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical", overflow: "hidden" } as const;

function getAlertIcon(category: string) {
  if (category === "breaking") return AlertTriangle;
  if (category === "updates") return Flame;
  return Wind;
}

// The feed has no official severity, so the badge names what the item is.
function getSeverity(article: NewsArticleDTO): { key: string; label: string } {
  if (article.is_breaking) return { key: "high", label: "Breaking" };
  if (article.category === "updates") return { key: "moderate", label: "Update" };
  return { key: "low", label: "News" };
}

export function ActiveAlerts() {
  const [articles, setArticles] = useState<NewsArticleDTO[]>([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    fetchNews("recent", "all", { limit: 5 })
      .then((data) => setArticles(data.items))
      .catch(() => setFailed(true))
      .finally(() => setLoading(false));
  }, []);

  const getSeverityColor = (severity: string) => {
    switch (severity) {
      case "high": return "bg-red-100 text-red-800 border-red-200";
      case "moderate": return "bg-orange-100 text-orange-800 border-orange-200";
      case "low": return "bg-yellow-100 text-yellow-800 border-yellow-200";
      default: return "bg-gray-100 text-gray-800 border-gray-200";
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <AlertTriangle className="h-5 w-5 text-orange-500" />
          Active Alerts
          {loading && <Loader2 className="h-4 w-4 animate-spin" />}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {articles.length === 0 && !loading && (
          <p className="text-sm text-muted-foreground text-center py-3">
            {failed ? "Alerts could not be loaded right now. Try again in a few minutes." : "No active alerts right now."}
          </p>
        )}
        {articles.map((article) => {
          const Icon = getAlertIcon(article.category);
          const severity = getSeverity(article);
          return (
            <Alert key={article.id} role="article">
              <Icon className="h-4 w-4" />
              <AlertDescription>
                <div className="min-w-0 w-full">
                  <div className="flex flex-wrap items-start gap-2 mb-1">
                    <Badge variant="outline" className={getSeverityColor(severity.key)}>
                      {severity.label}
                    </Badge>
                    <a
                      href={article.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="font-medium text-foreground hover:underline"
                      style={{ overflowWrap: "anywhere" }}
                    >
                      {article.title}
                    </a>
                  </div>
                  <p className="text-sm text-muted-foreground mb-1" style={CLAMP_3}>
                    {article.summary}
                  </p>
                  <div className="flex items-center justify-between gap-2 text-xs text-muted-foreground">
                    <span>{article.source_label}</span>
                    <time dateTime={article.published_at} title={`${PACIFIC_TIME.format(new Date(article.published_at))} PT`}>
                      {formatTimeAgo(article.published_at)}
                    </time>
                  </div>
                </div>
              </AlertDescription>
            </Alert>
          );
        })}
      </CardContent>
    </Card>
  );
}
