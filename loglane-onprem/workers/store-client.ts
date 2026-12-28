export interface StoreBinding {
  fetch(request: Request): Promise<Response>;
}

export async function callStore(store: StoreBinding, path: string, body: unknown): Promise<string> {
  const response = await store.fetch(
    new Request(`http://store${path}`, { method: "POST", headers: { "content-type": "application/json" }, body: typeof body === "string" ? body : JSON.stringify(body) }),
  );
  const text = await response.text();
  if (!response.ok) throw new Error(`The store answered ${response.status}: ${text.slice(0, 500)}`);
  return text;
}

export type Context = { waitUntil(task: Promise<unknown>): void };

export function withBindings<T extends object>(extend: (env: T & { STORE: StoreBinding }, ctx: Context) => object) {
  return (env: T, ctx: Context): T => ({ ...env, ...extend(env as T & { STORE: StoreBinding }, ctx) });
}
