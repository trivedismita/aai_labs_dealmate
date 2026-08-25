import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  async rewrites() {
    // In dev, browser on localhost:3001 can't reach backend's localhost:8000 if backend is on devserver only.
    // Proxy via Next.js server so same-origin /v1/* and /health hit backend server-side where 8000 is reachable.
    // NEXT_PUBLIC_API_BASE can still be absolute for direct calls, but relative (empty) will use these rewrites.
    return [
      {
        source: "/v1/:path*",
        destination: "http://localhost:8000/v1/:path*",
      },
      {
        source: "/health",
        destination: "http://localhost:8000/health",
      },
      {
        source: "/internal/:path*",
        destination: "http://localhost:8000/internal/:path*",
      },
    ];
  },
};

export default nextConfig;
