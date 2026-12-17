import { useEffect, useMemo, useState } from "react";
import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert";
import { Button } from "@workspace/ui/components/button";
import { InfoIcon } from "@workspace/ui/components/icons";
import { Spinner } from "@workspace/ui/components/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table";
import { toast } from "@workspace/ui/components/toast";
import { STRATEGIES, type MemoryReport, type Strategy } from "../../shared/garden/memory";
import { gardenFetch, postAction, shortHash, useLive, type IndexResponse, type ScoreResponse, type Workspace } from "./garden-data";
import { Section } from "./memory-views";

interface Experiment {
  fork: string;
  strategy: Strategy;
  forkPoint: string;
}

interface Column {
  label: string;
  repo: string;
  report: MemoryReport;
  diff: ScoreResponse["diff"] | null;
}

/**
 * Fork experiments: forkRepo copies the workspace, a different consolidation
 * strategy runs on the copy, and the scorecard compares each fork with the
 * memory it started from.
 */
export function ForksPanel({ workspace, canWrite, onOpenRepo }: { workspace: Workspace; canWrite: boolean; onOpenRepo: (repo: string) => void }) {
  const { entries, version, afterWrite } = useLive();
  const [busy, setBusy] = useState<Strategy | null>(null);
  const experiments = useMemo(() => {
    const seen = new Map<string, Experiment>();
    for (const entry of entries) {
      if (entry.kind !== "experiment" || entry.namespace !== workspace.namespace || entry.repo !== workspace.repo) continue;
      const detail = entry.detail as unknown as Experiment;
      seen.set(detail.fork, { fork: detail.fork, strategy: detail.strategy, forkPoint: detail.forkPoint });
    }
    return [...seen.values()];
  }, [entries, workspace]);

  // Compare against the fork point of the newest experiment; without one, against the current head.
  const forkPoint = experiments.at(-1)?.forkPoint ?? null;
  const [columns, setColumns] = useState<Column[] | null>(null);
  useEffect(() => {
    let cancelled = false;
    const base = `/api/garden/repos/${workspace.namespace}`;
    Promise.all([
      gardenFetch<IndexResponse>(`${base}/${workspace.repo}/index${forkPoint ? `?ref=${forkPoint}` : ""}`).then(
        (result): Column => ({ label: forkPoint ? `Before (${shortHash(forkPoint)})` : "Current", repo: workspace.repo, report: result.report, diff: null }),
      ),
      ...experiments.map((experiment) =>
        gardenFetch<ScoreResponse>(`${base}/${experiment.fork}/score?since=${experiment.forkPoint}`).then(
          (result): Column => ({ label: STRATEGIES[experiment.strategy].label, repo: experiment.fork, report: result.report, diff: result.diff }),
        ),
      ),
    ])
      .then((result) => !cancelled && setColumns(result))
      .catch(() => !cancelled && setColumns(null));
    return () => {
      cancelled = true;
    };
  }, [workspace, experiments, forkPoint, version]);

  async function run(strategy: Strategy) {
    setBusy(strategy);
    try {
      const result = await postAction<{ fork: string }>(workspace, "experiment", { strategy });
      afterWrite({ namespace: workspace.namespace, repo: result.fork });
      toast.add({ title: `Forked to ${result.fork}`, description: `${STRATEGIES[strategy].label} consolidation committed on the fork.` });
    } catch (error) {
      toast.add({ title: "Experiment failed", description: (error as Error).message });
    } finally {
      setBusy(null);
    }
  }

  const baseline = columns?.[0]?.report;
  const rows: Array<{ label: string; value: (column: Column) => string }> = [
    { label: "Files", value: (column) => String(column.report.fileCount) },
    { label: "Duplicate facts left", value: (column) => String(column.report.duplicates.length) },
    {
      label: "Duplicates removed",
      value: (column) => (column.diff && baseline ? String(Math.max(0, baseline.duplicates.length - column.report.duplicates.length)) : "—"),
    },
    { label: "Contradictions left", value: (column) => String(column.report.contradictions.length) },
    { label: "Lessons", value: (column) => String(column.report.lessonCount) },
    { label: "Lessons added", value: (column) => (column.diff && baseline ? String(column.report.lessonCount - baseline.lessonCount) : "—") },
    { label: "Stale items", value: (column) => String(column.report.stale.length) },
    { label: "Session logs", value: (column) => String(column.report.sessionCount) },
    { label: "Diff size", value: (column) => (column.diff ? `${column.diff.filesChanged} files, +${column.diff.additions} −${column.diff.deletions}` : "—") },
  ];

  return (
    <div className="flex flex-col gap-4">
      <Section
        title="Fork experiments"
        description="Each run forks this workspace with forkRepo, commits one consolidation strategy on the fork, and leaves the original untouched."
        actions={(Object.keys(STRATEGIES) as Strategy[]).map((strategy) => (
          <Button key={strategy} size="sm" variant="secondary" onClick={() => run(strategy)} disabled={!canWrite || busy !== null}>
            {busy === strategy ? <Spinner /> : null}
            Fork and try {STRATEGIES[strategy].label.toLowerCase()}
          </Button>
        ))}
      >
        <Alert>
          <InfoIcon />
          <AlertTitle>No shallow fork through the SDK</AlertTitle>
          <AlertDescription>
            Artifacts has a REST-only shallow-fork route, but neither @cloudflare/artifacts 0.1 nor the binding wraps it. These forks use forkRepo with
            defaultBranchOnly: true, which Artifacts accepts but does not apply yet, so every branch is copied.
          </AlertDescription>
        </Alert>
        {!canWrite && <p className="text-xs text-muted-foreground">You can read this workspace but not fork it.</p>}
      </Section>

      <Section title="Scorecard" description={experiments.length ? "Each fork against the memory it was forked from." : "Run an experiment to add a column."}>
        {!columns ? (
          <Spinner />
        ) : (
          <div className="overflow-x-auto rounded-lg bg-background">
            <Table aria-label="Scorecard">
              <TableHeader>
                <TableRow>
                  <TableHead>Measure</TableHead>
                  {columns.map((column) => (
                    <TableHead key={column.repo}>
                      <button type="button" className="cursor-pointer text-left hover:underline" onClick={() => onOpenRepo(column.repo)}>
                        {column.label}
                        <span className="block font-mono text-xs text-muted-foreground">{column.repo}</span>
                      </button>
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((row) => (
                  <TableRow key={row.label}>
                    <TableCell className="text-muted-foreground">{row.label}</TableCell>
                    {columns.map((column) => (
                      <TableCell key={column.repo} className="tabular-nums">
                        {row.value(column)}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </Section>
    </div>
  );
}
