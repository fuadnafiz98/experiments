/** Merging of ranked lists that come from different namespaces and different ranking functions. */

export interface Ranked { id: string; score: number }

/** Merges lists scored by the same function, best first. */
export function mergeByScore<Item extends Ranked>(lists: Item[][], order: "highest" | "lowest"): Item[] {
  return lists.flat().sort((a, b) => (order === "highest" ? b.score - a.score : a.score - b.score) || (a.id < b.id ? -1 : 1));
}

/** The weight of a list, the same for all its items or different for each. */
export type Weight = number | ((id: string) => number);

/** Reciprocal rank fusion: an item earns weight / (constant + rank) from every list that contains it. */
export function fuse(lists: Ranked[][], weights: Weight[] = lists.map(() => 1), constant = 60): Ranked[] {
  const scores = new Map<string, number>();
  lists.forEach((list, position) => {
    const weight = weights[position];
    list.forEach(({ id }, index) => scores.set(id, (scores.get(id) ?? 0) + (typeof weight === "number" ? weight : weight(id)) / (constant + index + 1)));
  });
  return mergeByScore([[...scores].map(([id, score]) => ({ id, score }))], "highest");
}

/**
 * Merges lists that are each in the right order already, but whose places cannot be compared, for example of years that Reef fused
 * one by one. Again and again the best first item of all lists comes next, so no list changes its own order.
 */
export function interleave<Item>(lists: Item[][], valueOf: (item: Item) => number): Item[] {
  const next = lists.map(() => 0);
  const result: Item[] = [];
  for (let left = lists.reduce((sum, list) => sum + list.length, 0); left > 0; left--) {
    let best = -1;
    for (let i = 0; i < lists.length; i++) {
      if (next[i]! < lists[i]!.length && (best < 0 || valueOf(lists[i]![next[i]!]!) > valueOf(lists[best]![next[best]!]!))) best = i;
    }
    result.push(lists[best]![next[best]!++]!);
  }
  return result;
}

/** The place in the second of two fused lists, from the fused score and the place in the first. Null when the two do not fit together. */
export function secondPlace(fused: number, first: number, weights: [number, number], constant = 60): number | null {
  const rest = fused - weights[0] / (constant + first);
  const place = weights[1] / rest - constant;
  return rest > 1e-9 && Math.abs(place - Math.round(place)) < 0.05 ? Math.round(place) : null;
}
