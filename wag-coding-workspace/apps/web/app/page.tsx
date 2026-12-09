import Image from "next/image";
import Link from "next/link";
import { Badge } from "@workspace/ui/components/badge";
import { GuideLink } from "./guide-link";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card";
import { ArrowDownIcon, ArrowRightIcon, BadgeCheckIcon, CheckIcon, TerminalIcon } from "@workspace/ui/components/icons";
import { Separator } from "@workspace/ui/components/separator";

const guideSteps = [
  {
    id: "start-a-task",
    title: "Ask for a test",
    instruction: <>Open the workspace and choose <strong>Write a test</strong>. You can also enter a task in the message box.</>,
    result: <>The demo agent reads the greeting function and proposes a test. Open <strong>Files</strong> to inspect the starter project.</>,
    screenshot: "/guide/start-a-task.png",
    alt: "The workspace with the Write a test task and workload identity panel visible.",
  },
  {
    id: "review-a-change",
    title: "Review and apply the edit",
    instruction: <>Open <strong>Changes</strong> and select <strong>tests/greet-multiple.test.ts</strong> to see what the agent added. Choose <strong>Apply</strong> or <strong>Discard</strong>.</>,
    result: <>Applying the edit moves the new file into <strong>Files</strong>. The demo proposes test code for you to review.</>,
    screenshot: "/guide/review-a-change.png",
    alt: "The Changes tab showing the proposed test with lines added and Apply and Discard buttons.",
  },
  {
    id: "inspect-authorization",
    title: "Follow the authorization trail",
    instruction: <>Open <strong>Activity</strong> and look for <strong>Grant signed</strong>, <strong>Token exchanged</strong>, and the file action. Under <strong>Permissions</strong>, turn off <code>workspace:write</code> and try applying another proposal.</>,
    result: <>Activity shows which scope the agent used. With write access off, Apply reports <strong>Scope denied</strong> and keeps the proposal pending.</>,
    screenshot: "/guide/inspect-authorization.png",
    alt: "The Activity tab showing a file change, a token exchange and a signed workload grant.",
  },
];

export default function Home() {
  return <main id="top" className="mx-auto max-w-6xl px-5 sm:px-8">
    <header className="flex min-h-16 items-center justify-between gap-3 border-b border-border">
      <Link href="/" className="flex min-w-0 items-center gap-2 text-sm font-semibold text-title">
        <TerminalIcon className="size-4 shrink-0" />
        WAG Coding Workspace
      </Link>
      <GuideLink href="/workspace" variant="outline" size="sm">
        Open workspace <ArrowRightIcon />
      </GuideLink>
    </header>

    <section aria-labelledby="home-title" className="grid items-center gap-7 py-12 sm:py-18 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)] lg:gap-14">
      <div>
        <h1 id="home-title" className="max-w-[13ch] text-4xl leading-[1.07] font-semibold tracking-tight text-title sm:text-5xl lg:text-6xl">
          WAG Coding Workspace
        </h1>
        <p className="mt-4 max-w-md text-base leading-relaxed text-muted-foreground">
          Explore how Workload Authorization Grants (WAG) give a coding agent scoped access to a TypeScript project. Ask for an edit, review it, and see the permissions behind each file action.
        </p>
        <div className="mt-6 flex flex-wrap items-center gap-2">
          <GuideLink href="/workspace">Try the demo <ArrowRightIcon /></GuideLink>
          <GuideLink href="#walkthrough" variant="ghost">Read the walkthrough <ArrowDownIcon /></GuideLink>
        </div>
        <p className="mt-3 text-xs text-faint">The starter project runs in demo mode without an API key.</p>
      </div>
      <Card className="gap-0">
        <CardHeader>
          <Badge variant="destructive" className="mb-2"><BadgeCheckIcon /> WAG</Badge>
          <CardTitle className="text-xl text-destructive">Workload Authorization Grant</CardTitle>
          <CardDescription>Each file operation needs permission. Here’s what happens when the agent requests it.</CardDescription>
        </CardHeader>
        <CardContent className="pt-4">
          <ol className="grid gap-3 text-sm">
            <li className="grid grid-cols-[auto_1fr_auto] items-center gap-2">
              <BadgeCheckIcon className="size-4 text-destructive" />
              <span>Sign a grant for this agent</span>
              <Badge variant="destructive">60 seconds</Badge>
            </li>
            <li className="grid grid-cols-[auto_1fr_auto] items-center gap-2">
              <ArrowRightIcon className="size-4 text-faint" />
              <span>Exchange it for a scoped token</span>
              <Badge variant="secondary">120 seconds</Badge>
            </li>
            <li className="flex items-center gap-2">
              <CheckIcon className="size-4 text-success" />
              <span>Check the token before file access</span>
            </li>
          </ol>
          <GuideLink href="https://datatracker.ietf.org/doc/draft-carleton-workload-authz-grant/" target="_blank" rel="noreferrer"
            variant="link" className="mt-3 px-0 text-destructive">
            Read the WAG draft <ArrowRightIcon />
          </GuideLink>
        </CardContent>
      </Card>
    </section>

    <Separator />
    <section id="walkthrough" aria-labelledby="walkthrough-title" className="scroll-mt-6 py-10 sm:py-14">
      <h2 id="walkthrough-title" className="text-2xl font-semibold tracking-tight text-title">Walk through your first edit</h2>
      <p className="mt-2 text-base text-muted-foreground">Follow these steps in one workspace session.</p>
      <nav aria-label="Walkthrough steps" className="mt-4 flex flex-wrap gap-2">
        {guideSteps.map((step, index) => <GuideLink key={step.id} href={`#${step.id}`} variant="outline" size="sm">
          {index + 1}. {step.title}
        </GuideLink>)}
      </nav>
      <ol className="mt-7 divide-y divide-border border-y border-border">
        {guideSteps.map((step, index) => <li key={step.id} id={step.id} className="grid scroll-mt-6 gap-5 py-7 sm:py-9 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.9fr)] lg:items-start lg:gap-9">
          <div className="space-y-3">
            <Badge variant={index === 2 ? "destructive" : "secondary"}>Step {index + 1}</Badge>
            <h3 className="text-xl font-semibold tracking-tight text-title">{step.title}</h3>
            <p className="text-base leading-relaxed sm:text-sm">{step.instruction}</p>
            <p className="text-base leading-relaxed text-muted-foreground sm:text-sm">
              <strong className="text-title">What to expect.</strong> {step.result}
            </p>
            {index === 0 && <GuideLink href="/workspace" variant="outline" size="sm">Open workspace <ArrowRightIcon /></GuideLink>}
            {index === 2 && <GuideLink href="/workspace?panel=Activity" variant="outline" size="sm">Open Activity <ArrowRightIcon /></GuideLink>}
          </div>
          <figure className="overflow-hidden rounded-xl border border-border bg-panel">
            <Image src={step.screenshot} width={1440} height={900} unoptimized alt={step.alt} className="h-auto w-full" />
            <figcaption className="border-t border-border px-3 py-1">
              <GuideLink href={step.screenshot} target="_blank" rel="noreferrer" variant="link" size="sm"
                aria-label={`Open full-size screenshot for step ${index + 1}`}>Open full-size screenshot <ArrowRightIcon /></GuideLink>
            </figcaption>
          </figure>
        </li>)}
      </ol>
      <div className="mt-6 flex flex-wrap items-center gap-3">
        <GuideLink href="/workspace">Try it in the workspace <ArrowRightIcon /></GuideLink>
        <GuideLink href="#top" variant="ghost">Back to top</GuideLink>
      </div>
    </section>
  </main>;
}
