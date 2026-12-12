import { eveChannel } from "eve/channels/eve";
import { localDev } from "eve/channels/auth";

// The same bearer token eve-python checks (EVE_API_TOKEN). localDev() admits
// callers only under `eve dev`.
function benchToken() {
  return async (request: Request) => {
    const token = process.env.EVE_API_TOKEN;
    if (!token || request.headers.get("authorization") !== `Bearer ${token}`) return null;
    return {
      authenticator: "bench-token",
      principalId: "bench",
      principalType: "service" as const,
    };
  };
}

export default eveChannel({ auth: [benchToken(), localDev()] });
