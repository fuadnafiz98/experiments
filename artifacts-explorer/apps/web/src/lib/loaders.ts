import { useMemo } from "react";
import { ArtifactsNotFoundError, type ArtifactsClient } from "@cloudflare/artifacts";
import { useArtifactsClient } from "@cloudflare/artifacts/react";
import type { ArtifactsLoaders } from "../components/kumo/artifacts/artifacts-types";

/** The block's file previews read at most this much; a bigger file is a 413. */
export const MAX_FILE_BYTES = 4 * 1024 * 1024;
const COMMITS_PAGE = 30;
const REPOS_PAGE = 50;
const FULL_HASH = /^[0-9a-f]{40}$/i;

export interface LoaderOptions {
  /** Used when the block passes `namespace: ""` or no namespaces. */
  namespace: string;
  /**
   * Give file previews a same-origin raw URL. Only for a client whose
   * transport is the app's own proxy, where the session cookie authorizes
   * the request. The in-browser mock has no URL.
   */
  rawUrls: boolean;
}

/**
 * The block shows its permission state only for 403 or `FORBIDDEN`; a 401
 * would read as "temporarily unavailable" with a retry button. Report a
 * signed-out viewer as denied, keeping the server's message.
 */
function deniedWhenSignedOut<T extends (...args: never[]) => Promise<unknown>>(load: T): T {
  return (async (...args: Parameters<T>) => {
    try {
      return await load(...args);
    } catch (error) {
      if ((error as { status?: unknown }).status === 401) {
        throw Object.assign(new Error((error as Error).message), { code: "FORBIDDEN", status: 401 });
      }
      throw error;
    }
  }) as T;
}

/**
 * Maps the Kumo block's loaders onto the SDK client. Each call passes the
 * namespace, repo, ref, path, paging and the block's AbortSignal.
 */
export function createRepositoryLoaders(client: ArtifactsClient, options: LoaderOptions): ArtifactsLoaders {
  const ns = (namespace: string) => namespace || options.namespace;

  // Commit-mode compare diffs two trees and needs full hashes; the block may pass branch or tag names.
  async function resolveHash(namespace: string, repo: string, ref: string, signal: AbortSignal) {
    if (FULL_HASH.test(ref)) return ref;
    const refs = await client.listRefs(namespace, repo, { signal });
    const name = ref || refs.defaultBranch || "";
    const match = refs.branches.find((branch) => branch.name === name) ?? refs.tags.find((tag) => tag.name === name);
    if (match) return match.hash;
    const log = await client.listCommits(namespace, repo, { ref: name, limit: 1 }, { signal });
    const head = log.items[0];
    if (!head) throw new ArtifactsNotFoundError(`Unknown revision ${name}`);
    return head.hash;
  }

  // getFile has just read the refs, so a branch or HEAD resolves to its commit here. The URL is pinned to that hash.
  function rawUrl(namespace: string, repo: string, ref: string, path: string) {
    try {
      return client.getRawFileUrl(namespace, repo, { ref, path }) ?? undefined;
    } catch {
      return undefined;
    }
  }

  const loaders: ArtifactsLoaders = {
    async repos({ namespaces, query, cursor }, { signal }) {
      const scope = namespaces.length > 0 ? namespaces : [options.namespace];
      const page = await client.listReposAcross(
        scope,
        { limit: REPOS_PAGE, ...(query ? { search: query } : {}), ...(cursor ? { cursor } : {}) },
        { signal },
      );
      return { items: page.items, cursor: page.cursor, hasMore: page.hasMore, totalCount: page.totalCount };
    },

    repo: ({ namespace, repo }, { signal }) => client.getRepo(ns(namespace), repo, { signal }),

    refs: ({ namespace, repo }, { signal }) => client.listRefs(ns(namespace), repo, { signal }),

    tree: ({ namespace, repo, ref, path }, { signal }) => client.getTree(ns(namespace), repo, { ref, path }, { signal }),

    paths: ({ namespace, repo, ref }, { signal }) => client.listFilePaths(ns(namespace), repo, { ref }, { signal }),

    async file({ namespace, repo, ref, path }, { signal }) {
      const target = ns(namespace);
      try {
        const result = await client.getFile(target, repo, { ref, path, maxBytes: MAX_FILE_BYTES }, { signal });
        const url = options.rawUrls ? rawUrl(target, repo, result.ref, result.path) : undefined;
        return {
          path: result.path,
          file: { contents: result.file.contents },
          isBinary: result.isBinary,
          size: result.size,
          lineCount: result.lineCount,
          url,
        };
      } catch (error) {
        // A link that names a folder as a file: tell the block, so it opens the folder.
        if (error instanceof ArtifactsNotFoundError && path) {
          const isFolder = await client.getTree(target, repo, { ref, path }, { signal }).then(
            () => true,
            () => false,
          );
          if (isFolder) throw Object.assign(new Error(`${path} is a folder`), { code: "IS_DIRECTORY" });
        }
        throw error;
      }
    },

    async commits({ namespace, repo, ref, offset }, { signal }) {
      const page = await client.listCommits(ns(namespace), repo, { ref, limit: COMMITS_PAGE, offset }, { signal });
      return { items: page.items, hasMore: page.hasMore };
    },

    async commit({ namespace, repo, hash }, { signal }) {
      return { commit: await client.getCommit(ns(namespace), repo, hash, { signal }) };
    },

    commitDiff: ({ namespace, repo, hash }, { signal }) => client.getCommitDiff(ns(namespace), repo, hash, { signal }),

    async compare({ namespace, repo, base, head, mode }, { signal }) {
      const target = ns(namespace);
      if (mode === "commit") {
        const [baseHash, headHash] = await Promise.all([
          resolveHash(target, repo, base, signal),
          resolveHash(target, repo, head, signal),
        ]);
        return client.compareCommits(target, repo, baseHash, headHash, { signal });
      }
      return client.compareBranches(target, repo, base, head, { signal });
    },
  };

  return Object.fromEntries(
    Object.entries(loaders).map(([name, load]) => [name, deniedWhenSignedOut(load)]),
  ) as unknown as ArtifactsLoaders;
}

/** The adapter on the nearest `ArtifactsProvider`'s client. */
export function useRepositoryLoaders(options: LoaderOptions): ArtifactsLoaders {
  const client = useArtifactsClient();
  const { namespace, rawUrls } = options;
  return useMemo(() => createRepositoryLoaders(client, { namespace, rawUrls }), [client, namespace, rawUrls]);
}
