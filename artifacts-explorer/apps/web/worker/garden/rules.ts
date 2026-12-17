import type { ArtifactRepo } from "@cloudflare/artifacts";
import type { AuthorizeResult, AuthorizeRules, ParsedArtifactsRoute } from "@cloudflare/artifacts/server";
import { accessTo, gardenUsers, isGardenNamespace, REPO_NAME, type Access, type GardenUserId } from "../../shared/garden/users.ts";

export type UserLookup = (request: Request) => GardenUserId | null;

const deny = (status: 401 | 403, message: string): AuthorizeResult => ({ allowed: false, status, message });

const SIGN_IN = "Sign in as a demo user to read workspace memory.";

/** Checks a session, the namespace and the repository against the user's grants. */
export function needs(lookup: UserLookup, level: Access) {
  return (request: Request, route: ParsedArtifactsRoute): AuthorizeResult => {
    const user = lookup(request);
    if (!user) return deny(401, SIGN_IN);
    const namespace = route.namespace ?? "";
    if (!isGardenNamespace(namespace)) return deny(403, `No access to namespace ${namespace || "(none)"}`);
    if (!route.repo) {
      // A repository list: allowed in any namespace the user has a grant in; filterRepos trims it.
      return gardenUsers[user].grants.some((grant) => grant.namespace === namespace)
        ? true
        : deny(403, `${gardenUsers[user].name} has no access to ${namespace}`);
    }
    const access = accessTo(user, namespace, route.repo);
    if (!access) return deny(403, `${gardenUsers[user].name} has no access to ${namespace}/${route.repo}`);
    if (level === "write" && access !== "write") return deny(403, `${gardenUsers[user].name} can only read ${namespace}/${route.repo}`);
    return true;
  };
}

/**
 * The rule map for Memory Garden's proxy. Reads follow each user's grants.
 * Writers may fork a workspace and create one from a template in their own
 * namespace, and list a repository's tokens. Nobody can mint, revoke or
 * delete through the proxy: agent tokens are minted by the Worker itself,
 * so their secrets never reach a browser.
 */
export function gardenRules(lookup: UserLookup): AuthorizeRules {
  const read = needs(lookup, "read");
  const write = needs(lookup, "write");
  return {
    namespaces: false,
    namespace: false,
    import: false,
    tokens: { GET: write, POST: false, DELETE: false },
    fork: {
      POST: (request, route) => {
        const allowed = write(request, route);
        if (allowed !== true) return allowed;
        if (!route.targetRepo || !REPO_NAME.test(route.targetRepo)) return deny(403, "Fork names use lowercase letters, digits and dashes.");
        return true;
      },
    },
    "from-template": {
      POST: (request, route) => {
        const allowed = write(request, route);
        if (allowed !== true) return allowed;
        return route.repo && REPO_NAME.test(route.repo) ? true : deny(403, "Workspace names use lowercase letters, digits and dashes.");
      },
    },
    repos: { GET: read, POST: false },
    repo: { GET: read, DELETE: false },
    log: { GET: read },
    refs: { GET: read },
    paths: { GET: read },
    commit: { GET: read },
    tree: { GET: read },
    blob: { GET: read },
    file: { GET: read },
    raw: { GET: read },
  };
}

/** Hides repositories the user has no grant for, from lists and by name. */
export function gardenRepoFilter(lookup: UserLookup) {
  return (request: Request, repos: readonly ArtifactRepo[], route: ParsedArtifactsRoute) => {
    const user = lookup(request);
    if (!user || !route.namespace) return [];
    return repos.filter((repo) => accessTo(user, route.namespace!, repo.name) !== null);
  };
}
