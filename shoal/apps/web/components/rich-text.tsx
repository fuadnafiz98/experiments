import { Fragment } from "react";
import { useWorkspace } from "./workspace-provider";

const INLINE = /(\*\*[^*]+\*\*|`[^`]+`|\[\d+(?:,\s*\d+)*\]|(?<!\w)@[a-z\d]+(?:[._-][a-z\d]+)*)/gi;

type RenderCitation = (n: number) => React.ReactNode;

/** Handles are shown as the person's name. */
function Mention({ handle }: { handle: string }) {
  const person = useWorkspace().session?.people.find((candidate) => candidate.handle === handle.toLowerCase());
  return person ? <strong title={`@${handle}`}>{person.name}</strong> : `@${handle}`;
}

/** One line of text with bold, code, mentions and citations. */
export function InlineText({ text, citation }: { text: string; citation?: RenderCitation }) {
  return text.split(INLINE).map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) return <strong key={index}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) return <code key={index}>{part.slice(1, -1)}</code>;
    if (/^@\w/.test(part)) return <Mention key={index} handle={part.slice(1)} />;
    if (citation && /^\[\d/.test(part)) return part.slice(1, -1).split(",").map((n) => <Fragment key={`${index}-${n}`}>{citation(Number(n))}</Fragment>);
    return part;
  });
}

/**
 * The small part of Markdown that messages, documents and answers use: headings, lists, quotes, code fences, bold and code.
 * Text never becomes HTML. `citation` renders [1] style markers.
 */
export function RichText({ text, citation }: { text: string; citation?: RenderCitation }) {
  const fences = text.split(/^```.*$/m);
  return (
    <div className="flex min-w-0 flex-col gap-2 leading-relaxed wrap-anywhere">
      {fences.map((section, position) => position % 2 === 1
        ? <pre key={position} className="overflow-x-auto rounded-lg bg-panel p-3 text-xs">{section.trim()}</pre>
        : blocks(section).map((block, index) => <Block key={`${position}-${index}`} block={block} citation={citation} />))}
    </div>
  );
}

type BlockKind = "text" | "heading" | "bullets" | "numbers" | "quote";
interface TextBlock { kind: BlockKind; lines: string[]; start?: number }

const PREFIX: Record<Exclude<BlockKind, "text">, RegExp> = { heading: /^#{1,6}\s+/, bullets: /^\s*[-*•]\s+/, numbers: /^\s*\d+[.)]\s+/, quote: /^>\s?/ };

function kindOf(line: string): BlockKind {
  if (PREFIX.heading.test(line)) return "heading";
  if (PREFIX.bullets.test(line)) return "bullets";
  if (PREFIX.numbers.test(line)) return "numbers";
  return PREFIX.quote.test(line) ? "quote" : "text";
}

function blocks(text: string): TextBlock[] {
  const result: TextBlock[] = [];
  let open: TextBlock | null = null;
  for (const line of text.split("\n")) {
    if (!line.trim()) { open = null; continue; }
    const kind = kindOf(line);
    const content = kind === "text" ? line : line.replace(PREFIX[kind], "");
    if (open && open.kind === kind && kind !== "heading") open.lines.push(content);
    else { open = { kind, lines: [content], start: kind === "numbers" ? parseInt(line.trim(), 10) : undefined }; result.push(open); }
  }
  return result;
}

function Block({ block: { kind, lines, start }, citation }: { block: TextBlock; citation?: RenderCitation }) {
  if (kind === "text") return <p className="whitespace-pre-wrap"><InlineText text={lines.join("\n")} citation={citation} /></p>;
  if (kind === "heading") return <h3 className="mt-2 font-semibold text-title first:mt-0"><InlineText text={lines[0] ?? ""} citation={citation} /></h3>;
  if (kind === "quote") return <blockquote className="border-l pl-3 whitespace-pre-wrap text-muted-foreground"><InlineText text={lines.join("\n")} citation={citation} /></blockquote>;
  const items = lines.map((line, index) => <li key={index}><InlineText text={line} citation={citation} /></li>);
  if (kind === "bullets") return <ul className="flex list-disc flex-col gap-1 pl-5">{items}</ul>;
  // Text between two items splits a list, and the second part goes on counting.
  return <ol start={start} className="flex list-decimal flex-col gap-1 pl-5">{items}</ol>;
}

/** Search snippets arrive with <mark> around matched terms. Everything else in them is plain text. */
export function Highlighted({ snippet }: { snippet: string }) {
  return snippet.split(/(<mark>.*?<\/mark>)/gs).map((part, index) => part.startsWith("<mark>")
    ? <mark key={index} className="rounded-sm bg-warning-muted px-0.5 text-foreground">{part.slice(6, -7)}</mark>
    : part);
}
