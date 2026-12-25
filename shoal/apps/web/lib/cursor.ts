/** Where the next page of a search begins. Lists by time go on after a row, all others after a number of results. */
export type Position = { offset: number } | { ts: string; id: string };

/** The number of results that one search can reach. */
export const deepest = 10_000;

export const cursorFor = (position: Position): string => Buffer.from(JSON.stringify("offset" in position ? [position.offset] : [position.ts, position.id])).toString("base64url");

/**
 * Reads a cursor that came back from the browser, and checks it like any other input.
 * A cursor holds no permission, so every page is filtered again.
 */
export function readCursor(cursor: string): Position {
  try {
    const value: unknown = JSON.parse(Buffer.from(cursor, "base64url").toString());
    if (Array.isArray(value) && value.length === 1 && Number.isInteger(value[0]) && value[0] >= 0 && value[0] <= deepest) return { offset: value[0] };
    if (Array.isArray(value) && value.length === 2 && /^\d{4}-\d{2}-\d{2}T[\d:.]{8,12}Z$/.test(value[0]) && !Number.isNaN(Date.parse(value[0])) && typeof value[1] === "string" && /^[\w~-]{1,80}$/.test(value[1])) return { ts: value[0], id: value[1] };
  } catch {}
  throw new Error("This is not a cursor.");
}

export function isCursor(cursor: string): boolean {
  try { return Boolean(readCursor(cursor)); } catch { return false; }
}
