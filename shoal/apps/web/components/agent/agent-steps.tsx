import { FileIcon, HistoryIcon, SearchIcon, TerminalIcon, UserIcon } from "@workspace/ui/components/icons";
import { Trace, TraceCollapsible, TraceCollapsibleContent, TraceCollapsibleTrigger, TraceDescription, TraceIcon, TraceLine, TraceTitle } from "@workspace/ui/components/trace";
import type { ToolStep } from "../../lib/contract";
import { formatMs, plural } from "../format";
import { ReefCallList } from "../reef-calls";

/** searchMemory and search_memory both read as "Search memory". */
function toolLabel(tool: string): string {
  const words = tool.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[_-]+/g, " ").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function ToolIcon({ tool }: { tool: string }) {
  const name = tool.toLowerCase();
  if (name.includes("search")) return <SearchIcon />;
  if (name.includes("document")) return <FileIcon />;
  if (name.includes("thread") || name.includes("timeline")) return <HistoryIcon />;
  return name.includes("person") || name.includes("people") ? <UserIcon /> : <TerminalIcon />;
}

export function AgentSteps({ steps, running }: { steps: ToolStep[]; running: boolean }) {
  if (!steps.length) return null;
  const total = steps.reduce((sum, step) => sum + step.ms, 0);
  const calls = steps.reduce((sum, step) => sum + step.reef.length, 0);
  return (
    <Trace>
      <TraceCollapsible>
        <TraceCollapsibleTrigger>
          <TraceLine status={running ? "running" : undefined}>
            <TraceTitle>{plural(steps.length, "step")}, {plural(calls, "Reef request")}</TraceTitle>
            <TraceDescription>{formatMs(total)}</TraceDescription>
          </TraceLine>
        </TraceCollapsibleTrigger>
        <TraceCollapsibleContent className="flex flex-col gap-2">
          {steps.map((step, index) => (
            <TraceCollapsible key={index}>
              <TraceCollapsibleTrigger>
                <TraceLine>
                  <TraceIcon><ToolIcon tool={step.tool} /></TraceIcon>
                  <TraceTitle>{toolLabel(step.tool)}</TraceTitle>
                  <TraceDescription>{formatMs(step.ms)}</TraceDescription>
                </TraceLine>
              </TraceCollapsibleTrigger>
              <TraceCollapsibleContent className="flex flex-col gap-3">
                <p className="text-sm">{step.summary}</p>
                <pre tabIndex={0} aria-label="Tool input" className="max-h-48 overflow-auto rounded-lg bg-panel p-3 text-xs whitespace-pre-wrap">{JSON.stringify(step.input, null, 2)}</pre>
                <ReefCallList calls={step.reef} />
              </TraceCollapsibleContent>
            </TraceCollapsible>
          ))}
        </TraceCollapsibleContent>
      </TraceCollapsible>
    </Trace>
  );
}
