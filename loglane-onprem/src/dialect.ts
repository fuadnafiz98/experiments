/**
 * Loglane writes two SQL dialects: DataFusion's for the event lake and ClickHouse's for Analytics Engine.
 * DuckDB runs the first with the macros below. The second also needs its string literals and its
 * parametric quantiles rewritten, which `clickhouseToDuckdb` does on tokens, never inside a literal.
 */
export const MACROS = [
  "approx_distinct(x) AS approx_count_distinct(x)",
  "approx_percentile_cont(x, q) AS approx_quantile(CAST(x AS DOUBLE), q)",
  "regexp_like(s, p) AS regexp_matches(s, p), (s, p, f) AS regexp_matches(s, p, f)",
  "toDateTime(x) AS CAST(to_timestamp(x) AS TIMESTAMP)",
  "toUnixTimestamp(x) AS CAST(floor(epoch(x)) AS BIGINT)",
  "toUInt32(x) AS CAST(trunc(x) AS UBIGINT)",
  "toString(x) AS CAST(x AS VARCHAR)",
  "startsWith(s, p) AS starts_with(s, p)",
  "endsWith(s, p) AS ends_with(s, p)",
  "countIf(c) AS count(*) FILTER (WHERE c)",
  "current_setting(name) AS error('Settings cannot be read')",
  "sumIf(x, c) AS coalesce(sum(x) FILTER (WHERE c), 0)",
];

type Token = { kind: "string" | "space" | "other"; text: string };

const ESCAPES: Record<string, string> = { n: "\n", t: "\t", r: "\r", b: "\b", f: "\f", "0": "\0" };

function tokenize(sql: string): Token[] {
  const tokens: Token[] = [];
  let i = 0;
  while (i < sql.length) {
    if (sql[i] === "'") {
      let value = "";
      i++;
      for (;;) {
        if (i >= sql.length) throw new Error("A string is not closed");
        if (sql[i] === "\\") {
          const next = sql[i + 1] ?? "";
          value += ESCAPES[next] ?? next;
          i += 2;
        } else if (sql[i] === "'" && sql[i + 1] === "'") {
          value += "'";
          i += 2;
        } else if (sql[i] === "'") {
          i++;
          break;
        } else value += sql[i++];
      }
      tokens.push({ kind: "string", text: value });
      continue;
    }
    const match = /^(\s+|"(?:[^"]|"")*"|[A-Za-z_][A-Za-z0-9_]*|[0-9]+(?:\.[0-9]+)?|.)/s.exec(sql.slice(i))?.[0] as string;
    tokens.push({ kind: /^\s/.test(match) ? "space" : "other", text: match });
    i += match.length;
  }
  return tokens;
}

const quote = (value: string) => `'${value.replaceAll("'", "''")}'`;

function closing(tokens: Token[], open: number): number {
  let depth = 0;
  for (let i = open; i < tokens.length; i++) {
    const token = tokens[i] as Token;
    if (token.kind !== "other") continue;
    if (token.text === "(") depth++;
    else if (token.text === ")" && --depth === 0) return i;
  }
  throw new Error("A parenthesis is not closed");
}

function splitArguments(tokens: Token[]): Token[][] {
  const out: Token[][] = [[]];
  let depth = 0;
  for (const token of tokens) {
    if (token.kind === "other") {
      if (token.text === "(") depth++;
      else if (token.text === ")") depth--;
      else if (token.text === "," && depth === 0) {
        out.push([]);
        continue;
      }
    }
    out.at(-1)?.push(token);
  }
  return out;
}

function render(tokens: Token[]): string {
  let out = "";
  let previous = "";
  for (let i = 0; i < tokens.length; i++) {
    const token = tokens[i] as Token;
    if (token.kind === "string") {
      out += quote(token.text) + (/^i?like$/i.test(previous) ? " ESCAPE '\\'" : "");
      previous = "";
      continue;
    }
    if (token.text === "quantileExactWeighted" && tokens[i + 1]?.text === "(") {
      const levelEnd = closing(tokens, i + 1);
      const end = closing(tokens, levelEnd + 1);
      const level = render(tokens.slice(i + 2, levelEnd));
      const [value, weight] = splitArguments(tokens.slice(levelEnd + 2, end));
      if (!value || !weight) throw new Error("quantileExactWeighted takes a value and a weight");
      out += `quantile_disc(${render(value)}, ${level}) FILTER (WHERE (${render(weight)}) > 0)`;
      i = end;
      continue;
    }
    out += token.text;
    if (token.kind !== "space") previous = token.text;
  }
  return out;
}

export function clickhouseToDuckdb(sql: string): string {
  return render(tokenize(sql.replace(/\s*FORMAT JSON\s*$/, "")));
}
