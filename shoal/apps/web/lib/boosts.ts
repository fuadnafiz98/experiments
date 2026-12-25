/**
 * Orders that mix how well a text matches with what kind of message it is: new ones, decisions, pinned ones and those from the
 * person's own channels. Reef computes the sum, and Shoal explains the same sum from its own data.
 */
import type { SearchRequest, SearchScope, Why } from "./contract";
import { timeAttribute } from "./namespaces";
import type { Ranked } from "./rank";
import type { Match, Query } from "./scoped";

export type BoostedSort = Extract<SearchRequest["sort"], "recent" | "decisions">;
export const isBoosted = (sort: SearchRequest["sort"]): sort is BoostedSort => sort === "recent" || sort === "decisions";

/** The best match of all counts this much, others in proportion. */
const matchPoints = 10;
/** After this many days a message has half of its points for being new. */
const halfNewDays = 90;
const dayMs = 86_400_000;

const pointsFor: Record<BoostedSort, { recent: number; decision: number; pinned: number; own: number }> = {
  recent: { recent: 5, decision: 0, pinned: 1, own: 0.5 },
  decisions: { recent: 1, decision: 6, pinned: 3, own: 0.5 },
};

/** The start of today, so that all pages of one search agree. */
export const today = (): string => `${new Date().toISOString().slice(0, 10)}T00:00:00.000Z`;

/** Points of each match, rounded so that many matches share a value and the expression stays short. */
export function matchScores(ranked: Ranked[], best: number): Map<string, number> {
  return new Map(ranked.map(({ id, score }) => [id, best > 0 ? Math.max(0.1, Math.round(matchPoints * 10 * score / best) / 10) : matchPoints]));
}

const hasDecisions = (scope: SearchScope) => scope === "messages" || scope === "memory";

/**
 * The order as a rank expression. The points of the match come from a search before it as sets of ids, because Reef reads every
 * text of the namespace when a sum contains BM25 next to anything else.
 */
export function rankExpression(scope: SearchScope, sort: BoostedSort | "relevance", scores: Map<string, number>, ownChannelIds: string[]): Query["rank_by"] {
  const idsBy = new Map<number, string[]>();
  for (const [id, score] of scores) idsBy.set(score, [...idsBy.get(score) ?? [], id]);
  const parts: unknown[] = [...idsBy].map(([score, ids]) => ["Product", score, ["id", "In", ids]]);
  if (sort !== "relevance") {
    const points = pointsFor[sort];
    parts.push(["Product", points.recent, ["Decay", ["Dist", ["Attribute", timeAttribute[scope]], today()], { midpoint: `${halfNewDays}d` }]]);
    if (points.decision && hasDecisions(scope)) parts.push(["Product", points.decision, ["kind", "Eq", "decision"]]);
    if (scope === "messages") parts.push(["Product", points.pinned, ["pinned", "Eq", true]]);
    if (ownChannelIds.length) parts.push(["Product", points.own, ["channel_id", "In", ownChannelIds]]);
  }
  return ["Sum", parts] as unknown as Query["rank_by"];
}

/**
 * A rank expression that puts rows into a given order. Each row gets a number that falls with its place, written as a sum of powers of
 * two, so that nine parts are enough for 400 rows.
 */
export function orderExpression(ids: string[]): Query["rank_by"] {
  const parts: unknown[] = [];
  for (let power = 1; power <= ids.length; power *= 2) parts.push(["Product", power, ["id", "In", ids.filter((_, index) => Math.floor((ids.length - index) / power) % 2 === 1)]]);
  return ["Sum", parts] as unknown as Query["rank_by"];
}

/** The same sum in words. `match` is null when no text was searched. */
export function explainPoints(scope: SearchScope, sort: BoostedSort, row: Match["row"], match: number | null, ownChannelIds: string[]): Why["points"] {
  const points = pointsFor[sort];
  const distance = Math.abs(Date.parse(String(row[timeAttribute[scope]])) - Date.parse(today())) / dayMs;
  const all = [
    { label: "Match", points: match ?? 0 },
    { label: "Recent", points: points.recent / (1 + distance / halfNewDays) },
    { label: "Decision", points: hasDecisions(scope) && row.kind === "decision" ? points.decision : 0 },
    { label: "Pinned", points: scope === "messages" && row.pinned ? points.pinned : 0 },
    { label: "Your channel", points: ownChannelIds.includes(String(row.channel_id)) ? points.own : 0 },
  ];
  return all.map(item => ({ ...item, points: Math.round(item.points * 10) / 10 })).filter(item => item.points > 0);
}
