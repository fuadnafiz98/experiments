import path from "node:path";
import type { NextConfig } from "next";

const config: NextConfig = {
  agentRules: false,
  transpilePackages: ["@workspace/ui"],
  serverExternalPackages: ["@turbopuffer/turbopuffer"],
  turbopack: { root: path.resolve(import.meta.dirname, "../..") },
};

export default config;
