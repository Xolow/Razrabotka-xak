import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  async rewrites() {
    const origin = process.env.PRICING_API_ORIGIN?.replace(/\/$/, "");
    if (!origin) return [];
    return [
      { source: "/api/:path*", destination: `${origin}/api/:path*` },
      { source: "/docs", destination: `${origin}/docs` },
      { source: "/docs/:path*", destination: `${origin}/docs/:path*` },
      { source: "/openapi.json", destination: `${origin}/openapi.json` },
      { source: "/health/:path*", destination: `${origin}/health/:path*` },
    ];
  },
};

export default nextConfig;
