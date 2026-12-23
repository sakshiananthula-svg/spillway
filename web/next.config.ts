import type { NextConfig } from "next";

const isDev = process.env.NODE_ENV === "development";

const nextConfig: NextConfig = {
  // Static HTML export: the Python API serves web/out on the same origin.
  output: isDev ? undefined : "export",
  images: { unoptimized: true },
  // During `npm run dev`, forward /api/* to the local Python API.
  ...(isDev && {
    async rewrites() {
      return [{ source: "/api/:path*", destination: "http://127.0.0.1:8080/api/:path*" }];
    },
  }),
};

export default nextConfig;
