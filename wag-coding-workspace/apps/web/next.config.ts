import type { NextConfig } from "next";
const config: NextConfig = {
  transpilePackages: ["@wag-workspace/workload", "@wag-workspace/workspace", "@workspace/ui"],
  async rewrites() {
    return [
      { source: "/.well-known/openid-configuration", destination: "/oauth/issuer" },
      { source: "/.well-known/jwks.json", destination: "/oauth/jwks" },
      { source: "/.well-known/oauth-authorization-server/oauth", destination: "/oauth/metadata" },
    ];
  },
};
export default config;
