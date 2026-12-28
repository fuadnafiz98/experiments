import upstream from "../.upstream/apps/ingest/src/index";
import type { IngestBindings } from "../.upstream/apps/ingest/src/bindings";
import { eventSender, pointWriter } from "./batches";
import { withBindings } from "./store-client";

const sendEvents = eventSender();
const writeSpan = pointWriter("loglane_ai_spans", { delayMs: 0, merge: false });
const writeCount = pointWriter("loglane_receptor_metrics", { delayMs: 1000, merge: true });

const bind = withBindings<IngestBindings>((env, ctx) => ({
  TELEMETRY_PIPELINE: { send: (rows: unknown[]) => sendEvents(env.STORE, ctx, rows) },
  AI_SPANS: { writeDataPoint: (point: object) => writeSpan(env.STORE, ctx, point) },
  RECEPTOR_METRICS: { writeDataPoint: (point: object) => writeCount(env.STORE, ctx, point) },
}));

export default {
  fetch: (request: Request, env: IngestBindings, ctx: ExecutionContext) => upstream.fetch(request, bind(env, ctx), ctx),
  queue: (batch: Parameters<typeof upstream.queue>[0], env: IngestBindings, ctx: ExecutionContext) => upstream.queue(batch, bind(env, ctx), ctx),
};
