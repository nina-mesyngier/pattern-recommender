import type { NextConfig } from "next";

// In Docker, FASTAPI_URL is set to the service name (http://api:8000).
// In local dev it falls back to localhost.
const FASTAPI_URL = process.env.FASTAPI_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  async rewrites() {
    // Proxy /api/* to FastAPI — the Next.js route handler at
    // /api/auth/callback takes priority over this rewrite for that path.
    return [
      {
        source: "/api/:path*",
        destination: `${FASTAPI_URL}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
