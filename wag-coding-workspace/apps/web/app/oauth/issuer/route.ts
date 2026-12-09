import { state } from "../../../lib/server";

export async function GET() {
  const auth = await state.authority;
  return Response.json({ issuer: auth.issuer, jwks_uri: auth.issuer + "/.well-known/jwks.json" });
}
