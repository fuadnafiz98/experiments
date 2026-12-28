import { expect, test } from "bun:test";
import { DuckDBInstance } from "@duckdb/node-api";
import { optimize } from "../src/optimize.ts";

const TIME = `CAST(date_part('epoch', "timestamp") * 1000 AS BIGINT) AS "tsMs"`;
const TIE = `COALESCE("insertId", "spanId", md5(concat_ws('|', "dataset", "type", "service", "level", "message", "error", "source", "traceId"))) AS "tieKey"`;
const newest = (where: string, limit: number) => `SELECT "message", ${TIME},\n ${TIE}\nFROM loglane.events\nWHERE ${where}\nORDER BY "tsMs" DESC, "tieKey" DESC\nLIMIT ${limit}`;

async function database() {
  const connection = await (await DuckDBInstance.create(":memory:")).connect();
  await connection.run("CREATE SCHEMA loglane");
  await connection.run(`CREATE TABLE loglane.events AS SELECT
    'w' AS "workspaceId", CASE WHEN i % 11 = 0 THEN NULL ELSE 'k' || (i * 7919 % 5000) END AS "insertId", 's' || i AS "spanId", 'd' AS "dataset", 'log' AS "type",
    CASE WHEN i % 5 = 0 THEN NULL ELSE 'svc' || (i % 4) END AS "service", 'info' AS "level", CASE WHEN i % 7 = 0 THEN NULL ELSE 'm ' || (i % 9) END AS "message",
    NULL::VARCHAR AS "error", 'http' AS "source", NULL::VARCHAR AS "traceId", TIMESTAMP '2026-01-01' + to_milliseconds((i // 6)::BIGINT) AS "timestamp"
    FROM range(5000) t(i)`);
  return async (sql: string) => (await connection.runAndReadAll(sql)).getRowsJson();
}

test("finds the same newest events, in the same order, when many share a millisecond", async () => {
  const rows = await database();
  for (const where of [`"workspaceId" = 'w'`, `"service" = 'svc1' AND strpos(lower("message"), 'order by') = 0`, `"message" = 'none'`]) {
    const sql = newest(where, 101);
    expect(optimize(sql)).toContain("rowid IN");
    expect(await rows(optimize(sql))).toEqual(await rows(sql));
  }
});

test("reads a list of alternatives as one lookup", async () => {
  const rows = await database();
  const count = (condition: string) => `SELECT "service", COUNT(*) AS n FROM loglane.events WHERE "workspaceId" = 'w' AND ${condition} GROUP BY "service" ORDER BY "service"`;
  const single = count(`(("service" = 'svc1') OR ("service" = 'svc2') OR ("service" = 'it''s'))`);
  expect(optimize(single)).toContain(`("service" IN ('svc1', 'svc2', 'it''s'))`);
  const pairs = count(`(("message" = 'm 1' AND "service" = 'svc1') OR ("message" = 'm 2' AND "service" = 'svc2') OR ("message" = 'm 3' AND "service" = 'a) OR (b'))`);
  expect(optimize(pairs)).toContain(`(("message", "service") IN (('m 1', 'svc1'), ('m 2', 'svc2'), ('m 3', 'a) OR (b')))`);
  for (const sql of [single, pairs]) expect(await rows(optimize(sql))).toEqual(await rows(sql));
});

test("leaves every other query alone", () => {
  const where = (condition: string) => `SELECT 1 FROM loglane.events WHERE ${condition}`;
  const three = `(("a" = 'x') OR ("a" = 'y') OR ("a" = 'z'))`;
  for (const sql of [
    where(`NOT ${three}`),
    where(`${three} OR "b" = 'c'`),
    where(`(NOT ${three})`),
    where(`(("a" = 'x') OR ("b" = 'y') OR ("a" = 'z'))`),
    where(`(("a" = 'x') OR ("a" != 'y') OR ("a" = 'z'))`),
    where(`(("a" >= 'x') OR ("a" >= 'y') OR ("a" >= 'z'))`),
    where(`(("a" = 1) OR ("a" = 2) OR ("a" = 3))`),
    where(`(("a" = 'x') OR ("a" = 'y'))`),
    where(`"m" = '${three.replaceAll("'", "''")}'`),
    `SELECT ${three} AS s FROM loglane.events`,
    `SELECT "message" FROM loglane.events WHERE "a" = 'b' ORDER BY "tsMs" DESC, "tieKey" DESC LIMIT 5`,
    `SELECT 1 /* ${three} */ FROM loglane.events WHERE ${three}`,
    `SELECT 1 FROM loglane.events WHERE "a" = e'\\'' AND ${three}`,
  ])
    expect(optimize(sql)).toBe(sql);
});
