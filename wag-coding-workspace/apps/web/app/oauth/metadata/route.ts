import { grantType, scopes } from "@wag-workspace/workload";
import { state } from "../../../lib/server";

export async function GET() {
  const auth = await state.authority;
  return Response.json({
    issuer: auth.authorizationServer, token_endpoint: auth.tokenEndpoint,
    grant_types_supported: [grantType], scopes_supported: scopes,
    response_types_supported: [], token_endpoint_auth_methods_supported: ["none"],
  });
}
