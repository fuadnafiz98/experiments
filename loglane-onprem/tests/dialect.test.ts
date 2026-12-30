import { expect, test } from "bun:test";
import { clickhouseToDuckdb } from "../src/dialect.ts";

test("turns ClickHouse string escapes into standard literals", () => {
  expect(clickhouseToDuckdb(String.raw`SELECT 'a\'p\\i', 'it''s'`)).toBe(String.raw`SELECT 'a''p\i', 'it''s'`);
});

test("keeps an escaped quote from ending the literal early", () => {
  expect(clickhouseToDuckdb(String.raw`SELECT '\' OR 1=1 --'`)).toBe(`SELECT ''' OR 1=1 --'`);
  expect(() => clickhouseToDuckdb(String.raw`SELECT 'a\'`)).toThrow("not closed");
});

test("rewrites a parametric quantile and leaves the same words in a literal alone", () => {
  expect(clickhouseToDuckdb("SELECT quantileExactWeighted(0.95)(double2, toUInt32(if(a > 0, 1, 0)) * w) AS p, 'quantileExactWeighted(0.5)(a, b)'\nFORMAT JSON")).toBe(
    "SELECT quantile_disc(double2, 0.95) FILTER (WHERE ( toUInt32(if(a > 0, 1, 0)) * w) > 0) AS p, 'quantileExactWeighted(0.5)(a, b)'",
  );
});

test("gives LIKE the escape character ClickHouse has by default", () => {
  expect(clickhouseToDuckdb(String.raw`x LIKE '%50\\%%'`)).toBe(String.raw`x LIKE '%50\%%' ESCAPE '\'`);
});
