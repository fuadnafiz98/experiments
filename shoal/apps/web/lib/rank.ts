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
