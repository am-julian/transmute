import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  allowedDevOrigins: ["127.0.0.1", "localhost"],
  turbopack: { root: __dirname }, // this folder, even when it sits inside another project with its own lockfile
};

export default nextConfig;
