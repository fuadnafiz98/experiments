import { useCompareBranches, useRefs } from "@cloudflare/artifacts/react";
import type { ArtifactRef } from "@cloudflare/artifacts";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@workspace/ui/components/empty";
import { Item, ItemActions, ItemContent, ItemDescription, ItemGroup, ItemTitle } from "@workspace/ui/components/item";
import { Skeleton } from "@workspace/ui/components/skeleton";
import type { ArtifactsLocation } from "./kumo/artifacts/artifacts";

interface BranchCompareProps {
  repo: string;
  onOpen: (location: ArtifactsLocation) => void;
}

/**
 * Every branch against the default branch, the way a pull request list shows
 * them. Built on the SDK's hooks directly (useRefs, useCompareBranches),
 * outside the Kumo block.
 */
export function BranchCompare({ repo, onOpen }: BranchCompareProps) {
  const refs = useRefs({ repo });
  if (refs.isLoading) return <Skeleton className="h-24 w-full" />;
  if (refs.error && !refs.data) {
    return (
      <Empty>
        <EmptyHeader>
          <EmptyTitle>Branches are unavailable</EmptyTitle>
          <EmptyDescription>{refs.error.message}</EmptyDescription>
        </EmptyHeader>
      </Empty>
    );
  }
  const defaultBranch = refs.data?.defaultBranch;
  const branches = refs.data?.branches.filter((branch) => branch.name !== defaultBranch) ?? [];
  if (!defaultBranch || branches.length === 0) {
    return (
      <Empty>
        <EmptyHeader>
          <EmptyTitle>No other branches</EmptyTitle>
          <EmptyDescription>Push a branch to compare it with {defaultBranch ?? "the default branch"}.</EmptyDescription>
        </EmptyHeader>
      </Empty>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <p className="text-muted-foreground">
        Each branch is diffed from its merge base with <code>{defaultBranch}</code>, as a pull request would show it.
      </p>
      <ItemGroup className="gap-2">
        {branches.map((branch) => (
          <BranchRow key={branch.name} repo={repo} base={defaultBranch} branch={branch} onOpen={onOpen} />
        ))}
      </ItemGroup>
      {refs.data && refs.data.tags.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs text-muted-foreground">Tags</span>
          {refs.data.tags.map((tag) => (
            <Badge key={tag.name} variant="outline" render={<button type="button" />} onClick={() => onOpen({ repo, ref: tag.name })}>
              {tag.name}
            </Badge>
          ))}
        </div>
      )}
    </div>
  );
}

function BranchRow({ repo, base, branch, onOpen }: { repo: string; base: string; branch: ArtifactRef; onOpen: BranchCompareProps["onOpen"] }) {
  const compare = useCompareBranches({ repo, base: `refs/heads/${base}`, head: `refs/heads/${branch.name}` });
  const diff = compare.data;
  const latest = diff?.commits.at(-1);
  const additions = diff?.files.reduce((sum, file) => sum + file.additions, 0) ?? 0;
  const deletions = diff?.files.reduce((sum, file) => sum + file.deletions, 0) ?? 0;
  return (
    <Item variant="muted" size="sm" className="items-start">
      <ItemContent className="min-w-0">
        <ItemTitle className="font-mono text-xs">{branch.name}</ItemTitle>
        {compare.isLoading ? (
          <Skeleton className="mt-1 h-4 w-40" />
        ) : compare.error && !diff ? (
          <ItemDescription className="text-destructive">{compare.error.message}</ItemDescription>
        ) : diff ? (
          <>
            <ItemDescription className="line-clamp-1">
              {latest ? `${latest.message.split("\n")[0]} · ${latest.author.name}` : "No commits ahead"}
            </ItemDescription>
            <div className="mt-1 flex flex-wrap gap-1.5">
              <Badge variant="secondary">
                {diff.commits.length} {diff.commits.length === 1 ? "commit" : "commits"}
              </Badge>
              <Badge variant="secondary">
                {diff.files.length} {diff.files.length === 1 ? "file" : "files"}
              </Badge>
              <Badge variant="outline" className="tabular-nums">
                +{additions} −{deletions}
              </Badge>
            </div>
          </>
        ) : null}
      </ItemContent>
      <ItemActions className="flex-col items-stretch gap-1">
        <Button size="xs" variant="secondary" onClick={() => onOpen({ repo, tab: "compare", base, head: branch.name })}>
          Compare
        </Button>
        <Button size="xs" variant="ghost" onClick={() => onOpen({ repo, tab: "commits", ref: branch.name })}>
          History
        </Button>
      </ItemActions>
    </Item>
  );
}
