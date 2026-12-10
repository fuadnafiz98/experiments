import { Badge } from "@workspace/ui/components/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card";
import { CodeBlock, CodeBlockContent, CodeBlockHeader, CodeBlockTitle } from "@workspace/ui/components/code-block";
import { ArrowRightIcon, CheckIcon, TerminalIcon } from "@workspace/ui/components/icons";
import { Separator } from "@workspace/ui/components/separator";
import { Trace, TraceIcon, TraceLine, TraceTitle } from "@workspace/ui/components/trace";
import { Header, OpenPlayground } from "./navigation";

const guide = [
  ["Choose a task", "Start with Fix the slug function. Every run starts with a fresh copy of the same Python project."],
  ["Read the run log", "Follow each Bash command and its output. The example runs the tests before and after applying a sample fix."],
  ["Inspect the result", "Open Changes for the diff or Files for the final source. Run another task to start over with the original project."],
];

export default function Home() {
  return <main className="mx-auto max-w-6xl px-5 sm:px-8">
    <Header />
    <section className="grid items-center gap-9 py-12 sm:py-18 lg:grid-cols-[1fr_0.85fr] lg:gap-16">
      <div>
        <h1 className="max-w-[13ch] text-4xl leading-[1.07] font-semibold tracking-tight text-title sm:text-5xl lg:text-6xl">
          Freehand Playground
        </h1>
        <p className="mt-4 max-w-md text-base leading-relaxed text-muted-foreground">
          Run Microsoft’s Freehand harness on a small Python project. Watch the agent use its Bash tool, then inspect the test output and code changes.
        </p>
        <div className="mt-6 flex flex-wrap items-center gap-4">
          <OpenPlayground />
          <a href="https://github.com/microsoft/FreeHand" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-title hover:underline">
            Upstream repository <ArrowRightIcon className="size-4" />
          </a>
        </div>
        <p className="mt-3 text-xs text-faint">The offline example needs no API key.</p>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Example run</CardTitle>
          <CardDescription>Fix the slug function and run the test suite again.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <Trace>
            <TraceLine><TraceIcon><TerminalIcon /></TraceIcon><TraceTitle>Read slug.py</TraceTitle></TraceLine>
            <TraceLine><TraceIcon><TerminalIcon /></TraceIcon><TraceTitle>Run the tests and apply the sample fix</TraceTitle></TraceLine>
            <TraceLine><TraceIcon><CheckIcon className="text-success" /></TraceIcon><TraceTitle>Run the tests again</TraceTitle></TraceLine>
          </Trace>
          <CodeBlock size="sm" className="bg-background">
            <CodeBlockHeader><CodeBlockTitle>Final test output</CodeBlockTitle><Badge variant="secondary" className="ml-auto bg-success-muted text-success">Passed</Badge></CodeBlockHeader>
            <CodeBlockContent>{"Ran 3 tests\n\nOK"}</CodeBlockContent>
          </CodeBlock>
        </CardContent>
      </Card>
    </section>
    <Separator />
    <section aria-labelledby="guide" className="py-9 sm:py-12">
      <h2 id="guide" className="text-2xl font-semibold tracking-tight text-title">Try a run</h2>
      <ol className="mt-5 grid gap-2 sm:grid-cols-3">
        {guide.map(([title, detail], index) => <li key={title}>
          <Card size="sm" className="h-full">
            <CardHeader>
              <Badge variant="secondary" className="mb-1">Step {index + 1}</Badge>
              <CardTitle>{title}</CardTitle>
              <CardDescription className="leading-relaxed">{detail}</CardDescription>
            </CardHeader>
          </Card>
        </li>)}
      </ol>
      <p className="mt-5 max-w-2xl text-sm text-muted-foreground">The playground limits Bash to commands for the sample project. In offline mode, a scripted model chooses the commands and Freehand runs them.</p>
    </section>
  </main>;
}
