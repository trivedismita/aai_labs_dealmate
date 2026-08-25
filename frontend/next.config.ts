import type { NextConfig } from "next";

function getBackendDestination(): string {
  // Allow env override for docker/prod. NEXT_PUBLIC_API_BASE is client-facing,
  // but rewrites destination should be internal reachable URL.
  const candidates = [
    process.env.API_BASE_INTERNAL,
    process.env.INTERNAL_API_BASE,
    process.env.API_BASE,
    process.env.NEXT_PUBLIC_API_BASE,
  ];
  for (const c of candidates) {
    if (c && c.trim()) return c.trim().replace(/\/$/, '');
  }
  return "http://localhost:8000";
}

const nextConfig: NextConfig = {
  output: "standalone",
  async rewrites() {
    // In dev, browser on localhost:3001 can't reach backend's localhost:8000 if backend is on devserver only.
    // Proxy via Next.js server so same-origin /v1/* and /health hit backend server-side where 8000 is reachable.
    // NEXT_PUBLIC_API_BASE can still be absolute for direct calls, but relative (empty) will use these rewrites.
    // Destination is env-configurable so docker compose and prod can point elsewhere.
    const backend = getBackendDestination();
    return [
      {
        source: "/v1/:path*",
        destination: `${backend}/v1/:path*`,
      },
      {
        source: "/health",
        destination: `${backend}/health`,
      },
      {
        source: "/internal/:path*",
        destination: `${backend}/internal/:path*`,
      },
    ];
  },
};

export default nextConfig;
