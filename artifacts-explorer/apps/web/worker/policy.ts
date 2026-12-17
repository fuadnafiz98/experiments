import type { ArtifactRepo } from "@cloudflare/artifacts";
import type {
  AuthorizeResult,
  AuthorizeRules,
  ParsedArtifactsRoute,
} from "@cloudflare/artifacts/server";

/** A signed-in viewer and the repositories they may read. */
export interface Viewer {
  id: string;
  namespace: string;
  /** Repository names, or `"*"` for every repository in the namespace. */
  repos: readonly string[] | "*";
}

export type ViewerLookup = (request: Request) => Promise<Viewer | null> | Viewer | null;

export const canRead = (viewer: Viewer, repo: string) =>
  viewer.repos === "*" || viewer.repos.includes(repo);

const deny = (status: 401 | 403, message: string): AuthorizeResult => ({ allowed: false, status, message });

/**
 * Checks one read: a session, the namespace, and (when the route names one)
 * the repository. The rule map below only calls it for GET and HEAD.
 */
export function readCheck(lookup: ViewerLookup, signInMessage: string) {
  return async (request: Request, route: ParsedArtifactsRoute): Promise<AuthorizeResult> => {
    const viewer = await lookup(request);
    if (!viewer) return deny(401, signInMessage);
    if (route.namespace !== viewer.namespace) {
      return deny(403, `No access to namespace ${route.namespace ?? "(none)"}`);
    }
    if (route.repo && !canRead(viewer, route.repo)) {
      return deny(403, `No access to ${route.namespace}/${route.repo}`);
    }
    return true;
  };
}

/**
 * Read-only rules: every read goes through `check`. Writes, token routes,
 * namespace routes, forks, imports and templates are refused. A route a later
 * SDK version adds is a type error here until it gets a rule.
 */
export function readOnlyRules(
  check: (request: Request, route: ParsedArtifactsRoute) => Promise<AuthorizeResult>,
): AuthorizeRules {
  return {
    namespaces: false,
    namespace: false,
    tokens: false,
    fork: false,
    import: false,
    "from-template": false,
    repos: { GET: check, POST: false },
    repo: { GET: check, DELETE: false },
    log: { GET: check },
    refs: { GET: check },
    paths: { GET: check },
    commit: { GET: check },
    tree: { GET: check },
    blob: { GET: check },
    file: { GET: check },
    raw: { GET: check },
  };
}

/** Hides repositories the viewer may not read, from lists and by name. */
export function repoFilter(lookup: ViewerLookup) {
  return async (request: Request, repos: readonly ArtifactRepo[], route: ParsedArtifactsRoute) => {
    const viewer = await lookup(request);
    if (!viewer || route.namespace !== viewer.namespace) return [];
    return repos.filter((repo) => canRead(viewer, repo.name));
  };
}

/**
 * Parses `ARTIFACTS_READERS`: comma-separated `email=repo1|repo2` entries, or
 * `email=*` for every repository. Emails are compared in lower case.
 */
export function parseReaders(value: string): Map<string, readonly string[] | "*"> {
  const readers = new Map<string, readonly string[] | "*">();
  for (const entry of value.split(",")) {
    const [email, repos] = entry.split("=").map((part) => part.trim());
    if (!email || !repos) continue;
    readers.set(
      email.toLowerCase(),
      repos === "*" ? "*" : repos.split("|").map((repo) => repo.trim()).filter(Boolean),
    );
  }
  return readers;
}
