import { state } from "../../../lib/server";

export async function GET() {
  return Response.json((await state.authority).jwks);
}
