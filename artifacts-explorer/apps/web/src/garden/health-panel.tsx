import { useState } from "react";
import { useLastChanges, useRefs } from "@cloudflare/artifacts/react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@workspace/ui/components/alert-dialog";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { Spinner } from "@workspace/ui/components/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table";
import { toast } from "@workspace/ui/components/toast";
import { CHURN_LIMIT } from "../../shared/garden/health";
import { formatDate, postAction, shortHash, subjectOf, useGardenQuery, useLive, type HealthResponse, type IndexResponse, type Workspace } from "./garden-data";
import { Section, Stat } from "./memory-views";

const FOLDERS = ["facts", "preferences", "lessons", "project/decisions"] as const;

/**
 * Memory health: churn, reverted lessons and values that flip across commits
 * (read from history in the Worker), duplicates, contradictions and stale
 * items in the current tree, a "last changed" column from lastChanges, and a
 * known-good tag with rollback.
 */
export function HealthPanel({ workspace, canWrite, onOpenFile }: { workspace: Workspace; canWrite: boolean; onOpenFile: (path: string) => void }) {
  const base = `/api/garden/repos/${workspace.namespace}/${workspace.repo}`;
  const health = useGardenQuery<HealthResponse>(`${base}/health`);
  const index = useGardenQuery<IndexResponse>(`${base}/index`);
  const refs = useRefs({ namespace: workspace.namespace, repo: workspace.repo });
  const knownGood = refs.data?.tags.find((tag) => tag.name === "known-good");
  const head = refs.data?.branches.find((branch) => branch.name === "main");

  const report = index.data?.report;
  const history = health.data?.health;

  return (
    <div className="flex flex-col gap-5">
      <KnownGood workspace={workspace} canWrite={canWrite} knownGood={knownGood?.hash} head={head?.hash} />

      {report && history ? (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6" aria-label="Health summary">
          <Stat label="Churning files" value={history.churn.filter((entry) => entry.rewrites >= CHURN_LIMIT).length} hint={`${CHURN_LIMIT}+ rewrites`} />
          <Stat label="Reverted lessons" value={history.revertedLessons.length} />
          <Stat label="Flip-flopping values" value={history.valueChanges.filter((entry) => entry.flipFlop).length} />
          <Stat label="Duplicate facts" value={report.duplicates.length} />
          <Stat label="Contradictions" value={report.contradictions.length} />
          <Stat label="Stale items" value={report.stale.length} />
        </div>
      ) : (
        <Spinner />
      )}

      {history && (
        <Section title="Churn" description={`Files changed more than once in the last ${history.commitsRead} commits.`}>
          <div className="overflow-x-auto rounded-lg bg-background">
            <Table aria-label="Churn">
              <TableHeader>
                <TableRow>
                  <TableHead>File</TableHead>
                  <TableHead>Changes</TableHead>
                  <TableHead>Rewrites</TableHead>
                  <TableHead>Last commit</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {history.churn.slice(0, 12).map((entry) => (
                  <TableRow key={entry.path} data-churn={entry.path}>
                    <TableCell>
                      <FileLink path={entry.path} onOpen={onOpenFile} />
                      {entry.rewrites >= CHURN_LIMIT && (
                        <Badge variant="destructive" className="ml-2">
                          Churning
                        </Badge>
                      )}
                    </TableCell>
                    <TableCell className="tabular-nums">{entry.changes}</TableCell>
                    <TableCell className="tabular-nums">{entry.rewrites}</TableCell>
                    <TableCell className="font-mono text-xs">{shortHash(entry.lastCommit)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </Section>
      )}

      {history && (
        <div className="grid gap-5 xl:grid-cols-2">
          <Section title="Reverted lessons" description="Lessons an agent added and a later session deleted.">
            {history.revertedLessons.length === 0 ? (
              <p className="text-xs text-muted-foreground">None found.</p>
            ) : (
              <ul className="flex flex-col gap-1.5">
                {history.revertedLessons.map((entry) => (
                  <li key={`${entry.path}-${entry.removed}`} className="rounded-lg bg-background px-3 py-2 text-xs" data-reverted={entry.path}>
                    <span className="font-mono">{entry.path}</span>
                    <p className="text-muted-foreground">
                      Added in {shortHash(entry.added)}, removed in {shortHash(entry.removed)}: {subjectOf(entry.message)}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </Section>
          <Section title="Values that changed" description="Keys whose recorded value changed over time. A flip-flop means an old value came back.">
            <ul className="flex flex-col gap-1.5">
              {history.valueChanges.slice(0, 8).map((entry) => (
                <li key={`${entry.path}:${entry.key}`} className="rounded-lg bg-background px-3 py-2 text-xs" data-value-change={entry.key}>
                  <div className="flex items-center gap-2">
                    <span className="font-mono">{entry.key}</span>
                    {entry.flipFlop && <Badge variant="destructive">Flip-flop</Badge>}
                  </div>
                  <p className="text-muted-foreground">{entry.values.map((value) => `${value.value} (${formatDate(value.date)})`).join(" → ")}</p>
                </li>
              ))}
            </ul>
          </Section>
        </div>
      )}

      {report && (
        <div className="grid gap-5 xl:grid-cols-3">
          <Section title="Duplicate facts" description="Same key and value in several files.">
            <GroupList groups={report.duplicates} onOpen={onOpenFile} />
          </Section>
          <Section title="Contradictions" description="Same key, different values.">
            <GroupList groups={report.contradictions} onOpen={onOpenFile} />
          </Section>
          <Section title="Stale items" description="Past their ttl-days.">
            {report.stale.length === 0 ? (
              <p className="text-xs text-muted-foreground">None found.</p>
            ) : (
              <ul className="flex flex-col gap-1 text-xs">
                {report.stale.map((path) => (
                  <li key={path}>
                    <FileLink path={path} onOpen={onOpenFile} />
                  </li>
                ))}
              </ul>
            )}
          </Section>
        </div>
      )}

      <Section title="Last changed" description="lastChanges finds the newest commit that touched each file, one folder at a time.">
        <div className="grid gap-3 lg:grid-cols-2">
          {FOLDERS.map((folder) => (
            <LastChanged key={folder} workspace={workspace} folder={folder} onOpen={onOpenFile} />
          ))}
        </div>
      </Section>
    </div>
  );
}

function FileLink({ path, onOpen }: { path: string; onOpen: (path: string) => void }) {
  return (
    <button type="button" className="cursor-pointer font-mono text-xs hover:underline" onClick={() => onOpen(path)}>
      {path}
    </button>
  );
}

function GroupList({ groups, onOpen }: { groups: IndexResponse["report"]["duplicates"]; onOpen: (path: string) => void }) {
  if (!groups.length) return <p className="text-xs text-muted-foreground">None found.</p>;
  return (
    <ul className="flex flex-col gap-1.5">
      {groups.map((group) => (
        <li key={group.key} className="rounded-lg bg-background px-3 py-2 text-xs">
          <span className="font-mono">{group.key}</span>
          <span className="text-muted-foreground">: {[...new Set(group.values)].join(" / ")}</span>
          <ul className="mt-1">
            {group.paths.map((path) => (
              <li key={path}>
                <FileLink path={path} onOpen={onOpen} />
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ul>
  );
}

function LastChanged({ workspace, folder, onOpen }: { workspace: Workspace; folder: string; onOpen: (path: string) => void }) {
  const { data, isLoading } = useLastChanges({ namespace: workspace.namespace, repo: workspace.repo, ref: "main", path: folder, maxCommits: 60 });
  const rows = Object.entries(data?.entries ?? {}).sort((a, b) => b[1].committedAt.localeCompare(a[1].committedAt));
  return (
    <div className="rounded-lg bg-background" data-last-changed={folder}>
      <Table aria-label={`Last changed in ${folder}`}>
        <TableHeader>
          <TableRow>
            <TableHead>{folder}/</TableHead>
            <TableHead>Last changed</TableHead>
            <TableHead>Commit</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {isLoading && (
            <TableRow>
              <TableCell colSpan={3}>
                <Spinner />
              </TableCell>
            </TableRow>
          )}
          {rows.map(([name, commit]) => (
            <TableRow key={name}>
              <TableCell>
                <FileLink path={`${folder}/${name}`} onOpen={onOpen} />
              </TableCell>
              <TableCell className="text-xs tabular-nums">{formatDate(commit.authoredAt)}</TableCell>
              <TableCell className="max-w-56 truncate text-xs text-muted-foreground" title={commit.message}>
                {subjectOf(commit.message)}
              </TableCell>
            </TableRow>
          ))}
          {data && data.pending.length > 0 && (
            <TableRow>
              <TableCell colSpan={3} className="text-xs text-muted-foreground">
                {data.pending.length} older than the {data.commitsRead} commits read.
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
    </div>
  );
}

function KnownGood({ workspace, canWrite, knownGood, head }: { workspace: Workspace; canWrite: boolean; knownGood?: string; head?: string }) {
  const { afterWrite } = useLive();
  const [busy, setBusy] = useState<"tag" | "rollback" | null>(null);
  const [confirm, setConfirm] = useState(false);

  async function run(action: "tag" | "rollback") {
    setBusy(action);
    setConfirm(false);
    try {
      await postAction(workspace, action);
      afterWrite(workspace);
      toast.add({
        title: action === "tag" ? "Tagged known-good" : "Rolled back to known-good",
        description: action === "tag" ? "The known-good tag now points at main." : "A new commit on main restores the tagged files. History is kept.",
      });
    } catch (error) {
      toast.add({ title: "Failed", description: (error as Error).message });
    } finally {
      setBusy(null);
    }
  }

  return (
    <Section
      title="Known-good"
      description={
        knownGood ? (
          <>
            The <span className="font-mono">known-good</span> tag points at {shortHash(knownGood)}
            {head === knownGood ? ", the current head of main." : `; main is at ${shortHash(head)}.`}
          </>
        ) : (
          "No known-good tag yet."
        )
      }
      actions={
        <>
          <Button size="sm" variant="outline" onClick={() => run("tag")} disabled={!canWrite || busy !== null}>
            {busy === "tag" ? <Spinner /> : null}
            Tag main as known-good
          </Button>
          <Button size="sm" variant="destructive" onClick={() => setConfirm(true)} disabled={!canWrite || !knownGood || head === knownGood || busy !== null}>
            {busy === "rollback" ? <Spinner /> : null}
            Roll back to known-good
          </Button>
        </>
      }
    >
      <AlertDialog open={confirm} onOpenChange={setConfirm}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Roll back to known-good?</AlertDialogTitle>
            <AlertDialogDescription>
              An agent commits the files from {shortHash(knownGood)} on top of main. Nothing is deleted from history, so you can roll forward again.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={() => run("rollback")}>
              Roll back
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Section>
  );
}
