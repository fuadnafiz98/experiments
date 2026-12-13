import type { NextConfig } from "next";

const config: NextConfig = {
  transpilePackages: ["@workspace/ui"],
  agentRules: false,
  devIndicators: false,
  experimental: { agentUpgrade: false },
};
export default config;
