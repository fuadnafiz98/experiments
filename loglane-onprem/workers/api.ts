import upstream from "../.upstream/apps/api/src/index";
import type { Bindings } from "../.upstream/apps/api/src/bindings";
import { callStore, withBindings } from "./store-client";

async function expireObjects(bucket: R2Bucket | undefined, before: Date): Promise<void> {
  if (!bucket) return;
  let cursor: string | undefined;
  do {
    const page = await bucket.list({ cursor });
    const old = page.objects.filter((object) => object.uploaded < before).map((object) => object.key);
    if (old.length) await bucket.delete(old);
    cursor = page.truncated ? page.cursor : undefined;
  } while (cursor);
}

const bind = withBindings<Bindings & { SMTP_ENABLED?: string }>((env) => ({
  LAKE_OPS: {
    getByName: () => ({
      async expire(body: string) {
        const { before } = JSON.parse(body) as { before: string };
        await expireObjects(env.AI_CONTENT, new Date(before));
        return { status: 200, body: await callStore(env.STORE, "/expire", { before }) };
      },
    }),
  },
  ...(env.SMTP_ENABLED === "true" ? { EMAIL: { send: (message: unknown) => callStore(env.STORE, "/email", message) } } : {}),
}));

export default {
  fetch: (request: Request, env: Bindings, ctx: ExecutionContext) => upstream.fetch(request as never, bind(env, ctx), ctx),
  scheduled: (controller: ScheduledController, env: Bindings, ctx: ExecutionContext) => upstream.scheduled(controller, bind(env, ctx), ctx),
  queue: (batch: Parameters<typeof upstream.queue>[0], env: Bindings, ctx: ExecutionContext) => upstream.queue(batch, bind(env, ctx), ctx),
};
