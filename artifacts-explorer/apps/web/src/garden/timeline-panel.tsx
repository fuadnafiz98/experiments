import { useEffect, useMemo, useState } from "react";
import { useCommitDiff, useCommits, useFilePaths } from "@cloudflare/artifacts/react";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { Slider } from "@workspace/ui/components/slider";
import { Spinner } from "@workspace/ui/components/spinner";
import { formatDate, shortHash, subjectOf, type Workspace } from "./garden-data";
import { PatchLines, PathTree, Section, TextBlock } from "./memory-views";

const PAGE = 10;

/**
 * Every agent session is a commit. The scrubber walks the history oldest to
 * newest: the memory tree at that commit (listFilePaths), what changed
 * (getCommitDiff) and the session log the agent wrote.
 */
export function TimelinePanel({ workspace, onOpenCommit }: { workspace: Workspace; onOpenCommit: (hash: string) => void }) {
  const commits = useCommits({ namespace: workspace.namespace, repo: workspace.repo, ref: "HEAD", limit: PAGE });
  const ordered = useMemo(() => [...(commits.data?.items ?? [])].reverse(), [commits.data]);
  const [position, setPosition] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const index = position === null ? ordered.length - 1 : Math.min(position, ordered.length - 1);
  const commit = ordered[index];

  // Loading older pages shifts positions; keep pointing at the same commit.
  const [anchor, setAnchor] = useState<string | null>(null);
  useEffect(() => {
    if (!anchor) return;
    const at = ordered.findIndex((item) => item.hash === anchor);
    if (at >= 0) setPosition(at);
  }, [ordered, anchor]);

  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => {
      setAnchor(null);
      setPosition((current) => {
        const at = current === null ? ordered.length - 1 : current;
        if (at >= ordered.length - 1) {
          setPlaying(false);
          return at;
        }
        return at + 1;
      });
    }, 1200);
    return () => window.clearInterval(timer);
  }, [playing, ordered.length]);

  function play() {
    if (index >= ordered.length - 1) setPosition(0);
    setPlaying(true);
  }

  if (commits.isLoading) return <Spinner />;
  if (commits.error) return <p className="text-destructive">{commits.error.message}</p>;
  if (!commit) return <p className="text-muted-foreground">No commits yet.</p>;

  return (
    <div className="flex flex-col gap-4">
      <Section
        title="Session timeline"
        description={`${ordered.length} commits loaded with listCommits (limit ${PAGE}, offset paging)${commits.data?.hasMore ? "; older commits are on the next page" : ", the whole history"}.`}
        actions={
          <>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                setAnchor(commit.hash);
                commits.loadOlder();
              }}
              disabled={!commits.data?.hasMore || commits.isFetching}
            >
              {commits.isFetching ? <Spinner /> : null}
              Load {PAGE} older
            </Button>
            {playing ? (
              <Button size="sm" onClick={() => setPlaying(false)}>
                Pause
              </Button>
            ) : (
              <Button size="sm" onClick={play}>
                Play
              </Button>
            )}
          </>
        }
      >
        <div className="flex items-center gap-3 rounded-lg bg-background px-3 py-3">
          <span className="w-16 text-xs text-muted-foreground tabular-nums">
            {index + 1} / {ordered.length}
          </span>
          <Slider
            aria-label="Commit"
            min={0}
            max={Math.max(1, ordered.length - 1)}
            disabled={ordered.length < 2}
            value={[index]}
            onValueChange={(value) => {
              setPlaying(false);
              setAnchor(null);
              setPosition(Array.isArray(value) ? (value[0] ?? 0) : value);
            }}
            className="flex-1"
          />
        </div>
        <div className="flex flex-wrap items-center gap-2" data-timeline-commit={commit.hash}>
          <Badge variant="outline" className="font-mono">
            {shortHash(commit.hash)}
          </Badge>
          <span className="font-medium text-title">{subjectOf(commit.message)}</span>
          <span className="text-xs text-muted-foreground">
            {commit.author.name} · {formatDate(commit.authoredAt)}
          </span>
          <Button size="xs" variant="ghost" className="ml-auto" onClick={() => onOpenCommit(commit.hash)}>
            Open in Kumo
          </Button>
        </div>
      </Section>
      <CommitDetail workspace={workspace} hash={commit.hash} />
    </div>
  );
}

function CommitDetail({ workspace, hash }: { workspace: Workspace; hash: string }) {
  const diff = useCommitDiff({ namespace: workspace.namespace, repo: workspace.repo, hash });
  const paths = useFilePaths({ namespace: workspace.namespace, repo: workspace.repo, ref: hash });
  const [selected, setSelected] = useState<string | null>(null);
  const files = diff.data?.files ?? [];
  const changed = useMemo(() => new Map(files.map((file) => [file.path, file.status])), [files]);
  const sessionFile = files.find((file) => /^sessions\/s-\d+\.md$/.test(file.path) && file.status !== "deleted");
  const memoryFiles = files.filter((file) => file !== sessionFile);
  const open = memoryFiles.find((file) => file.path === selected) ?? memoryFiles[0];

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <div className="flex min-w-0 flex-col gap-4">
        <Section title="Session log" description={sessionFile ? sessionFile.path : "This commit has no session log."}>
          {diff.isLoading ? <Spinner /> : sessionFile ? <TextBlock label="Session log" text={sessionFile.newFile.contents} /> : null}
        </Section>
        <Section
          title="What changed"
          description={diff.data ? `getCommitDiff: ${diff.data.stats.filesChanged} files, +${diff.data.stats.additions} −${diff.data.stats.deletions}` : undefined}
        >
          <div className="flex flex-wrap gap-1.5">
            {memoryFiles.map((file) => (
              <Button key={file.path} size="xs" variant={file === open ? "secondary" : "ghost"} onClick={() => setSelected(file.path)} className="font-mono">
                {file.status === "added" ? "+" : file.status === "deleted" ? "−" : "~"} {file.path}
              </Button>
            ))}
            {diff.data && memoryFiles.length === 0 && <span className="text-xs text-muted-foreground">Only the session log changed.</span>}
          </div>
          {open && open.kind === "text" && <PatchLines patch={open.patch} />}
        </Section>
      </div>
      <Section title="Memory at this commit" description={paths.data ? `listFilePaths: ${paths.data.length} files` : undefined}>
        <div className="max-h-[32rem] overflow-y-auto rounded-lg bg-background p-2">{paths.data ? <PathTree paths={paths.data} changed={changed} /> : <Spinner />}</div>
      </Section>
    </div>
  );
}
