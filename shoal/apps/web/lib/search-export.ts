/** The results of a search as a file, for people who go on in a spreadsheet or a script. */
import type { DatabaseSync } from "node:sqlite";
import type { ExportRow, Id, SearchHit, SearchRequest } from "./contract";
import { deepest } from "./cursor";
import { type Viewer, viewerFor } from "./scoped";
import { searchTyped } from "./search";
import * as store from "./store";

const pageSize = 2_000;

export interface SearchExport { rows: ExportRow[]; /** There were more results than a file may have. */ truncated: boolean }

/**
 * Reads the results page by page with the cursor of the search. What the person may read is looked up again for every page and for
 * every row, because somebody can leave a channel while a long export runs.
 */
export async function exportSearch(db: DatabaseSync, personId: Id, request: SearchRequest, { signal, most = deepest, page = pageSize }: { signal?: AbortSignal; most?: number; page?: number } = {}): Promise<SearchExport> {
  const rows: ExportRow[] = [];
  let cursor: string | undefined;
  do {
    const viewer = viewerFor(db, personId, signal);
    const answer = await searchTyped(db, viewer, { ...request, offset: undefined, cursor, limit: Math.min(page, most - rows.length) }, { facets: false, correct: true, wordsInstead: true });
    rows.push(...rowsOf(db, viewer, answer.hits));
    cursor = answer.nextCursor ?? undefined;
  } while (cursor && rows.length < most);
  return { rows, truncated: cursor !== undefined };
}

function rowsOf(db: DatabaseSync, viewer: Viewer, hits: SearchHit[]): ExportRow[] {
  const channels = store.channelNames(db);
  const people = new Map(store.people(db).map(person => [person.id, person.name]));
  // The snippets have marks and are cut off. A file gets the whole text.
  const texts = new Map(hits.length ? store.indexedTexts(db, hits[0]!.scope, hits.map(rowOf)) : []);
  return hits.filter(hit => store.canRead(db, viewer.personId, hit.channelId)).map(hit => ({
    type: hit.scope, id: hit.id, date: hit.ts, channel: channels.get(hit.channelId) ?? "", author: people.get(hit.authorId ?? "") ?? "", kind: hit.kind ?? "",
    title: hit.scope === "messages" ? "" : hit.title, text: withoutTitle(hit, texts.get(rowOf(hit)) ?? ""), threadId: hit.threadId ?? "",
  }));
}

const rowOf = (hit: SearchHit) => hit.scope === "documents" ? `${hit.id}-${hit.passage}` : hit.id;
const withoutTitle = (hit: SearchHit, text: string) => hit.scope === "memory" || hit.scope === "documents" ? text.slice(hit.title.length + 2) : text;

const columns: (keyof ExportRow)[] = ["type", "id", "date", "channel", "author", "kind", "title", "text", "threadId"];

/** A cell that begins like a formula would run in a spreadsheet, and anybody can write such a message. */
function cell(value: string): string {
  const safe = /^[=+\-@\t\r]/.test(value) ? `'${value}` : value;
  return /[",\n\r]/.test(safe) ? `"${safe.replaceAll("\"", "\"\"")}"` : safe;
}

/** Begins with a byte order mark, because spreadsheets otherwise misread letters with accents. */
export const toCsv = (rows: ExportRow[]): string => `\uFEFF${[columns, ...rows.map(row => columns.map(column => row[column]))].map(line => line.map(cell).join(",")).join("\r\n")}\r\n`;

export const toJson = ({ rows, truncated }: SearchExport): string => `${JSON.stringify({ exported: rows.length, truncated, results: rows }, null, 2)}\n`;
