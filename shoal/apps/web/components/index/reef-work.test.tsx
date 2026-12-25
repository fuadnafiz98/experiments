/** What the two lists of Reef requests print. In apps/web, for its JSX settings: node --import tsx --test components/index/reef-work.test.tsx */
import assert from "node:assert/strict";
import { test } from "node:test";
import { renderToStaticMarkup } from "react-dom/server";
import type { ReefCall } from "../../lib/contract";
import { ReefCallList } from "../reef-calls";
import { Work } from "./search-plan";

const plan = "bm25-filtered (6548 documents) -> Filter -> Exact ranking -> Project";
const call: ReefCall = { namespace: "shoal-messages-2026", operation: "multi_query", description: "BM25(text) + BM25(text)", rows: 1, clientMs: 9, serverMs: 5, exhaustiveSearchCount: null };
const list = (values: Partial<ReefCall>) => renderToStaticMarkup(<ReefCallList calls={[{ ...call, ...values }]} />);
const work = (plans: string[]) => renderToStaticMarkup(<Work call={{ ...call, paths: ["bm25-filtered", "bm25-filtered"], plans }} />);
const times = (html: string, text: string) => html.split(text).length - 1;

test("the number of examined rows has a label only when it is known", () => {
  assert.doesNotMatch(list({}), /Examined|—/);
  assert.match(list({ exhaustiveSearchCount: 0 }), /Examined<\/dt><dd[^>]*>0</);
});

test("the whole name of a namespace shows, with its year", () => {
  assert.match(list({}), /<code[^>]*>shoal-messages-2026<\/code>/);
  assert.doesNotMatch(list({}), /truncate/);
});

test("a plan that a request repeats is printed once with a count", () => {
  const escaped = plan.replaceAll(">", "&gt;");
  for (const plans of [[plan, plan], [`${plan}\n${plan}`]]) {
    const html = work(plans);
    assert.equal(times(html, escaped), 1);
    assert.match(html, /2 times/);
  }
  const different = work([plan, "candidates (3 documents) -> Project"]);
  assert.equal(times(different, escaped), 1);
  assert.match(different, /candidates \(3 documents\)/);
  assert.doesNotMatch(different, /times/);
});
