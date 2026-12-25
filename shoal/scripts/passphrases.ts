/**
 * Sets who can sign in: npm run passphrases -- <handle>... | --everyone | --sample
 *
 *   <handle>...   gives these people a new random passphrase and prints it once
 *   --everyone    the same for all people
 *   --sample      gives everybody without a passphrase the public one of the generated company
 *
 * The app database keeps salted hashes only. A new passphrase ends the person's sessions.
 */
import { randomBytes } from "node:crypto";
import { parseArgs } from "node:util";
import { openDatabase } from "../apps/web/lib/db";
import { samplePassphrase, setPassphrase } from "../apps/web/lib/session";
import { people } from "../apps/web/lib/store";
import { loadEnvironment } from "./environment";

loadEnvironment();
const { values, positionals } = parseArgs({ allowPositionals: true, options: { everyone: { type: "boolean", default: false }, sample: { type: "boolean", default: false } } });
if (Number(values.everyone) + Number(values.sample) + Number(positionals.length > 0) !== 1) throw new Error("Name people by their handle, or use --everyone or --sample.");

const db = openDatabase();
const everybody = people(db);
if (values.sample) {
  const known = new Set(db.prepare("SELECT person_id AS id FROM credentials").all().map(row => row.id));
  const missing = everybody.filter(({ id }) => !known.has(id));
  await Promise.all(missing.map(({ id }) => setPassphrase(db, id, samplePassphrase, { sample: true })));
  console.log(`${missing.length} people sign in with the public sample passphrase "${samplePassphrase}"`);
} else {
  const unknown = positionals.filter(handle => !everybody.some(person => person.handle === handle));
  if (unknown.length) throw new Error(`Nobody has the handle ${unknown.join(", ")}.`);
  for (const { id, name, handle } of everybody.filter(person => values.everyone || positionals.includes(person.handle))) {
    const passphrase = randomBytes(12).toString("base64url");
    await setPassphrase(db, id, passphrase);
    console.log(`${name} (${handle}): ${passphrase}`);
  }
}
db.close();
