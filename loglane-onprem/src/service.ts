import { type Request, Response } from "miniflare";
import { type Point, type Store, StoreBusyError } from "./store.ts";

export type Email = { from: string | { email: string; name?: string }; to: string | string[]; subject: string; text?: string; html?: string };
export type SendEmail = (message: Email) => Promise<void>;

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

/** What the STORE binding of the wrapped workers calls: writes, retention, email and the health check. Events come as one JSON array per line, and the answer names the lines that failed. */
export function storeService(store: Store, sendEmail: SendEmail | null) {
  return async (request: Request): Promise<Response> => {
    const { pathname } = new URL(request.url);
    try {
      if (pathname === "/health") {
        await store.check();
        return json({ status: "ok" });
      }
      if (pathname === "/events") {
        const written = await Promise.allSettled((await request.text()).split("\n").map((rows) => store.insertEvents(rows)));
        return json({ failed: written.flatMap((result, i) => (result.status === "rejected" ? [[i, String(result.reason)]] : [])) });
      }
      if (pathname.startsWith("/points/")) {
        await store.insertPoints(pathname.slice("/points/".length), (await request.json()) as Point[]);
        return json({ ok: true });
      }
      if (pathname === "/expire") {
        const { before } = (await request.json()) as { before: string };
        return json({ tables: [{ key: "telemetry", ok: true, deletedRows: await store.expire(before) }] });
      }
      if (pathname === "/email" && sendEmail) {
        await sendEmail((await request.json()) as Email);
        return json({ ok: true });
      }
      return json({ message: "Not found" }, 404);
    } catch (error) {
      console.error(`${pathname} failed:`, error);
      return json({ message: error instanceof Error ? error.message : String(error) }, error instanceof StoreBusyError ? 503 : 500);
    }
  };
}
