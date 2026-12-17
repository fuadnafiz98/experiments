// The data model of the Unity Ontology prototype (unitycatalog/unitycatalog, ontology branch),
// reduced to what a browser can hold. Field names follow the server's API where one exists.

export type PageState = "DRAFT" | "PUBLISHED"
export type PageType = "DEFAULT" | "CLASS" | "PROPERTY" | "RELATIONSHIP"
export type Cardinality = "ONE_TO_ONE" | "ONE_TO_MANY" | "MANY_TO_ONE" | "MANY_TO_MANY"
export type Datatype = "STRING" | "INTEGER" | "DECIMAL" | "BOOLEAN" | "DATE" | "TIMESTAMP" | "FLOAT"

export type LinkCategory = "RELATED_ASSETS" | "SOURCE"
export type LinkType = "table" | "url" | "page"

export interface Link {
  category: LinkCategory
  type: LinkType
  /** A table's full name, a URL, or a page ID. */
  id: string
}

export interface Column {
  name: string
  type: string
  comment?: string
}

export type Row = Record<string, string | number | boolean | null>

export interface Table {
  fullName: string
  comment: string
  columns: Column[]
  tags: Record<string, string>
  rows: Row[]
}

export interface Schema {
  fullName: string
  comment: string
  tags: Record<string, string>
}

export interface Domain {
  id: string
  name: string
  tagKey: string
  subtitle: string
  description: string
  draft: boolean
}

export interface Page {
  id: string
  domain: string
  title: string
  description: string
  body: string
  synonyms: string[]
  owners: string[]
  state: PageState
  pageType: PageType
  links: Link[]
  createdAt: number
  /** How the page was made: by hand, from a snippet, from RDF or by an agent. */
  madeBy: "curated" | "promoted" | "rdf" | "agent"
  /** The IRI an RDF import or export uses for the page. */
  externalId?: string
  /** CLASS and PROPERTY: the table that holds the rows. */
  dataMapping?: string
  /** PROPERTY: the column of the mapped table. */
  column?: string
  /** PROPERTY: the value type. */
  datatype?: Datatype
  /** PROPERTY: the class page the property belongs to. */
  appliesTo?: string
  /** RELATIONSHIP: the class pages it runs from and to. */
  origin?: string
  destination?: string
  cardinality?: Cardinality
  /** CLASS: the parent class page (rdfs:subClassOf). */
  subClassOf?: string
  /** Statements an RDF import kept but did not map, as Turtle text. */
  axioms?: string
}

export type ConnectorKind = "markdown_folder" | "csv_glossary"

export interface SourceFile {
  path: string
  text: string
}

export interface Source {
  id: string
  name: string
  connector: ConnectorKind
  baseUrl: string
  files: SourceFile[]
}

export interface Snippet {
  id: string
  sourceId: string
  /** The item's stable ID in its source, such as a file path and section. */
  externalId: string
  title: string
  body: string
  synonyms: string[]
  kind?: string
  links: Link[]
  updated: string
  createdAt: number
}

export interface SyncRun {
  id: string
  sourceId: string
  at: number
  state: "SUCCEEDED" | "FAILED_SAFE"
  forced: boolean
  added: string[]
  updated: string[]
  unchanged: number
  removed: string[]
  problems: string[]
}

export interface Persona {
  id: string
  name: string
  summary: string
  /** Metastore admin: reads everything, runs syncs, promotes and exports. */
  admin: boolean
  /** Domains where the persona holds MODIFY or MANAGE, and so curates pages. */
  curates: string[]
  /** Tables the persona can SELECT. "*" means every table. */
  tables: string[] | "*"
  canCreateDomain: boolean
}

export interface AgentStep {
  tool: string
  arguments: Record<string, unknown>
  thought: string
}

export interface AgentScenario {
  id: string
  question: string
  /** What an agent without the ontology does, and why it is wrong. */
  naive: { sql: string; explanation: string; compute: (tables: Record<string, Row[]>) => number | string }
  /** The governed answer the ontology leads to. */
  governed: { sql: string; explanation: string; compute: (tables: Record<string, Row[]>) => number | string; needs: string[] }
  steps: AgentStep[]
  /** A rule the user tells the agent, which it saves as a draft page. */
  draft?: { title: string; content: string; domain: string; description: string; synonyms: string[]; linked_assets: { asset_type: string; asset_id: string }[] }
  /** Formats an answer for display. */
  format: (value: number | string) => string
}

export interface World {
  id: string
  name: string
  industry: string
  summary: string
  catalog: string
  schemas: Schema[]
  tables: Table[]
  domains: Domain[]
  pages: Page[]
  sources: Source[]
  personas: Persona[]
  turtle: string
  scenarios: AgentScenario[]
  searches: string[]
}

export interface State {
  world: World
  schemas: Schema[]
  tables: Table[]
  domains: Domain[]
  pages: Page[]
  sources: Source[]
  snippets: Snippet[]
  runs: SyncRun[]
  feedback: unknown[]
  audit: AuditEntry[]
  clock: number
  settings: { failSafeShare: number; candidateCap: number; authorization: boolean }
}

export interface AuditEntry {
  at: number
  actor: string
  action: string
  detail: string
  allowed: boolean
}
