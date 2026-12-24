/**
 * Where a namespace of Shoal is in Reef. Search asks for "shoal-threads". A rebuild fills a copy with another name and then changes
 * the row here, so searches move over between two requests. With a key, private channels and direct messages are in an encrypted
 * namespace of their own.
 */
import type { DatabaseSync } from "node:sqlite";

export interface Route { open: string; sealed: string | null }

/** The name of the key in Reef's REEF_KEYS_FILE. Without one everything is in open namespaces. */
export const sealedKeyName = (): string | null => process.env.SHOAL_PRIVATE_KEY_NAME?.trim() || null;
export const sealedName = (open: string): string => `${open}-private`;

export const storedRoute = (db: DatabaseSync, name: string): Route | undefined =>
  db.prepare("SELECT open, sealed FROM index_namespaces WHERE name = ?").get(name) as Route | undefined;

/** An index from before this table has no rows in it. It is where its name says, and open. */
export const routeOf = (db: DatabaseSync, name: string): Route => storedRoute(db, name) ?? { open: name, sealed: null };

export const routes = (db: DatabaseSync): (Route & { name: string })[] =>
  (db.prepare("SELECT name, open, sealed FROM index_namespaces ORDER BY name").all() as unknown as (Route & { name: string })[]).map(row => ({ ...row }));

export function saveRoute(db: DatabaseSync, name: string, { open, sealed }: Route): void {
  db.prepare("INSERT OR REPLACE INTO index_namespaces (name, open, sealed) VALUES (?, ?, ?)").run(name, open, sealed);
}

export interface Build extends Route { name: string; branched: number; position: number }

/** The copy that a rebuild is filling. Until it takes over, every write goes to it as well. */
export const buildOf = (db: DatabaseSync, name: string): Build | undefined =>
  db.prepare("SELECT name, open, sealed, branched, position FROM index_builds WHERE name = ?").get(name) as Build | undefined;
