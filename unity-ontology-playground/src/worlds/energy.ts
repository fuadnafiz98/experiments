// An invented electric utility. SAIDI and SAIFI follow IEEE 1366 rules: sustained, unplanned
// interruptions, with major event days set aside. The wiki still carries an outdated threshold.
import type { Row, World } from "../engine/types.ts"
import { DAY, at, cls, cols, iso, isoTs, page, pageLink, personas, prop, rel, rng, table, url, type Rows } from "./helpers.ts"

const C = "gridline"
const T = {
  feeders: `${C}.network.feeders`,
  substations: `${C}.network.substations`,
  outages: `${C}.network.outages`,
  med: `${C}.network.major_event_days`,
  servicePoints: `${C}.customers.service_points`,
  workOrders: `${C}.field.work_orders`,
}

function build(): Rows {
  const r = rng(23)
  const substations: Row[] = ["Ashby", "Brook Hollow", "Cedar Gap", "Dunmore"].map((name, i) => ({ substation_id: `SUB${i + 1}`, name, region: i < 2 ? "NORTH" : "SOUTH" }))
  const feeders: Row[] = Array.from({ length: 16 }, (_, i) => ({ feeder_id: `F${101 + i}`, substation_id: `SUB${(i % 4) + 1}`, voltage_kv: r.pick([12.47, 13.8, 34.5]), circuit_miles: r.int(8, 42), customers_served: r.int(600, 2400) }))
  const servicePoints: Row[] = []
  let sp = 0
  for (const f of feeders) {
    const count = Math.round((f.customers_served as number) / 40)
    for (let k = 0; k < count; k++) servicePoints.push({ meter_id: `M${++sp}`, feeder_id: f.feeder_id as string, customer_class: r.pick(["RESIDENTIAL", "RESIDENTIAL", "RESIDENTIAL", "COMMERCIAL", "INDUSTRIAL"]), is_active: r.chance(0.95), weight: 40 })
  }
  const medDays = ["2026-08-14", "2026-08-15", "2026-09-29"]
  const outages: Row[] = []
  for (let i = 0; i < 150; i++) {
    const day = at("2026-07-01") + r.int(0, 91) * DAY
    const onMed = r.chance(0.18)
    const date = onMed ? r.pick(medDays) : iso(day)
    const start = at(date) + r.int(0, 86_000) * 1000
    const momentary = r.chance(0.3)
    const minutes = momentary ? r.int(1, 4) : onMed ? r.int(120, 1400) : r.int(6, 300)
    const f = r.pick(feeders)
    outages.push({
      outage_id: `OUT${5000 + i}`,
      feeder_id: f.feeder_id as string,
      start_ts: isoTs(start),
      restore_ts: isoTs(start + minutes * 60_000),
      cause: onMed ? "WEATHER" : r.pick(["VEGETATION", "EQUIPMENT", "ANIMAL", "WEATHER", "PLANNED", "UNKNOWN"]),
      customers_interrupted: Math.round((f.customers_served as number) * r.pick([0.02, 0.05, 0.1, 0.3])),
    })
  }
  outages.sort((a, b) => String(a.start_ts).localeCompare(String(b.start_ts)))
  const med: Row[] = medDays.map((d) => ({ event_date: d, method: "IEEE 1366 2.5 beta", threshold_minutes: 41.2 }))
  const workOrders: Row[] = outages.slice(0, 80).map((o, i) => ({ work_order_id: `WO${i + 1}`, outage_id: o.outage_id as string, crew: r.pick(["Crew 3", "Crew 7", "Crew 12"]), status: r.pick(["CLOSED", "CLOSED", "OPEN"]) }))
  return { [T.substations]: substations, [T.feeders]: feeders, [T.outages]: outages, [T.med]: med, [T.servicePoints]: servicePoints, [T.workOrders]: workOrders }
}
const rows = build()

const Q3 = [at("2026-07-01"), at("2026-10-01")]
const minutes = (o: Row) => (Date.parse(o.restore_ts as string) - Date.parse(o.start_ts as string)) / 60_000

function indices(t: Rows, governed: boolean, threshold = 5) {
  const meds = new Set(t[T.med].map((m) => m.event_date))
  const outs = t[T.outages].filter((o) => {
    const s = Date.parse(o.start_ts as string)
    if (s < Q3[0] || s >= Q3[1]) return false
    if (!governed) return true
    return minutes(o) >= threshold && o.cause !== "PLANNED" && !meds.has((o.start_ts as string).slice(0, 10))
  })
  const served = governed
    ? t[T.servicePoints].filter((s) => s.is_active).reduce((a, s) => a + (s.weight as number), 0)
    : t[T.feeders].reduce((a, f) => a + (f.customers_served as number), 0)
  const cmi = outs.reduce((a, o) => a + minutes(o) * (o.customers_interrupted as number), 0)
  const ci = outs.reduce((a, o) => a + (o.customers_interrupted as number), 0)
  return { saidi: cmi / served, saifi: ci / served }
}

const wiki: Record<string, string> = {
  "reliability/saidi.md": `+++
title = "SAIDI"
tables = ["${T.outages}", "${T.servicePoints}", "${T.med}"]
synonyms = ["system average interruption duration index", "outage minutes per customer"]
updated = 2025-03-01T00:00:00Z
+++

SAIDI is customer minutes interrupted divided by total customers served, for the period. Only sustained interruptions count. An interruption is sustained when it lasts at least 1 minute.

Outages on major event days are reported separately.
`,
  "reliability/saifi.md": `+++
title = "SAIFI"
tables = ["${T.outages}", "${T.servicePoints}"]
synonyms = ["system average interruption frequency index"]
+++

SAIFI is the total number of customers interrupted by sustained interruptions divided by total customers served.
`,
  "reliability/major-event-days.md": `+++
title = "Major event days"
tables = ["${T.med}"]
synonyms = ["MED", "storm days"]
+++

# Major event days

## How they are chosen

A day is a major event day when its daily SAIDI exceeds the threshold from the IEEE 1366 2.5 beta method, computed over the past five years.

## How to use them

Exclude outages that start on a major event day from SAIDI, SAIFI and CAIDI. Report the excluded days alongside the indices.
`,
  "reliability/planned-outages.md": `+++
title = "Planned outages"
tables = ["${T.outages}"]
+++

Outages with cause PLANNED were scheduled with customer notice. They are not reliability events and are left out of every index.
`,
  "network/customers-served.md": `+++
title = "Customers served"
tables = ["${T.servicePoints}", "${T.feeders}"]
synonyms = ["customer count"]
+++

Customers served is the weighted count of active service points: sum \`weight\` where \`is_active\`. The \`customers_served\` column on feeders is a planning estimate and must not be used as a denominator.
`,
  "joins/outages-to-feeders.md": `+++
kind = "JOIN_HINT"
title = "Outages to feeders"
tables = ["${T.outages}", "${T.feeders}"]
+++

\`outages.feeder_id = feeders.feeder_id\`, MANY_TO_ONE.
`,
  "safety/storm-staffing.md": `+++
title = "Storm staffing"
synonyms = ["mutual aid"]
+++

When a storm is forecast, line crews move to 16-hour shifts and mutual aid is requested from neighbouring utilities 48 hours ahead.
`,
}

const glossary = `term,definition,synonyms,tables
CAIDI,Average restoration time: SAIDI divided by SAIFI.,customer average interruption duration index,${T.outages}
MAIFI,Momentary interruptions per customer. Interruptions under 5 minutes.,momentary average interruption frequency,${T.outages}
Feeder,A distribution circuit leaving a substation.,circuit,${T.feeders}
Recloser,A breaker that recloses automatically. Most momentary interruptions come from reclosers.,,
Vegetation management,Tree trimming along feeders on a four-year cycle.,tree trimming,${T.feeders}
`

const ex = "https://ontology.gridline.example/"

export const energy: World = {
  id: "energy",
  name: "Gridline Energy",
  industry: "Utilities",
  summary: "An electric distribution utility. SAIDI and SAIFI need sustained, unplanned outages outside major event days, and the wiki's threshold is out of date.",
  catalog: C,
  schemas: [
    { fullName: `${C}.network`, comment: "Substations, feeders and outages.", tags: { grid_ops: "" } },
    { fullName: `${C}.customers`, comment: "Service points and meters.", tags: { customer_ops: "" } },
    { fullName: `${C}.field`, comment: "Field crews and work orders.", tags: { grid_ops: "" } },
  ],
  tables: [
    { fullName: T.substations, comment: "Distribution substations.", columns: cols("substation_id STRING | name STRING | region STRING"), tags: {}, rows: rows[T.substations] },
    { fullName: T.feeders, comment: "Distribution feeders.", columns: cols("feeder_id STRING | substation_id STRING | voltage_kv DOUBLE | circuit_miles INT | customers_served INT Planning estimate"), tags: {}, rows: rows[T.feeders] },
    { fullName: T.outages, comment: "One row per interruption on a feeder.", columns: cols("outage_id STRING | feeder_id STRING | start_ts TIMESTAMP | restore_ts TIMESTAMP | cause STRING | customers_interrupted INT"), tags: { reliability: "" }, rows: rows[T.outages] },
    { fullName: T.med, comment: "Major event days by the 2.5 beta method.", columns: cols("event_date DATE | method STRING | threshold_minutes DOUBLE"), tags: { reliability: "" }, rows: rows[T.med] },
    { fullName: T.servicePoints, comment: "Metered service points. Each row stands for 40 customers in this sample.", columns: cols("meter_id STRING | feeder_id STRING | customer_class STRING | is_active BOOLEAN | weight INT"), tags: { reliability: "" }, rows: rows[T.servicePoints] },
    { fullName: T.workOrders, comment: "Crew work orders.", columns: cols("work_order_id STRING | outage_id STRING | crew STRING | status STRING"), tags: {}, rows: rows[T.workOrders] },
  ],
  domains: [
    { id: "reliability", name: "Reliability", tagKey: "reliability", subtitle: "IEEE 1366 indices", description: "SAIDI, SAIFI, CAIDI and the rules behind them.", draft: false },
    { id: "grid-ops", name: "Grid operations", tagKey: "grid_ops", subtitle: "Network and field", description: "Network and field schemas.", draft: false },
    { id: "customer-ops", name: "Customer operations", tagKey: "customer_ops", subtitle: "Meters and accounts", description: "The customers schema.", draft: false },
  ],
  pages: [
    cls("feeder", "grid-ops", "Feeder", "A distribution circuit leaving a substation.", T.feeders, { externalId: `${ex}Feeder` }),
    cls("substation", "grid-ops", "Substation", "Steps transmission voltage down for distribution feeders.", T.substations),
    cls("outage", "reliability", "Outage", "An interruption of supply on a feeder.", T.outages, { externalId: `${ex}Outage`, synonyms: ["interruption"] }),
    cls("service-point", "customer-ops", "Service point", "A metered connection that serves customers.", T.servicePoints),
    prop("outage-cause", "reliability", "Outage cause", "VEGETATION, EQUIPMENT, ANIMAL, WEATHER, PLANNED or UNKNOWN.", "outage", T.outages, "cause", "STRING"),
    prop("customers-interrupted", "reliability", "Customers interrupted", "Customers who lost supply in the outage.", "outage", T.outages, "customers_interrupted", "INTEGER"),
    prop("voltage", "grid-ops", "Voltage", "The feeder's nominal voltage in kV.", "feeder", T.feeders, "voltage_kv", "DECIMAL"),
    rel("on-feeder", "reliability", "on feeder", "The feeder the outage happened on.", "outage", "feeder", "MANY_TO_ONE"),
    rel("fed-from", "grid-ops", "fed from", "The substation a feeder leaves.", "feeder", "substation", "MANY_TO_ONE"),
    rel("serves", "customer-ops", "served by", "The feeder a service point is connected to.", "service-point", "feeder", "MANY_TO_ONE"),
    page("sustained-interruption", "reliability", "Sustained interruption", "An interruption that lasts at least 5 minutes, per IEEE 1366-2022.", {
      synonyms: ["sustained outage"],
      body: "Interruptions shorter than 5 minutes are momentary and count toward MAIFI, not SAIDI or SAIFI.\n\nThe wiki still says 1 minute. That threshold was retired in 2025; this page supersedes it.",
      links: [table(T.outages), url("https://standards.ieee.org/ieee/1366/")],
    }),
    page("saidi", "reliability", "SAIDI", "Customer minutes of sustained, unplanned interruption per customer served, excluding major event days.", {
      synonyms: ["system average interruption duration index"],
      body: "Numerator: sum of duration in minutes times customers interrupted, for outages that are sustained, not PLANNED, and do not start on a major event day.\nDenominator: customers served, the weighted count of active service points.",
      links: [table(T.outages), table(T.med), table(T.servicePoints), pageLink("sustained-interruption")],
    }),
    page("vegetation-risk", "reliability", "Vegetation risk score", "A 0 to 100 score per feeder from tree density and trim age.", { state: "DRAFT", owners: ["analyst"], body: "Draft model from the reliability engineer. Weights still under review.", links: [table(T.feeders)] }),
  ],
  sources: [
    { id: "ops-wiki", name: "Operations wiki", connector: "markdown_folder", baseUrl: "https://wiki.gridline.example", files: Object.entries(wiki).map(([path, text]) => ({ path, text })) },
    { id: "grid-glossary", name: "Grid glossary", connector: "csv_glossary", baseUrl: "", files: [{ path: "grid-glossary.csv", text: glossary }] },
  ],
  personas: personas({ curatorName: "Reliability curator", curatorDomain: "reliability", analystName: "Reliability engineer", analystTables: [T.feeders, T.substations, T.outages, T.med, T.servicePoints], analystNote: "Reads the network and service point tables, but not field work orders." }),
  searches: ["SAIDI", "sustained", "major event days", "MED", "customers served", "planned", "momentary"],
  turtle: `# Gridline asset ontology, exported from the asset register.
@prefix ex:   <https://ontology.gridline.example/> .
@prefix dom:  <https://ontology.gridline.example/domains/> .
@prefix owl:  <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
@prefix uc:   <https://unitycatalog.io/ns/knowledge#> .

<https://catalog.gridline.example/feeders> a uc:Table ; uc:fullName "${T.feeders}" .
<https://catalog.gridline.example/work-orders> a uc:Table ; uc:fullName "${T.workOrders}" .

ex:Feeder a owl:Class ;
  rdfs:label "Feeder" ;
  skos:definition "A distribution circuit leaving a substation." ;
  dcterms:description "Feeders are numbered by substation. A feeder can be backfed from a neighbour during switching." ;
  skos:altLabel "circuit" ;
  skos:inScheme dom:grid-ops ;
  uc:mapsTo <https://catalog.gridline.example/feeders> .

ex:Recloser a owl:Class ;
  rdfs:label "Recloser" ;
  skos:definition "A breaker that opens on a fault and recloses automatically." ;
  skos:inScheme dom:grid-ops ;
  rdfs:subClassOf ex:ProtectionDevice .

ex:ProtectionDevice a owl:Class ;
  rdfs:label "Protection device" ;
  skos:definition "Equipment that isolates faults: breakers, reclosers and fuses." ;
  skos:inScheme dom:grid-ops .

ex:WorkOrder a owl:Class ;
  rdfs:label "Work order" ;
  skos:definition "A crew assignment to restore or repair equipment." ;
  skos:inScheme dom:grid-ops ;
  uc:mapsTo <https://catalog.gridline.example/work-orders> .

ex:circuitMiles a owl:DatatypeProperty ;
  rdfs:label "Circuit miles" ;
  skos:definition "Overhead and underground length of the feeder." ;
  rdfs:domain ex:Feeder ;
  rdfs:range xsd:integer ;
  uc:mapsTo <https://catalog.gridline.example/feeders> ;
  uc:mapsToColumn "circuit_miles" .

ex:protects a owl:ObjectProperty, owl:InverseFunctionalProperty ;
  rdfs:label "protects" ;
  skos:definition "The feeder a protection device sits on." ;
  rdfs:domain ex:ProtectionDevice ;
  rdfs:range ex:Feeder .

ex:restores a owl:ObjectProperty ;
  rdfs:label "restores" ;
  skos:definition "The feeder a work order restores." ;
  rdfs:domain ex:WorkOrder ;
  rdfs:range ex:Feeder ;
  uc:cardinality uc:MANY_TO_ONE .

ex:CAIDI a skos:Concept ;
  skos:prefLabel "CAIDI" ;
  skos:altLabel "customer average interruption duration index" ;
  skos:definition "Average restoration time in minutes: SAIDI divided by SAIFI." ;
  skos:inScheme dom:reliability .
`,
  scenarios: [
    {
      id: "saidi",
      question: "What was SAIDI for Q3?",
      format: (v) => `${v} minutes`,
      naive: {
        sql: `SELECT SUM((unix_timestamp(restore_ts) - unix_timestamp(start_ts)) / 60.0 * customers_interrupted)\n     / (SELECT SUM(customers_served) FROM ${T.feeders})\nFROM ${T.outages}\nWHERE start_ts >= '2026-07-01' AND start_ts < '2026-10-01'`,
        explanation: "Counts every outage, momentary, planned and storm days included, and divides by the feeders' planning estimate.",
        compute: (t) => indices(t, false).saidi.toFixed(1),
      },
      governed: {
        sql: `-- SAIDI page: sustained (>= 5 min, per the published page, not the wiki's 1 min),\n-- not PLANNED, not on a major event day; denominator from service points.\nSELECT SUM(dur_min * customers_interrupted) / (\n  SELECT SUM(weight) FROM ${T.servicePoints} WHERE is_active)\nFROM (\n  SELECT *, (unix_timestamp(restore_ts) - unix_timestamp(start_ts)) / 60.0 AS dur_min\n  FROM ${T.outages}\n  WHERE start_ts >= '2026-07-01' AND start_ts < '2026-10-01'\n    AND cause <> 'PLANNED'\n    AND DATE(start_ts) NOT IN (SELECT event_date FROM ${T.med})) o\nWHERE dur_min >= 5`,
        explanation: "Sustained, unplanned outages outside major event days, over customers served from active service points.",
        needs: [T.outages, T.med, T.servicePoints],
        compute: (t) => indices(t, true).saidi.toFixed(1),
      },
      steps: [
        { tool: "ontology_search", arguments: { search_query: "SAIDI", user_question: "What was SAIDI for Q3?" }, thought: "A published page and a wiki snippet both define SAIDI." },
        { tool: "ontology_get_asset_info", arguments: { asset_type: "knowledge_page", asset_id: "saidi" }, thought: "Prefer the published page; read it." },
        { tool: "ontology_search", arguments: { search_query: "sustained" }, thought: "The page and the wiki disagree on the sustained threshold. Check which source is authoritative." },
        { tool: "ontology_get_asset_info", arguments: { asset_type: "knowledge_page", asset_id: "sustained-interruption" }, thought: "The published page says 5 minutes and supersedes the wiki's 1 minute." },
        { tool: "ontology_search", arguments: { search_query: "customers served" }, thought: "Find the right denominator." },
        { tool: "ontology_search", arguments: { search_query: "MED" }, thought: "Find the major event day rule." },
        { tool: "ontology_submit_feedback", arguments: { user_question: "What was SAIDI for Q3?", search_query: "SAIDI", citations: [{ id: "saidi", kind: "page", rank: 1 }, { id: "sustained-interruption", kind: "page", rank: 1 }], feedback: [{ id: "ops-wiki:reliability/saidi", kind: "snippet", rating: "negative", reason: "Says 1 minute; the published page says 5." }], outcome: "answered" }, thought: "Flag the stale wiki snippet in feedback." },
      ],
      draft: {
        title: "Fix the wiki SAIDI threshold",
        content: "The Operations wiki page reliability/saidi still uses a 1-minute sustained threshold. Update it to 5 minutes to match the Sustained interruption page.",
        domain: "reliability",
        description: "The wiki's SAIDI threshold is out of date.",
        synonyms: [],
        linked_assets: [{ asset_type: "page", asset_id: "sustained-interruption" }, { asset_type: "url", asset_id: "https://wiki.gridline.example/reliability/saidi" }],
      },
    },
    {
      id: "saifi",
      question: "How often was the average customer interrupted in Q3 (SAIFI)?",
      format: (v) => `${v} interruptions`,
      naive: {
        sql: `SELECT SUM(customers_interrupted) / (SELECT SUM(customers_served) FROM ${T.feeders})\nFROM ${T.outages}\nWHERE start_ts >= '2026-07-01' AND start_ts < '2026-10-01'`,
        explanation: "Counts momentary blinks and planned work as interruptions.",
        compute: (t) => indices(t, false).saifi.toFixed(2),
      },
      governed: {
        sql: `SELECT SUM(customers_interrupted) / (\n  SELECT SUM(weight) FROM ${T.servicePoints} WHERE is_active)\nFROM ${T.outages}\nWHERE start_ts >= '2026-07-01' AND start_ts < '2026-10-01'\n  AND cause <> 'PLANNED'\n  AND (unix_timestamp(restore_ts) - unix_timestamp(start_ts)) >= 300\n  AND DATE(start_ts) NOT IN (SELECT event_date FROM ${T.med})`,
        explanation: "Sustained, unplanned interruptions outside major event days.",
        needs: [T.outages, T.med, T.servicePoints],
        compute: (t) => indices(t, true).saifi.toFixed(2),
      },
      steps: [
        { tool: "ontology_search", arguments: { search_query: "SAIFI" }, thought: "Find the definition." },
        { tool: "ontology_search", arguments: { search_query: "momentary" }, thought: "Are momentary interruptions in SAIFI?" },
        { tool: "ontology_search", arguments: { search_query: "planned" }, thought: "Are planned outages in SAIFI?" },
        { tool: "ontology_get_asset_info", arguments: { asset_type: "table", asset_id: T.outages }, thought: "Check the outage columns." },
        { tool: "ontology_submit_feedback", arguments: { user_question: "SAIFI for Q3", search_query: "SAIFI", citations: [], feedback: [], outcome: "answered" }, thought: "Send feedback once." },
      ],
    },
  ],
}
