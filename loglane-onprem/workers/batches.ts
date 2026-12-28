import { callStore, type Context, type StoreBinding } from "./store-client";

type Group = { startedAt: number; parts: string[]; bytes: number; full: () => void; done: Promise<Map<number, string>> };

const EVENT_DELAY_MS = 15;
const EVENT_GROUP_BYTES = 1024 * 1024;
const GIVE_UP_MS = 60_000;
/** A timer ends with the request that set it. Work that should have gone this long ago is started again. */
const STALE_MS = 2_000;

/**
 * Sends the events of requests that arrive together to the store in one call. The first request of a group sends it,
 * and every request waits for the answer about its own events, so an accepted event is on disk.
 */
export function eventSender() {
  let open: Group | null = null;

  function start(store: StoreBinding, ctx: Context): Group {
    let full = () => {};
    const ready = new Promise<void>((resolve) => {
      const timer = setTimeout(resolve, EVENT_DELAY_MS);
      full = () => {
        clearTimeout(timer);
        resolve();
      };
    });
    const group: Group = { startedAt: Date.now(), parts: [], bytes: 0, full, done: Promise.resolve(new Map()) };
    group.done = ready.then(async () => {
      if (open === group) open = null;
      const { failed } = JSON.parse(await callStore(store, "/events", group.parts.join("\n"))) as { failed: Array<[number, string]> };
      return new Map(failed);
    });
    ctx.waitUntil(group.done.catch(() => undefined));
    return group;
  }

  return async (store: StoreBinding, ctx: Context, rows: unknown[]): Promise<void> => {
    const json = JSON.stringify(rows);
    if (!open || Date.now() - open.startedAt > STALE_MS) open = start(store, ctx);
    const group = open;
    const index = group.parts.push(json) - 1;
    group.bytes += json.length;
    if (group.bytes >= EVENT_GROUP_BYTES) {
      open = null;
      group.full();
    }
    let timer: ReturnType<typeof setTimeout> | undefined;
    const late = new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject(new Error("The store did not answer")), GIVE_UP_MS);
    });
    try {
      const reason = (await Promise.race([group.done, late])).get(index);
      if (reason !== undefined) throw new Error(reason);
    } finally {
      clearTimeout(timer);
    }
  };
}

/**
 * Collects data points for a while and writes them with one call. Points are not acknowledged, as with Analytics Engine.
 * With `merge`, equal points become one that stands for all of them, the way Analytics Engine's sample interval does.
 */
export function pointWriter(name: string, { delayMs, merge }: { delayMs: number; merge: boolean }) {
  let startedAt = 0;
  let points = new Map<string | number, { point: object; count: number }>();
  return (store: StoreBinding, ctx: Context, point: object): void => {
    const key = merge ? JSON.stringify(point) : points.size;
    const same = points.get(key);
    if (same) same.count++;
    else points.set(key, { point, count: 1 });
    const now = Date.now();
    if ((same || points.size > 1) && now - startedAt < delayMs + STALE_MS) return;
    startedAt = now;
    ctx.waitUntil(
      new Promise((resolve) => setTimeout(resolve, delayMs)).then(() => {
        const batch = [...points.values()].map((entry) => ({ ...entry.point, count: entry.count }));
        points = new Map();
        if (!batch.length) return;
        return callStore(store, `/points/${name}`, batch).catch((error) => console.error(`Could not write ${name}`, error));
      }),
    );
  };
}
