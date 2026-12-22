/** Long-form shared documents, some of which carry a planted fact. */
import { type DocumentFact, documentFacts, problems, type ProblemFact } from "./facts";
import { paragraph } from "./chatter";
import type { Random } from "./random";

export interface DraftDocument { title: string; channel: string; body: string; fact: DocumentFact | null }

const headings: Record<DocumentFact["kind"], string[]> = {
  spec: ["Purpose", "Requirements", "Design", "Interfaces", "Limits", "Testing", "Rollout", "Open points"],
  guide: ["Who this is for", "Before you start", "Steps", "What can go wrong", "Checklist", "Contacts"],
  report: ["Summary", "Method", "Findings", "Discussion", "Recommendations", "Data"],
};

function article(random: Random, title: string, kind: DocumentFact["kind"], sentence: string | null): string {
  const chosen = headings[kind].slice(0, random.int(4, headings[kind].length));
  const carrier = random.int(1, chosen.length - 1);
  const sections = chosen.map((heading, index) => {
    const paragraphs = Array.from({ length: random.int(1, 3) }, () => paragraph(random));
    if (index === carrier && sentence) paragraphs.splice(random.int(0, paragraphs.length), 0, `${sentence} ${paragraph(random)}`);
    return `## ${heading}\n\n${paragraphs.join("\n\n")}`;
  });
  return `# ${title}\n\n${sections.join("\n\n")}`;
}

function postmortem(random: Random, problem: ProblemFact): DraftDocument {
  const title = `Postmortem: ${problem.topic}`;
  const body = [
    `# ${title}`,
    `## What happened\n\n${problem.problem} ${paragraph(random)}`,
    `## Cause\n\n${problem.cause} ${paragraph(random)}`,
    `## Timeline\n\n${Array.from({ length: random.int(3, 6) }, (_, i) => `- ${String(8 + i).padStart(2, "0")}:${random.int(10, 59)} ${paragraph(random).split(". ")[0]}.`).join("\n")}`,
    `## Fix\n\n${problem.solution} ${paragraph(random)}`,
    `## Follow-up\n\n${paragraph(random)}`,
  ].join("\n\n");
  return { title, channel: problem.solutionChannel ?? problem.channel, body, fact: null };
}

const noteThemes = ["weekly", "planning", "retrospective", "customer call", "design review", "quarterly review"];

function meetingNotes(random: Random, channel: string, number: number): DraftDocument {
  const title = `${channel} ${random.pick(noteThemes)} notes ${number}`;
  const items = Array.from({ length: random.int(3, 9) }, (_, i) => `## Item ${i + 1}\n\n${paragraph(random)}\n\n${paragraph(random)}`);
  return { title, channel, body: `# ${title}\n\n${items.join("\n\n")}`, fact: null };
}

export function draftDocuments(random: Random, channels: string[], notes: number): DraftDocument[] {
  return [
    ...documentFacts.map(fact => ({ title: fact.title, channel: fact.channel, body: article(random, fact.title, fact.kind, fact.sentence), fact })),
    ...problems.slice(0, 20).map(problem => postmortem(random, problem)),
    ...Array.from({ length: notes }, (_, i) => meetingNotes(random, random.pick(channels), i + 1)),
  ];
}
