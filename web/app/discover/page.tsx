"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

const YARN_WEIGHTS = [
  { label: "Any weight", value: "" },
  { label: "Lace", value: "lace" },
  { label: "Fingering", value: "fingering" },
  { label: "Sock", value: "sock" },
  { label: "Sport", value: "sport" },
  { label: "DK", value: "dk" },
  { label: "Worsted", value: "worsted" },
  { label: "Aran", value: "aran" },
  { label: "Bulky", value: "bulky" },
  { label: "Super Bulky", value: "super-bulky" },
];

const CATEGORIES = [
  { label: "Any category", value: "" },
  { label: "Socks", value: "socks" },
  { label: "Hats", value: "hats" },
  { label: "Mittens & Gloves", value: "mittens-gloves" },
  { label: "Scarves & Cowls", value: "scarves-cowls" },
  { label: "Shawls & Wraps", value: "shawls-wraps" },
  { label: "Pullovers", value: "pullover-sweaters" },
  { label: "Cardigans", value: "cardigan-sweaters" },
  { label: "Baby & Toddler", value: "baby-toddler" },
  { label: "Blankets & Afghans", value: "blankets-afghans" },
  { label: "Toys & Stuffies", value: "toys-stuffies" },
];

export default function DiscoverPage() {
  const router = useRouter();
  const [username, setUsername] = useState<string | null>(null);

  const [craft, setCraft] = useState("knitting");
  const [weight, setWeight] = useState("");
  const [category, setCategory] = useState("");
  const [freeOnly, setFreeOnly] = useState(false);

  useEffect(() => {
    fetch("/api/auth/me", { credentials: "include" })
      .then((r) => r.json())
      .then((me) => {
        if (!me.user) router.replace("/");
        else setUsername(me.user.username);
      });
  }, [router]);

  async function handleLogout() {
    await fetch("/api/auth/logout", { method: "POST", credentials: "include" });
    router.replace("/");
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const params = new URLSearchParams({ craft });
    if (weight) params.set("weight", weight);
    if (category) params.set("category", category);
    if (freeOnly) params.set("free", "1");
    router.push(`/recommendations?${params}`);
  }

  if (!username) return null;

  return (
    <main className="flex min-h-screen flex-col items-center justify-center p-8 bg-gray-50">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold tracking-tight">Find Patterns</h1>
            <p className="text-sm text-gray-500">
              Logged in as <span className="font-medium">{username}</span>
            </p>
          </div>
          <button
            onClick={handleLogout}
            className="rounded-lg border border-gray-300 px-3 py-1.5 text-xs text-gray-600 hover:bg-gray-100 transition-colors"
          >
            Log out
          </button>
        </div>

        <form
          onSubmit={handleSubmit}
          className="rounded-2xl bg-white p-8 shadow-md space-y-5"
        >
          <p className="text-sm text-gray-500">
            Choose what you&apos;re looking for and we&apos;ll find patterns ranked by
            how closely they match your Ravelry favourites.
          </p>

          {/* Craft */}
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">Craft</label>
            <div className="flex gap-2">
              {["knitting", "crochet"].map((c) => (
                <button
                  key={c}
                  type="button"
                  onClick={() => setCraft(c)}
                  className={`flex-1 rounded-lg py-2 text-sm font-medium capitalize transition-colors ${
                    craft === c
                      ? "bg-rose-600 text-white"
                      : "border border-gray-300 text-gray-700 hover:bg-gray-50"
                  }`}
                >
                  {c}
                </button>
              ))}
            </div>
          </div>

          {/* Yarn weight */}
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">
              Yarn Weight
            </label>
            <select
              value={weight}
              onChange={(e) => setWeight(e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-rose-500"
            >
              {YARN_WEIGHTS.map((w) => (
                <option key={w.value} value={w.value}>{w.label}</option>
              ))}
            </select>
          </div>

          {/* Category */}
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">
              Category
            </label>
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-rose-500"
            >
              {CATEGORIES.map((cat) => (
                <option key={cat.value} value={cat.value}>{cat.label}</option>
              ))}
            </select>
          </div>

          {/* Free only */}
          <label className="flex items-center gap-3 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={freeOnly}
              onChange={(e) => setFreeOnly(e.target.checked)}
              className="h-4 w-4 rounded border-gray-300 text-rose-600 focus:ring-rose-500"
            />
            <span className="text-sm text-gray-700">Free patterns only</span>
          </label>

          <button
            type="submit"
            className="w-full rounded-lg bg-rose-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-rose-700 transition-colors"
          >
            Find Patterns
          </button>
        </form>
      </div>
    </main>
  );
}
