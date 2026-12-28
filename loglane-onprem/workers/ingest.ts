import upstream from "../.upstream/apps/ingest/src/index";
import type { IngestBindings } from "../.upstream/apps/ingest/src/bindings";
import { callStore, type StoreBinding, withBindings } from "./store-client";

function dataset(store: StoreBinding, ctx: ExecutionContext, name: string) {
  let points: unknown[] = [];
  return {
    writeDataPoint(point: unknown) {
      points.push(point);
      if (points.length > 1) return;
      ctx.waitUntil(
        Promise.resolve().then(() => {
          const batch = points;
          points = [];
          return callStore(store, `/points/${name}`, batch).catch((error) => console.error(`Could not write ${name}`, error));
        }),
      );
    },
  };
}

const bind = withBindings<IngestBindings>((env, ctx) => ({
  TELEMETRY_PIPELINE: { send: (rows: unknown[]) => callStore(env.STORE, "/events", rows).then(() => undefined) },
  AI_SPANS: dataset(env.STORE, ctx, "loglane_ai_spans"),
  RECEPTOR_METRICS: dataset(env.STORE, ctx, "loglane_receptor_metrics"),
}));

export default {
  fetch: (request: Request, env: IngestBindings, ctx: ExecutionContext) => upstream.fetch(request, bind(env, ctx), ctx),
  queue: (batch: Parameters<typeof upstream.queue>[0], env: IngestBindings, ctx: ExecutionContext) => upstream.queue(batch, bind(env, ctx), ctx),
};
