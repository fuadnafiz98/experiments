import type { NextConfig } from "next";

const config: NextConfig = {
  transpilePackages: ["@workspace/ui"],
  serverExternalPackages: ["js-tiktoken"],
};
export default config;
