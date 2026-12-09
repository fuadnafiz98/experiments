import type { NextConfig } from "next";

const staticExport = process.env.WAG_STATIC_EXPORT === "1";
const shared = { transpilePackages: ["@wag-workspace/workload", "@wag-workspace/workspace", "@workspace/ui"] };

const config: NextConfig = staticExport ? {
  ...shared,
  output: "export",
  distDir: ".cloudflare-assets",
  pageExtensions: ["tsx"],
} : {
  ...shared,
  pageExtensions: ["node.ts", "tsx", "ts"],
  async rewrites() {
    return [
      { source: "/.well-known/openid-configuration", destination: "/oauth/issuer" },
      { source: "/.well-known/jwks.json", destination: "/oauth/jwks" },
      { source: "/.well-known/oauth-authorization-server/oauth", destination: "/oauth/metadata" },
    ];
  },
};

export default config;
