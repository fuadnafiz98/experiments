/** What the Reef probes share: the connection, the filters of a real viewer, timing and output. */
import { APIError } from "@turbopuffer/turbopuffer";
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import { writeFileSync } from "node:fs";
import { parseArgs } from "node:util";
import { openDatabase } from "../apps/web/lib/db";
import { reef } from "../apps/web/lib/reef";
import type { Query } from "../apps/web/lib/scoped";
import { people, readableChannelIds } from "../apps/web/lib/store";
import { loadEnvironment } from "./environment";

loadEnvironment();
export const { values: options } = parseArgs({ options: { out: { type: "string" }, only: { type: "string" }, other: { type: "string" } } });

export const database = openDatabase();
export const viewerId = people(database)[0]!.id;
export const readable: Filter = ["channel_id", "In", readableChannelIds(database, viewerId)];
export const messages = "shoal-messages-2025";
/** The probes write to copies with these names and delete them again. */
export const scratch = "probe-messages";

export const and = (...filters: Filter[]): Filter => ["And", filters];
/** The setting of a Fuzzy filter that allows one wrong letter in words of six letters or more. */
export const oneTypo = { max_edit_distance: [{ min_query_chars: 6, distance: 1 }] };
export const percentile = (values: number[], share: number) => values.toSorted((a, b) => a - b)[Math.min(values.length - 1, Math.ceil(values.length * share) - 1)] ?? 0;
export const round = (value: number) => Math.round(value * 10) / 10;

export interface Measured { id: string; what: string; namespace: string; ms: number; slowestMs: number; examined: number | null; rows: number; error: string | null; request: unknown }

export const describeError = (error: unknown): string => error instanceof APIError ? `${error.status}: ${error.message}` : `${(error as Error).name}: ${(error as Error).message}`;

/** Runs one query, or several as one multi-query, five times. Slow requests run less often. */
export async function measure(id: string, what: string, namespace: string, queries: Query | Query[], extra: object = {}): Promise<Measured> {
  const list = [queries].flat();
  const request = Array.isArray(queries) ? { queries: list, ...extra } : { ...list[0], ...extra };
  const times: number[] = [];
  const result: Measured = { id, what, namespace, ms: 0, slowestMs: 0, examined: null, rows: 0, error: null, request };
  const client = reef().namespace(namespace);
  while (times.length < 5 && times.reduce((sum, time) => sum + time, 0) < 12_000) {
    const started = performance.now();
    try {
      const answer = Array.isArray(queries) ? await client.multiQuery(request as Parameters<typeof client.multiQuery>[0]) : await client.query(request as Query);
      times.push(performance.now() - started);
      result.examined = answer.performance.exhaustive_search_count;
      const results = "results" in answer ? answer.results : [answer];
      result.rows = results.reduce((sum, item) => sum + (item.rows?.length ?? item.aggregation_groups?.length ?? 1), 0);
    } catch (error) {
      times.push(performance.now() - started);
      result.error = describeError(error);
      break;
    }
  }
  result.ms = round(percentile(times, 0.5));
  result.slowestMs = round(Math.max(...times));
  print(result);
  return result;
}

export function print({ id, what, ms, slowestMs, examined, rows, error }: Measured): void {
  console.log(`${id.padEnd(26)} ${what.padEnd(66)} ${String(ms).padStart(8)} ms  max ${String(slowestMs).padStart(8)}  ${String(examined ?? "-").padStart(6)} examined  ${String(rows).padStart(5)} rows${error ? `  ${error.slice(0, 200)}` : ""}`);
}

/** Lists of readable channel ids make a request unreadable in a report, so long lists are shortened. */
const shorten = (_: string, value: unknown) => Array.isArray(value) && value.length > 8 && value.every(item => typeof item === "string") ? `[${value.length} ids]` : value;

export function finish(results: unknown): void {
  if (options.out) writeFileSync(options.out, `${JSON.stringify(results, shorten, 1)}\n`);
  database.close();
}

export const wanted = (group: string) => !options.only || options.only.split(",").includes(group);
