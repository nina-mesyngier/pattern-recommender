/** @type {import('next').NextConfig} */
const FASTAPI_URL = process.env.FASTAPI_URL ?? "http://localhost:8000";

const nextConfig = {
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
