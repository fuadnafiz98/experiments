/** Every Reef API that Shoal uses, and how to recognise each one in a request. The storyboard names them, and the recorder checks them. */

export interface ReefRequest { method: string; path: string; body: unknown }

interface Api { label: string; endpoint: string; seen: (request: ReefRequest, text: string) => boolean }

const query = "POST /v2/namespaces/:namespace/query";
const write = "POST /v2/namespaces/:namespace";
const isQuery = ({ method, path }: ReefRequest) => method === "POST" && /^\/v2\/namespaces\/[^/]+\/query$/.test(path);
const isWrite = ({ method, path }: ReefRequest) => method === "POST" && /^\/v2\/namespaces\/[^/]+$/.test(path);
const has = (body: unknown, key: string) => typeof body === "object" && body !== null && key in body;

/** Highlight names search functions too, so everything else is looked for without it. */
const inQuery = (label: string, pattern: RegExp): Api => ({ label, endpoint: query, seen: (request, text) => isQuery(request) && pattern.test(text) });
const inWrite = (label: string, key: string): Api => ({ label, endpoint: write, seen: request => isWrite(request) && has(request.body, key) });
const at = (label: string, method: string, endpoint: string, pattern: RegExp): Api => ({ label, endpoint: `${method} ${endpoint}`, seen: request => request.method === method && pattern.test(request.path) });

export const reefApis = {
  bm25: inQuery("BM25", /"BM25"/),
  ann: inQuery("ANN with Embed", /"ANN",\["Embed"/),
  multi: inQuery("multi-query", /"queries":/),
  rrf: inQuery("RRF", /"RRF"/),
  sum: inQuery("Sum and Decay boosts", /"Sum".*"Decay"/),
  order: inQuery("order by attribute", /"rank_by":\[+"(?!text|summary|statement|id)\w+","(?:asc|desc)"/),
  cursor: inQuery("cursor filter", /"[LG]te?","\d{4}-[^"]+"\],\["Or",\[/),
  dates: inQuery("date filter", /"(?:Gte|Lt)","\d{4}-/),
  permission: inQuery("permission filter", /\["channel_id","(?:In|Eq)"/),
  phrase: inQuery("phrase filter", /"ContainsTokenSequence"/),
  tokens: inQuery("all-words filter", /"ContainsAllTokens"/),
  regex: inQuery("Regex filter", /"Regex"/),
  glob: inQuery("Glob filter", /"I?Glob"/),
  fuzzy: inQuery("Fuzzy filter", /"Fuzzy"/),
  group: inQuery("grouped counts", /"aggregate_by"/),
  per: inQuery("limit.per", /"per":\{/),
  highlight: inQuery("Highlight", /"Highlight"/),
  rerank: inQuery("rerank_by model", /"rerank_by":\{/),
  upsert: inWrite("upsert_rows", "upsert_rows"),
  condition: inWrite("upsert_condition", "upsert_condition"),
  patch: inWrite("patch_rows", "patch_rows"),
  patchByFilter: inWrite("patch_by_filter", "patch_by_filter"),
  deletes: inWrite("deletes", "deletes"),
  deleteByFilter: inWrite("delete_by_filter", "delete_by_filter"),
  branch: inWrite("branch_from_namespace", "branch_from_namespace"),
  copy: inWrite("copy_from_namespace, encrypted", "copy_from_namespace"),
  list: at("list namespaces", "GET", "/v1/namespaces", /^\/v1\/namespaces$/),
  metadata: at("metadata", "GET", "/v2/namespaces/:namespace/metadata", /\/metadata$/),
  schema: at("update schema", "POST", "/v1/namespaces/:namespace/schema", /\/schema$/),
  warm: at("cache warming", "GET", "/v1/namespaces/:namespace/hint_cache_warm", /\/hint_cache_warm$/),
  recall: at("recall", "POST", "/v1/namespaces/:namespace/_debug/recall", /\/_debug\/recall$/),
  explain: at("explain_query", "POST", "/v2/namespaces/:namespace/explain_query", /\/explain_query$/),
  drop: at("delete namespace", "DELETE", "/v2/namespaces/:namespace", /^\/v2\/namespaces\/[^/]+$/),
} satisfies Record<string, Api>;

export type ApiId = keyof typeof reefApis;

export function apisIn(request: ReefRequest): ApiId[] {
  const whole = JSON.stringify(request.body) ?? "";
  const ranked = JSON.stringify(request.body, (key, value: unknown) => key === "compute_attributes" ? undefined : value) ?? "";
  return (Object.keys(reefApis) as ApiId[]).filter(id => reefApis[id].seen(request, id === "highlight" ? whole : ranked));
}
