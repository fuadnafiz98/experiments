const TOKEN = /'(?:[^']|'')*'|"(?:[^"]|"")*"|\s+|[A-Za-z_][A-Za-z0-9_]*|[0-9]+(?:\.[0-9]+)?|--|\/\*|./gs;
const EVENTS = "FROM loglane.events";
const TIME = `CAST(date_part('epoch', "timestamp") * 1000 AS BIGINT)`;
const TIE = `COALESCE("insertId", "spanId", md5(concat_ws('|', "dataset", "type", "service", "level", "message", "error", "source", "traceId")))`;
const NEWEST = / ORDER BY "tsMs" DESC, "tieKey" DESC LIMIT ([0-9]+)$/;
const MIN_ALTERNATIVES = 3;

/** Splits SQL into tokens, with one space for each gap. Null when it has a comment or a kind of string that these rules do not read. */
function tokens(sql: string): string[] | null {
  const found = (sql.trim().match(TOKEN) ?? []).map((token) => (/^\s/.test(token) ? " " : token));
  return found.some((token) => ["--", "/*", "'", '"', "$", ";"].includes(token)) || /\b[ex]'/i.test(sql) ? null : found;
}

function groupEnd(list: string[], open: number): number {
  let depth = 0;
  for (let i = open; i < list.length; i++) {
    if (list[i] === "(") depth++;
    else if (list[i] === ")" && --depth === 0) return i;
  }
  return -1;
}

function split(list: string[], word: string): string[][] {
  const parts: string[][] = [[]];
  let depth = 0;
  for (const token of list) {
    if (token === "(") depth++;
    if (token === ")") depth--;
    if (depth === 0 && token.toUpperCase() === word) parts.push([]);
    else parts.at(-1)?.push(token);
  }
  return parts;
}

const trimmed = (list: string[]) => list.slice(list[0] === " " ? 1 : 0, list.at(-1) === " " ? -1 : undefined);

function equalities(alternative: string[]): Array<[expression: string, literal: string]> | null {
  const group = trimmed(alternative);
  if (group[0] !== "(" || groupEnd(group, 0) !== group.length - 1) return null;
  const pairs: Array<[string, string]> = [];
  for (const condition of split(group.slice(1, -1), "AND")) {
    const [left, right, ...rest] = split(condition, "=").map(trimmed);
    if (!left?.length || right?.length !== 1 || !right[0]?.startsWith("'") || rest.length || split(left, "OR").length > 1 || /[<>!]/.test(left.at(-1) ?? "")) return null;
    pairs.push([left.join(""), right[0]]);
  }
  return pairs;
}

/** `((a = 'x' AND b = 'y') OR (a = 'z' AND b = 'w') OR …)` as `(a, b) IN (('x', 'y'), ('z', 'w'), …)`, or null for any other group. */
function asMembership(group: string[]): string | null {
  const alternatives = split(group.slice(1, -1), "OR").map(equalities);
  if (alternatives.length < MIN_ALTERNATIVES || alternatives.some((pairs) => !pairs)) return null;
  const all = alternatives as Array<Array<[string, string]>>;
  const row = (values: string[]) => (values.length === 1 ? values[0] : `(${values.join(", ")})`);
  const expressions = row((all[0] ?? []).map(([expression]) => expression));
  if (all.some((pairs) => row(pairs.map(([expression]) => expression)) !== expressions)) return null;
  return `(${expressions} IN (${all.map((pairs) => row(pairs.map(([, literal]) => literal))).join(", ")}))`;
}

/** Turns long lists of alternatives into one lookup. Only conditions that must hold for a row to be kept change, where null and false mean the same. */
function mergeAlternatives(list: string[]): string {
  let out = "";
  let depth = 0;
  let clause = "";
  let previous = "";
  for (let i = 0; i < list.length; i++) {
    const token = list[i] as string;
    const word = token.toUpperCase();
    if (token === "(" && depth === 0 && clause === "WHERE" && (previous === "WHERE" || previous === "AND")) {
      const end = groupEnd(list, i);
      const next = (list.slice(end + 1).find((following) => following !== " ") ?? "").toUpperCase();
      const membership = end > 0 && ["", "AND", "GROUP", "ORDER", "LIMIT"].includes(next) ? asMembership(list.slice(i, end + 1)) : null;
      if (membership) {
        out += membership;
        i = end;
        previous = ")";
        continue;
      }
    }
    if (token === "(") depth++;
    if (token === ")") depth--;
    if (depth === 0 && ["SELECT", "FROM", "WHERE", "GROUP", "ORDER", "LIMIT"].includes(word)) clause = word;
    out += token;
    if (token !== " ") previous = word;
  }
  return out;
}

/** Finds the newest events by their time and key alone, then reads the other forty columns of those few rows only. */
function newestFirst(sql: string): string {
  const order = NEWEST.exec(sql);
  const from = sql.indexOf(` ${EVENTS} WHERE `);
  if (!order || from < 0 || sql.indexOf(EVENTS, from + EVENTS.length) >= 0) return sql;
  const columns = sql.slice(0, from);
  if (!columns.startsWith("SELECT ") || /'\s*FROM|DISTINCT/i.test(columns) || !columns.includes(`${TIME} AS "tsMs"`) || !columns.includes(`${TIE} AS "tieKey"`)) return sql;
  const where = sql.slice(from + EVENTS.length + 1, order.index);
  if (/ GROUP BY | HAVING | LIMIT | UNION /i.test(where.replaceAll(/'(?:[^']|'')*'/g, "''"))) return sql;
  return `${columns} ${EVENTS} WHERE rowid IN (SELECT rowid ${EVENTS}${where} ORDER BY "timestamp" DESC, ${TIME} DESC, ${TIE} DESC LIMIT ${order[1]}) ORDER BY "tsMs" DESC, "tieKey" DESC`;
}

/** Rewrites two shapes of Loglane's queries that DuckDB runs slowly into ones that give the same rows. Every other query stays as it is. */
export function optimize(sql: string): string {
  const list = tokens(sql);
  return list ? newestFirst(mergeAlternatives(list)) : sql;
}
