import { useEffect, useRef, useState } from "react";
import { Fire } from "@phosphor-icons/react";
import { fetchNews, isCurrentBreaking, type NewsArticleDTO } from "../services/newsApi";

export function NewsTicker() {
  const [articles, setArticles] = useState<NewsArticleDTO[]>([]);
  const [status, setStatus] = useState<"loading" | "done" | "empty">("loading");
  const [paused, setPaused] = useState(false);
  const trackRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetchNews("recent", "breaking", { offset: 0, limit: 15 })
      .then((data) => {
        const current = data.items.filter((a) => isCurrentBreaking(a)).slice(0, 3);
        setArticles(current);
        setStatus(current.length > 0 ? "done" : "empty");
      })
      .catch(() => setStatus("empty"));
  }, []);

  const headlines =
    status === "done" && articles.length > 0
      ? articles.map((a) => a.title)
      : status === "empty"
      ? ["No recent fire news"]
      : ["Loading…"];

  const joined = headlines.join(" | ");
  const repeated = [joined, joined];

  return (
    <div className="ticker flex items-center gap-3 rounded-lg border bg-card px-3 py-1 overflow-hidden">
      <div className="flex items-center gap-1.5 shrink-0 text-red-600">
        <Fire className="h-4 w-4" />
        <span className="text-xs" style={{ fontWeight: 600 }}>Breaking</span>
      </div>
      <div className="w-px h-4 bg-border shrink-0" />
      <div className="flex-1 overflow-hidden">
        <div
          ref={trackRef}
          className="ticker-track flex whitespace-nowrap"
          style={{
            animation: status === "done" ? "ticker-scroll 30s linear infinite" : "none",
            animationPlayState: paused ? "paused" : "running",
          }}
        >
          {repeated.map((text, i) => (
            // The second copy only exists to make the loop seamless.
            <span key={i} className="text-sm text-muted-foreground shrink-0" style={{ paddingRight: 48 }} aria-hidden={i > 0 || undefined}>
              {text}
            </span>
          ))}
        </div>
      </div>
      {status === "done" && (
        <button
          type="button"
          onClick={() => setPaused((p) => !p)}
          aria-pressed={paused}
          className="shrink-0 text-xs text-muted-foreground rounded-md px-2 hover:underline"
          style={{ minHeight: 44, minWidth: 44 }}
        >
          {paused ? "Play" : "Pause"}
        </button>
      )}
      <style>{`
        @keyframes ticker-scroll {
          0%   { transform: translateX(0); }
          100% { transform: translateX(-50%); }
        }
        .ticker:hover .ticker-track, .ticker:focus-within .ticker-track { animation-play-state: paused !important; }
        @media (prefers-reduced-motion: reduce) { .ticker-track { animation: none !important; } }
      `}</style>
    </div>
  );
}
