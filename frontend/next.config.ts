import type { NextConfig } from "next";

import { securityHeaders } from "./src/lib/security-headers";

const nextConfig: NextConfig = {
  // Produces .next/standalone for a small production Docker image.
  output: "standalone",
  cacheComponents: true,
  partialPrefetching: true,
  // Do not announce the framework (X-Powered-By).
  poweredByHeader: false,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: securityHeaders(), // the CSP, with a nonce per page, comes from src/proxy.ts
      },
    ];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
