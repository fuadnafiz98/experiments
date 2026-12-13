import { compare, outline } from "../lib/retrieval";
import { cases } from "../lib/cases";
import Playground from "./playground";

export default async function Page() {
  const example = cases.find(item => item.id === "credit")!;
  const initial = await compare({
    question: example.question, caseId: example.id, provider: "offline", backend: "exact", limit: 8, chunkSize: 360,
  });
  return <Playground initial={initial} outline={outline} />;
}
