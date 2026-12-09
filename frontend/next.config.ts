import type { NextConfig } from "next";

const isDev = process.env.NODE_ENV === "development";
const backend = process.env.FINALLY_BACKEND_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  // Production builds are a static export (served by FastAPI from `out/`).
  // In `next dev`, proxy /api/* to the backend instead (rewrites are invalid with `output: 'export'`).
  ...(isDev
    ? {
        async rewrites() {
          return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
        },
      }
    : { output: "export" as const }),
  // Dev proxy: don't gzip, so SSE events are not buffered.
  compress: false,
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
