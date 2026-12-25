import type { Facet, Why } from "../../lib/contract";

/** The days of a month as they are written into the date filter. */
export function monthRange(month: string): { from: string; to: string } {
  const [year, number] = month.split("-").map(Number) as [number, number];
  return { from: `${month}-01`, to: new Date(Date.UTC(year, number, 0)).toISOString().slice(0, 10) };
}

/** Every month between the first and the last, so that quiet ones leave a gap. */
export function everyMonth(values: Facet["values"]): { month: string; count: number }[] {
  const counts = new Map(values.map(({ value, count }) => [value, count]));
  const months = [...counts.keys()].sort();
  const [first, last] = [months[0], months.at(-1)];
  if (!first || !last) return [];
  const result: { month: string; count: number }[] = [];
  const [year, number] = first.split("-").map(Number) as [number, number];
  for (let index = 0; ; index++) {
    const month = new Date(Date.UTC(year, number - 1 + index, 1)).toISOString().slice(0, 7);
    result.push({ month, count: counts.get(month) ?? 0 });
    if (month >= last) return result;
  }
}

const points = (value: number) => value.toLocaleString(undefined, { maximumFractionDigits: 1 });

/** Whole sentences, in the order in which the place came about. */
export function reasonsOf({ words, wordPlace, meaningPlace, within, fusedBy, points: parts, reranked }: Why): string[] {
  const among = within ? ` among the matches of ${within}` : "";
  const both = wordPlace !== null && meaningPlace !== null;
  return [
    ...(words.length ? [`Contains ${words.join(", ")}.`] : []),
    // Reef combines the lists when its own embedding model compares the texts. That one counts words and only orders the matches again.
    ...(both && fusedBy === "reef" ? [`Place ${wordPlace} by words and ${meaningPlace} by similarity among the ${within ? `messages of ${within}` : "texts"} that contain any of the words. Reef combined the two.`]
      : both ? [`Place ${wordPlace} by words and ${meaningPlace} by meaning${among}.${fusedBy ? " Shoal combined the two." : ""}`]
      : wordPlace !== null ? [`Place ${wordPlace} by words${among}.`] : meaningPlace !== null ? [`Place ${meaningPlace} by meaning${among}.`] : []),
    ...(parts.length ? [`${parts.map((part) => `${part.label} ${points(part.points)}`).join(" + ")} = ${points(parts.reduce((sum, part) => sum + part.points, 0))} points.`] : []),
    ...(reranked ? [`Place ${reranked.from} before reranking, which found ${Math.round(reranked.score * 100)}% of the words in it.`] : []),
  ];
}
