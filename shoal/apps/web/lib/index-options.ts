/** The options of single attributes that administrators chose. They are kept in the app database, so that every later write and every rebuild uses them too. */
import type { AttributeSchema, AttributeSchemaConfig } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { DatabaseSync } from "node:sqlite";
import type { SearchScope } from "./contract";
import { schemas } from "./namespaces";

/** The languages of Reef that have a stemmer. */
export const languages = ["arabic", "danish", "dutch", "english", "finnish", "french", "german", "greek", "hungarian", "italian", "norwegian", "portuguese", "romanian", "russian", "spanish", "swedish", "tamil", "turkish"] as const;
export type Language = typeof languages[number];
/** Reef cannot remove stopwords in these. */
const withoutStopwords = new Set<Language>(["arabic", "greek", "romanian", "tamil", "turkish"]);

export interface AttributeOptions {
  filterable?: boolean; fuzzy?: boolean; regex?: boolean; glob?: boolean;
  search?: boolean; language?: Language; stemming?: boolean;
  precision?: "f32" | "f16";
}
export type OptionName = keyof AttributeOptions;

export function chosenOptions(db: DatabaseSync, scope: SearchScope): Map<string, AttributeOptions> {
  return new Map((db.prepare("SELECT attribute, options FROM index_options WHERE scope = ?").all(scope) as { attribute: string; options: string }[]).map(({ attribute, options }) => [attribute, JSON.parse(options) as AttributeOptions]));
}

export function saveOptions(db: DatabaseSync, scope: SearchScope, attribute: string, options: AttributeOptions): void {
  db.prepare("INSERT OR REPLACE INTO index_options (scope, attribute, options) VALUES (?, ?, ?)").run(scope, attribute, JSON.stringify(options));
}

export function withOptions(schema: AttributeSchemaConfig, { search, language, stemming, precision, ...switches }: AttributeOptions): AttributeSchemaConfig {
  const current = typeof schema.full_text_search === "object" ? schema.full_text_search : undefined;
  const analysed = search ?? schema.full_text_search !== undefined;
  const chosen = (language ?? current?.language ?? "english") as Language;
  return {
    ...schema, ...switches,
    ...(analysed ? { full_text_search: { ...current, language: chosen, stemming: stemming ?? current?.stemming ?? true, remove_stopwords: !withoutStopwords.has(chosen), ascii_folding: true } } : {}),
    ...(precision && schema.embed && typeof schema.embed === "object" ? { embed: { ...schema.embed, dtype: precision } } : {}),
  } as AttributeSchemaConfig;
}

const asConfig = (schema: AttributeSchema): AttributeSchemaConfig => typeof schema === "string" ? { type: schema } : schema as AttributeSchemaConfig;

/** The schema that writes send: Shoal's own with the chosen options. */
export function schemaFor(db: DatabaseSync, scope: SearchScope): Record<string, AttributeSchemaConfig> {
  const chosen = chosenOptions(db, scope);
  return Object.fromEntries(Object.entries(schemas[scope]()).map(([name, schema]) => [name, chosen.has(name) ? withOptions(asConfig(schema), chosen.get(name)!) : asConfig(schema)]));
}
