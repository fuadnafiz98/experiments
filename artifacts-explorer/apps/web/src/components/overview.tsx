import { Button } from "@workspace/ui/components/button";
import { ArrowRightIcon } from "@workspace/ui/components/icons";
import { AGENT_RUN_REPO, DEFAULT_FIXTURE_REPO } from "../../shared/fixtures";
import type { ArtifactsLocation } from "./kumo/artifacts/artifacts";

const tour: Array<{ label: string; detail: string; location: ArtifactsLocation }> = [
  {
    label: "Read an agent session",
    detail: "The prompt log, as rendered Markdown",
    location: { repo: AGENT_RUN_REPO, file: "session/prompt-log.md" },
  },
  {
    label: "Compare two agent attempts",
    detail: "agent/backoff against main, from the merge base",
    location: { repo: AGENT_RUN_REPO, tab: "compare", base: "main", head: "agent/backoff" },
  },
  {
    label: "Check the rejected attempt",
    detail: "agent/idempotency-key changed the public API",
    location: { repo: AGENT_RUN_REPO, tab: "compare", base: "main", head: "agent/idempotency-key" },
  },
  {
    label: "Preview eval results",
    detail: "A CSV table and an SVG chart",
    location: { repo: AGENT_RUN_REPO, file: "evals/results.csv" },
  },
  {
    label: "Go back to a tag",
    detail: "The tree at baseline-39-of-50",
    location: { repo: AGENT_RUN_REPO, ref: "baseline-39-of-50", file: "evals/pass-rate.svg" },
  },
  {
    label: "Read the history",
    detail: "Commits by people and by agents",
    location: { repo: DEFAULT_FIXTURE_REPO, tab: "commits" },
  },
];

const sources = [
  { href: "https://blog.cloudflare.com/artifacts-git-for-agents-beta/", label: "Artifacts: git for agents (beta launch)" },
  { href: "https://blog.cloudflare.com/scaling-artifacts-to-40-million-repos/", label: "Scaling Artifacts to 40 million repos (GA)" },
  { href: "https://developers.cloudflare.com/artifacts/guides/artifacts-sdk/", label: "Artifacts SDK guide" },
  { href: "https://artifacts.cloudflare.app/", label: "Cloudflare's live SDK demo" },
];

/** What Artifacts is, what this page shows, and a short tour of the fixture repositories. */
export function Overview({ onOpen }: { onOpen: (location: ArtifactsLocation) => void }) {
  return (
    <div className="flex flex-col gap-4">
      <section className="flex flex-col gap-1.5">
        <h2 className="font-semibold text-title">What Artifacts is</h2>
        <p className="text-muted-foreground">
          Cloudflare Artifacts is a versioned file system that speaks Git. A Worker creates, forks and reads repositories through a binding, and
          any Git client can clone them with a short-lived token. Cloudflare built it for agents: one repository per agent session or sandbox,
          or thousands of forks of one starting point.
        </p>
        <p className="text-muted-foreground">
          The SDK adds a Worker proxy with a per-route <code>authorize</code> policy, React hooks, loaders for the Kumo Artifacts block, diff
          helpers and an in-memory mock.
        </p>
      </section>

      <section className="flex flex-col gap-2">
        <h2 className="font-semibold text-title">Tour</h2>
        <div className="flex flex-col gap-1">
          {tour.map((step) => (
            <Button
              key={step.label}
              variant="ghost"
              className="h-auto justify-between py-2 text-left"
              onClick={() => onOpen(step.location)}
            >
              <span className="flex flex-col">
                <span>{step.label}</span>
                <span className="text-xs font-normal text-muted-foreground">{step.detail}</span>
              </span>
              <ArrowRightIcon />
            </Button>
          ))}
        </div>
        <p className="text-xs text-muted-foreground">
          The tour uses the fixture repositories. In Worker fixture mode, sign in as Maya to read agent-run-review; Guest is refused.
        </p>
      </section>

      <section className="flex flex-col gap-1.5">
        <h2 className="font-semibold text-title">On this page</h2>
        <ul className="flex list-disc flex-col gap-1 pl-4 text-muted-foreground">
          <li>The Kumo block reads files, branches, tags, history, commit diffs and compares through a typed loader adapter.</li>
          <li>Branches uses the SDK hooks directly to list every branch against the default branch.</li>
          <li>Requests shows each call the SDK makes and what the Worker answered.</li>
          <li>Access sends requests the read-only policy must refuse.</li>
        </ul>
      </section>

      <section className="flex flex-col gap-1.5">
        <h2 className="font-semibold text-title">Sources</h2>
        <ul className="flex flex-col gap-1">
          {sources.map((source) => (
            <li key={source.href}>
              <a className="text-sm underline underline-offset-4" href={source.href} target="_blank" rel="noreferrer">
                {source.label}
              </a>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
