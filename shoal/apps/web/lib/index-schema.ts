/** What Reef can do with each attribute, and changing it. */
import type { AttributeSchemaConfig } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { DatabaseSync } from "node:sqlite";
import { record } from "./audit";
import type { AttributeView, Id, SchemaView, SearchScope } from "./contract";
import { transaction } from "./db";
import { type AttributeOptions, chosenOptions, languages, type OptionName, saveOptions, schemaFor } from "./index-options";
import { namespaceExists } from "./index-writes";
import { messageNamespace, schemas, scopeOf, singleNamespace, textAttribute } from "./namespaces";
import { startOperation } from "./operations";
import { exclusively } from "./queue";
import { reef } from "./reef";
import { RequestError } from "./route";
import { routeOf, routes, sealedKeyName } from "./routing";
import { pages } from "./store";

const scopes: SearchScope[] = ["messages", "threads", "memory", "documents"];
/** Permissions and dates depend on these, so they always stay filterable. */
const fixed = new Set(["channel_id", "author_id", "thread_id", "document_id", "month", "revision", "text_hash"]);

/** The namespaces of a kind that have been written to. A new company has no memory yet, for example. */
export async function namespacesOf(db: DatabaseSync, scope: SearchScope): Promise<string[]> {
  const names = scope === "messages" ? pages.years(db).map(messageNamespace) : [singleNamespace[scope]];
  const exist = await Promise.all(names.map(name => namespaceExists(routeOf(db, name).open)));
  return names.filter((_, index) => exist[index]);
}

function changeableOptions(scope: SearchScope, name: string, type: string): OptionName[] {
  if (type !== "string" || fixed.has(name)) return [];
  if (name === textAttribute[scope]) return ["language", "stemming", "fuzzy", "regex", "glob", "precision"];
  return ["filterable", "search", "fuzzy", "regex", "glob"];
}

/** Shoal's own schema asks Reef for what its searches, lists and removals use. Without one of these they would fail for everybody. */
function isNeeded(scope: SearchScope, name: string, option: OptionName): boolean {
  const own = schemas[scope]()[name];
  return typeof own === "object" && (own as Partial<Record<OptionName, unknown>>)[option] === true;
}

const precisionOf = (type: string | undefined): string | null => type?.match(/(f32|f16|i8)$/)?.[1] ?? null;

/** The schema that Reef has, from the newest namespace of each kind. */
export async function schemaView(db: DatabaseSync): Promise<SchemaView> {
  const attributes: AttributeView[] = [];
  for (const scope of scopes) {
    const name = (await namespacesOf(db, scope)).at(-1);
    if (!name) continue;
    const { schema } = await reef().namespace(routeOf(db, name).open).metadata({}, { maxRetries: 0 });
    const chosen = chosenOptions(db, scope);
    for (const attribute of Object.keys(schemaFor(db, scope))) {
      const config = schema[attribute] as AttributeSchemaConfig | undefined;
      if (!config) continue;
      const type = String(config.type);
      const analysed = typeof config.full_text_search === "object" && config.full_text_search ? config.full_text_search : null;
      const precision = config.embed ? precisionOf(String(schema[`embed_${attribute}`]?.type)) : null;
      const options = {
        filterable: config.filterable ?? !analysed, fuzzy: config.fuzzy === true, regex: config.regex === true, glob: config.glob === true, search: analysed !== null,
        language: analysed?.language ?? null, stemming: analysed?.stemming ?? false, precision,
      };
      attributes.push({
        scope, name: attribute, type, options, needsRebuild: precision !== null && (chosen.get(attribute)?.precision ?? "f32") !== precision,
        // What is needed and off, for example since an earlier version, can be switched on.
        changeable: changeableOptions(scope, attribute, type).filter(option => !(isNeeded(scope, attribute, option) && options[option])),
      });
    }
  }
  return { attributes, languages: [...languages], encryption: { configured: sealedKeyName() !== null, active: routes(db).some(({ sealed }) => sealed !== null) } };
}

export interface OptionChange { scope: SearchScope; attribute: string; option: OptionName; value: boolean | string }

function checked({ scope, attribute, option, value }: OptionChange): AttributeOptions {
  if (!changeableOptions(scope, attribute, "string").includes(option)) throw new RequestError(400, "This option cannot be changed here.");
  const fits = option === "language" ? languages.includes(value as never) : option === "precision" ? value === "f32" || value === "f16" : typeof value === "boolean";
  if (!fits) throw new RequestError(400, "This is not a value for the option.");
  if (value === false && isNeeded(scope, attribute, option)) throw new RequestError(400, "Shoal's search needs this option, so it cannot be switched off.");
  return { [option]: value };
}

/**
 * Applies an option to every namespace of its kind. Reef writes the new index inside the request, so the operation shows which
 * namespace is at it. The precision of vectors is fixed when a namespace is made, so that waits for the next rebuild.
 */
export function changeOption(db: DatabaseSync, personId: Id, change: OptionChange): { operation: number | null; finished: Promise<void> } {
  const { scope, attribute, option, value } = change;
  const type = schemaFor(db, scope)[attribute]?.type;
  if (type !== "string") throw new RequestError(400, "This option cannot be changed here.");
  const options = { ...chosenOptions(db, scope).get(attribute), ...checked(change) };
  const save = () => transaction(db, () => {
    saveOptions(db, scope, attribute, options);
    record(db, personId, "index option changed", null, { scope, attribute, option, value });
  });
  if (option === "precision") {
    save();
    return { operation: null, finished: Promise.resolve() };
  }
  const { id, finished } = startOperation(db, { kind: "schema", label: `Change ${option} of ${attribute} in ${scope}`, personId }, async report => {
    // Later writes carry the whole schema, so the choice has to be known before the first namespace has it.
    save();
    const names = await namespacesOf(db, scope);
    const times: Record<string, number> = {};
    report({ total: names.length, done: 0 });
    for (const [index, name] of names.entries()) {
      const { open, sealed } = routeOf(db, name);
      for (const part of [open, ...sealed ? [sealed] : []]) {
        report({ stage: `Reef is indexing ${part}`, done: index });
        const started = performance.now();
        await exclusively(db, name, () => reef().namespace(part).updateSchema({ schema: { [attribute]: schemaFor(db, scopeOf(name))[attribute]! } }, { maxRetries: 0, timeout: 600_000 }));
        times[part] = Math.round(performance.now() - started);
      }
    }
    report({ stage: "", done: names.length });
    return { milliseconds: times };
  });
  return { operation: id, finished };
}
