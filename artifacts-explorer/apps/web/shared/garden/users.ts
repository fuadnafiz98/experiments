/**
 * Demo identities and the access each one has to workspace memory.
 * Each user owns one namespace (memory-<user>), and some workspaces are
 * shared read-only with another user.
 */

export const GARDEN_NAMESPACES = ["memory-maya", "memory-sam", "memory-priya"] as const;
export type GardenNamespace = (typeof GARDEN_NAMESPACES)[number];

export function isGardenNamespace(value: unknown): value is GardenNamespace {
  return typeof value === "string" && (GARDEN_NAMESPACES as readonly string[]).includes(value);
}

export type Access = "write" | "read";

interface Grant {
  namespace: GardenNamespace;
  /** A repository name, or "*" for every repository in the namespace. */
  repo: string;
  access: Access;
}

export interface GardenUser {
  id: GardenUserId;
  name: string;
  summary: string;
  grants: Grant[];
}

export const gardenUsers = {
  maya: {
    id: "maya",
    name: "Maya Chen",
    summary: "Owns the checkout app workspace",
    grants: [{ namespace: "memory-maya", repo: "*", access: "write" }],
  },
  sam: {
    id: "sam",
    name: "Sam Okafor",
    summary: "Owns the docs site, reads Maya's checkout app",
    grants: [
      { namespace: "memory-sam", repo: "*", access: "write" },
      { namespace: "memory-maya", repo: "checkout-app", access: "read" },
    ],
  },
  priya: {
    id: "priya",
    name: "Priya Raman",
    summary: "Owns the data pipeline, reads Sam's docs site",
    grants: [
      { namespace: "memory-priya", repo: "*", access: "write" },
      { namespace: "memory-sam", repo: "docs-site", access: "read" },
    ],
  },
} as const satisfies Record<string, Omit<GardenUser, "id" | "grants"> & { id: string; grants: readonly Grant[] }>;

export type GardenUserId = keyof typeof gardenUsers;

export function isGardenUserId(value: unknown): value is GardenUserId {
  return typeof value === "string" && Object.hasOwn(gardenUsers, value);
}

/** The strongest access a user has to one repository, or null. */
export function accessTo(user: GardenUserId, namespace: string, repo: string): Access | null {
  let best: Access | null = null;
  for (const grant of gardenUsers[user].grants) {
    if (grant.namespace !== namespace) continue;
    if (grant.repo !== "*" && grant.repo !== repo) continue;
    if (grant.access === "write") return "write";
    best = "read";
  }
  return best;
}

/** Namespaces where the user can read at least one repository. */
export function namespacesFor(user: GardenUserId): GardenNamespace[] {
  return GARDEN_NAMESPACES.filter((ns) => gardenUsers[user].grants.some((grant) => grant.namespace === ns));
}

/** The namespace a user writes new workspaces into. */
export function homeNamespace(user: GardenUserId): GardenNamespace {
  return `memory-${user}` as GardenNamespace;
}

/** Repository names Artifacts accepts, kept short for the demo. */
export const REPO_NAME = /^[a-z0-9][a-z0-9-]{1,48}$/;
