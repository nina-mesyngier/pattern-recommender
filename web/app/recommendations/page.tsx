"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

interface Recommendation {
  pattern_id: number;
  score: number;
}

interface RecommendationsResponse {
  username: string;
  recommendations: Recommendation[];
}

export default function RecommendationsPage() {
  const router = useRouter();
  const [data, setData] = useState<RecommendationsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function load() {
      // Guard: confirm the user is logged in
      const meRes = await fetch("/api/auth/me", { credentials: "include" });
      const me = await meRes.json();
      if (!me.user) {
        router.replace("/");
        return;
      }

      // Fetch recommendations
      const res = await fetch("/api/recommendations?limit=20", {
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
  }, [router]);

  async function handleLogout() {
    await fetch("/api/auth/logout", { method: "POST", credentials: "include" });
    router.replace("/");
  }

  return (
    <main className="min-h-screen p-8">
      <div className="mx-auto max-w-3xl">
        <header className="mb-8 flex items-center justify-between">
          <h1 className="text-2xl font-bold tracking-tight">Your Recommendations</h1>
          <button
            onClick={handleLogout}
            className="rounded-lg border border-gray-300 px-4 py-2 text-sm hover:bg-gray-100 transition-colors"
          >
            Log out
          </button>
        </header>

        {loading && (
          <p className="text-gray-500">
            Building your recommendations — this may take a minute on first run…
          </p>
        )}

        {error && (
          <p className="rounded-lg bg-red-50 p-4 text-sm text-red-700">{error}</p>
        )}

        {data && (
          <>
            <p className="mb-6 text-sm text-gray-500">
              Logged in as <span className="font-medium">{data.username}</span>
            </p>
            <ul className="space-y-3">
              {data.recommendations.map((r) => (
                <li
                  key={r.pattern_id}
                  className="flex items-center justify-between rounded-xl bg-white p-4 shadow-sm"
                >
                  <a
                    href={`https://www.ravelry.com/patterns/library/${r.pattern_id}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-sm font-medium text-rose-600 hover:underline"
                  >
                    Pattern #{r.pattern_id}
                  </a>
                  <span className="text-xs text-gray-400">
                    score {r.score.toFixed(3)}
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </main>
  );
}
