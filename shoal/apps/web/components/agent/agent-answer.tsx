import Link from "next/link";
import { Badge } from "@workspace/ui/components/badge";
import { Item, ItemContent, ItemDescription, ItemGroup, ItemMedia, ItemTitle } from "@workspace/ui/components/item";
import { Tooltip, TooltipContent, TooltipTrigger } from "@workspace/ui/components/tooltip";
import type { AgentMessage } from "../../lib/agent";
import type { Citation } from "../../lib/contract";
import { formatDate, formatMs, sourceHref } from "../format";
import { RichText } from "../rich-text";
import { messageText } from "./conversation";
import { AgentSteps } from "./agent-steps";

export function AgentAnswerView({ message, streaming }: { message: AgentMessage; streaming: boolean }) {
  const steps = message.parts.flatMap((part) => part.type === "data-step" ? part.data : []);
  const answer = message.parts.flatMap((part) => part.type === "data-answer" ? part.data : [])[0];
  const text = messageText(message) || answer?.answer || "";
  const citations = answer?.citations ?? [];
  const cited = new Map(citations.map((citation) => [citation.n, citation]));
  return (
    <div className="flex w-full min-w-0 flex-col gap-4">
      <AgentSteps steps={answer?.steps ?? steps} running={streaming && !text} />
      {text && <RichText text={text} citation={(n) => <CitationMark n={n} citation={cited.get(n)} />} />}
      {citations.length > 0 && <Sources citations={citations} />}
      {answer && <p className="text-xs text-muted-foreground">Answered in {formatMs(answer.tookMs)} by {answer.mode === "live" ? answer.model ?? "the configured model" : "the demo planner, without a model"}</p>}
    </div>
  );
}

function CitationMark({ n, citation }: { n: number; citation: Citation | undefined }) {
  if (!citation) return <Badge variant="secondary" className="mx-0.5 h-4 px-1.5">{n}</Badge>;
  return (
    <Tooltip>
      <TooltipTrigger render={<Badge variant="secondary" className="mx-0.5 h-4 px-1.5" render={<Link href={sourceHref(citation)} aria-label={`Source ${n}: ${citation.label}`} />} />}>{n}</TooltipTrigger>
      <TooltipContent className="flex-col items-start"><span>{citation.label}</span><span className="line-clamp-3">{citation.quote}</span></TooltipContent>
    </Tooltip>
  );
}

function Sources({ citations }: { citations: Citation[] }) {
  return (
    <section aria-label="Sources" className="flex flex-col gap-2">
      <h3 className="text-xs text-muted-foreground">Sources</h3>
      <ItemGroup className="gap-1">
        {citations.map((citation) => (
          <div key={citation.n} role="listitem">
          <Item size="xs" variant="muted" render={<Link href={sourceHref(citation)} />}>
            <ItemMedia><Badge variant="secondary">{citation.n}</Badge></ItemMedia>
            <ItemContent className="min-w-0">
              <ItemTitle className="flex w-full min-w-0"><span className="truncate">{citation.label}</span><span className="ml-auto shrink-0 text-xs text-muted-foreground tabular-nums">{formatDate(citation.ts)}</span></ItemTitle>
              <ItemDescription>{citation.quote}</ItemDescription>
            </ItemContent>
          </Item>
          </div>
        ))}
      </ItemGroup>
    </section>
  );
}
