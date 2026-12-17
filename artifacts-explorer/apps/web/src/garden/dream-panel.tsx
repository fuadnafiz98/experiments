import { useState } from "react";
import { useCompareBranches, useRefs } from "@cloudflare/artifacts/react";
import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { InfoIcon, SparklesIcon } from "@workspace/ui/components/icons";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { Spinner } from "@workspace/ui/components/spinner";
import { toast } from "@workspace/ui/components/toast";
import { STRATEGIES, type Strategy } from "../../shared/garden/memory";
import { postAction, shortHash, subjectOf, useLive, type Workspace } from "./garden-data";
import { PatchLines, Section } from "./memory-views";

interface DreamResult {
  branch: string;
  strategy: Strategy;
  claude: { worded: number; error?: string } | null;
  plan: { steps: string[]; merged: number; resolved: number; promoted: string[]; dropped: string[] };
}

/**
 * Dreaming: a scripted consolidation writes a dream/<date> branch (merge
 * duplicates, promote repeated mistakes to lessons, drop stale items). Review
 * it with compareBranches from the merge base, then approve or discard.
 */
export function DreamPanel({
  workspace,
  canWrite,
  claude,
  onReview,
}: {
  workspace: Workspace;
  canWrite: boolean;
  claude: boolean;
  onReview: (base: string, head: string) => void;
}) {
  const { afterWrite } = useLive();
  const refs = useRefs({ namespace: workspace.namespace, repo: workspace.repo });
  const dreams = (refs.data?.branches ?? []).filter((branch) => branch.name.startsWith("dream/")).map((branch) => branch.name).sort().reverse();
  const [picked, setPicked] = useState<string | null>(null);
  const [strategy, setStrategy] = useState<Strategy>("balanced");
  const [busy, setBusy] = useState<string | null>(null);
  const [last, setLast] = useState<DreamResult | null>(null);
  const branch = picked && dreams.includes(picked) ? picked : dreams[0];

  async function run(action: "dream" | "approve" | "discard") {
    setBusy(action);
    try {
      if (action === "dream") {
        const result = await postAction<DreamResult>(workspace, "dream", { strategy });
        setLast(result);
        setPicked(result.branch);
        toast.add({ title: `Dream written to ${result.branch}`, description: result.plan.steps.join(" · ") });
      } else {
        await postAction(workspace, action, { branch });
        toast.add({ title: action === "approve" ? `Merged ${branch} into main` : `Discarded ${branch}` });
        setPicked(null);
      }
      afterWrite(workspace);
    } catch (error) {
      toast.add({ title: `${action} failed`, description: (error as Error).message });
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <Section
        title="Dream"
        description="A nightly-style consolidation, scripted and deterministic. It writes to a dream branch, never to main."
        actions={
          <>
            <NativeSelect size="sm" aria-label="Strategy" value={strategy} onChange={(event) => setStrategy(event.target.value as Strategy)}>
              {Object.entries(STRATEGIES).map(([id, item]) => (
                <NativeSelectOption key={id} value={id}>
                  {item.label}
                </NativeSelectOption>
              ))}
            </NativeSelect>
            <Button size="sm" onClick={() => run("dream")} disabled={!canWrite || busy !== null}>
              {busy === "dream" ? <Spinner /> : <SparklesIcon />}
              Dream now
            </Button>
          </>
        }
      >
        <p className="text-xs text-muted-foreground">{STRATEGIES[strategy].summary}</p>
        <p className="text-xs text-faint">
          {claude
            ? "ANTHROPIC_API_KEY is set: Claude words each new lesson; the merges and drops stay scripted."
            : "No ANTHROPIC_API_KEY: every step is scripted, so the demo needs no API key."}
        </p>
        {!canWrite && <p className="text-xs text-muted-foreground">You can read this workspace but not write it, so dreaming is off.</p>}
        {last?.claude?.error && <p className="text-xs text-destructive">Claude was not used: {last.claude.error}</p>}
      </Section>

      <Section title="Dream branches" description={!refs.data ? "Reading branches…" : dreams.length ? "Pick a branch to review it against main." : "No dream branches. Dream now to write one."}>
        <div className="flex flex-wrap gap-1.5" aria-label="Dream branches">
          {dreams.map((name) => (
            <Button key={name} size="xs" variant={name === branch ? "secondary" : "ghost"} onClick={() => setPicked(name)} className="font-mono">
              {name}
            </Button>
          ))}
        </div>
      </Section>

      {branch && (
        <DreamReview
          key={branch}
          workspace={workspace}
          branch={branch}
          canWrite={canWrite}
          busy={busy}
          onApprove={() => run("approve")}
          onDiscard={() => run("discard")}
          onReview={() => onReview("main", branch)}
        />
      )}
    </div>
  );
}

function DreamReview({
  workspace,
  branch,
  canWrite,
  busy,
  onApprove,
  onDiscard,
  onReview,
}: {
  workspace: Workspace;
  branch: string;
  canWrite: boolean;
  busy: string | null;
  onApprove: () => void;
  onDiscard: () => void;
  onReview: () => void;
}) {
  const compare = useCompareBranches({ namespace: workspace.namespace, repo: workspace.repo, base: "refs/heads/main", head: `refs/heads/${branch}` });
  const [open, setOpen] = useState<string | null>(null);
  const data = compare.data;
  const file = data?.files.find((item) => item.path === open) ?? data?.files[0];
  const deletedFacts = data?.files.filter((item) => item.status === "deleted" && item.path.startsWith("facts/")) ?? [];
  // A good dream says where a deleted fact went ("Merged from …" / "Replaced …"); a broken one just deletes it.
  const unmerged = deletedFacts.filter(
    (item) =>
      !data?.commits.some((commit) => commit.message.startsWith("dream: drop stale items") && commit.message.includes(item.path)) &&
      !data?.files.some(
        (other) => other.status === "modified" && (other.newFile.contents.includes(`Merged from ${item.path}`) || other.newFile.contents.includes(`Replaced ${item.path}`)),
      ),
  );

  return (
    <Section
      title={`Review ${branch}`}
      description={data ? `compareBranches from the merge base ${shortHash(data.mergeBase.hash)}: ${data.commits.length} commits, ${data.stats.filesChanged} files, +${data.stats.additions} −${data.stats.deletions}` : "Comparing…"}
      actions={
        <>
          <Button size="sm" variant="secondary" onClick={onReview}>
            Review in Kumo compare
          </Button>
          <Button size="sm" onClick={onApprove} disabled={!canWrite || busy !== null}>
            {busy === "approve" ? <Spinner /> : null}
            Approve and merge
          </Button>
          <Button size="sm" variant="destructive" onClick={onDiscard} disabled={!canWrite || busy !== null}>
            {busy === "discard" ? <Spinner /> : null}
            Discard
          </Button>
        </>
      }
    >
      {compare.isLoading && <Spinner />}
      {compare.error && <p className="text-destructive">{compare.error.message}</p>}
      {unmerged.length > 0 && (
        <Alert>
          <InfoIcon />
          <AlertTitle>This dream deletes facts without merging them</AlertTitle>
          <AlertDescription>
            {unmerged.map((item) => item.path).join(", ")} disappear and no other file says where they went. Discard it, or annotate it in Retro.
          </AlertDescription>
        </Alert>
      )}
      {data && (
        <>
          <ol className="flex flex-col gap-1" aria-label="Dream commits">
            {data.commits.map((commit) => (
              <li key={commit.hash} className="flex items-center gap-2 text-xs">
                <Badge variant="outline" className="font-mono">
                  {shortHash(commit.hash)}
                </Badge>
                <span>{subjectOf(commit.message)}</span>
              </li>
            ))}
          </ol>
          <div className="flex flex-wrap gap-1.5">
            {data.files.map((item) => (
              <Button key={item.path} size="xs" variant={item === file ? "secondary" : "ghost"} onClick={() => setOpen(item.path)} className="font-mono">
                {item.status === "added" ? "+" : item.status === "deleted" ? "−" : "~"} {item.path}
              </Button>
            ))}
          </div>
          {file && file.kind === "text" && <PatchLines patch={file.patch} />}
        </>
      )}
    </Section>
  );
}
