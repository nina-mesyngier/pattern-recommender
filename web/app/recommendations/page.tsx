"use client";

import { useEffect, useState, Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";

interface Recommendation {
  pattern_id: number;
  name: string;
  permalink: string;
  score: number;
}

interface RecommendationsResponse {
  username: string;
  recommendations: Recommendation[];
}

function RecommendationsContent() {
  const router = useRouter();
  const searchParams = useSearchParams();

  const craft = searchParams.get("craft") ?? "knitting";
  const weight = searchParams.get("weight") ?? "";
  const category = searchParams.get("category") ?? "";
  const free = searchParams.get("free") ?? "";

  const [data, setData] = useState<RecommendationsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function load() {
      const meRes = await fetch("/api/auth/me", { credentials: "include" });
      const me = await meRes.json();
      if (!me.user) {
        router.replace("/");
        return;
      }

      const params = new URLSearchParams({ limit: "20", craft, weight, category });
      if (free) params.set("free", free);
      const res = await fetch(`/api/recommendations?${params}`, {
        credentials: "include",
      });

      if (!res.ok) {
        const body = await res.json().catch(() => null);
        setError(body?.detail ?? "Failed to fetch recommendations.");
        setLoading(false);
        return;
      }

      setData(await res.json());
      setLoading(false);
    }

    load();
  }, [craft, weight, category, router]);

  const filterSummary = [
    craft,
    weight || null,
    category ? category.replace(/-/g, " ") : null,
    free ? "free only" : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <main className="min-h-screen p-8 bg-gray-50">
      <div className="mx-auto max-w-2xl">
        <header className="mb-6">
          <button
            onClick={() => router.push("/discover")}
            className="mb-4 flex items-center gap-1 text-sm text-gray-500 hover:text-gray-800 transition-colors"
          >
            ← Change filters
          </button>
          <h1 className="text-2xl font-bold tracking-tight">Your Recommendations</h1>
          <p className="text-sm text-gray-500 capitalize">{filterSummary}</p>
        </header>

        {loading && (
          <p className="text-gray-500 text-sm">
            Searching Ravelry… this takes a few seconds on first run.
          </p>
        )}

        {error && (
          <div className="rounded-lg bg-red-50 p-4 text-sm text-red-700">
            <p className="font-medium mb-1">Could not load recommendations</p>
            <p>{error}</p>
            <button
              onClick={() => router.push("/discover")}
              className="mt-3 text-rose-700 underline"
            >
              Try different filters
            </button>
          </div>
        )}

        {data && (
          <>
            {data.recommendations.length === 0 ? (
              <div className="text-center py-12 text-gray-500">
                <p className="mb-4">No recommendations found for these filters.</p>
                <button
                  onClick={() => router.push("/discover")}
                  className="rounded-lg bg-rose-600 px-4 py-2 text-sm text-white hover:bg-rose-700"
                >
                  Try different filters
                </button>
              </div>
            ) : (
              <>
                <p className="mb-3 text-xs text-gray-400 uppercase tracking-wide">
                  {data.recommendations.length} patterns found
                </p>
                <ul className="space-y-3">
                  {data.recommendations.map((r) => (
                    <li
                      key={r.pattern_id}
                      className="flex items-center justify-between rounded-xl bg-white p-4 shadow-sm"
                    >
                      <a
                        href={`https://www.ravelry.com/patterns/library/${r.permalink || r.pattern_id}`}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-sm font-medium text-rose-600 hover:underline"
                      >
                        {r.name || `Pattern #${r.pattern_id}`}
                      </a>
                      {r.score > 0 && (
                        <span className="text-xs text-gray-400 ml-4 shrink-0">
                          {Math.round(r.score * 100)}% match
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </>
        )}
      </div>
    </main>
  );
}

export default function RecommendationsPage() {
  return (
    <Suspense>
      <RecommendationsContent />
    </Suspense>
  );
}
