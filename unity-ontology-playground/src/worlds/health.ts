// An invented hospital network. Thirty-day readmission and length of stay depend on rules that
// live in the quality handbook, and the patient table is restricted as PHI.
import type { Row, World } from "../engine/types.ts"
import { DAY, at, cls, cols, isoTs, page, pageLink, personas, prop, rel, rng, table, url, type Rows } from "./helpers.ts"

const C = "meridian_health"
const T = {
  patients: `${C}.clinical.patients`,
  encounters: `${C}.clinical.encounters`,
  diagnoses: `${C}.clinical.diagnoses`,
  claims: `${C}.billing.claims`,
  payers: `${C}.billing.payers`,
}

function build(): Rows {
  const r = rng(11)
  const patients: Row[] = Array.from({ length: 180 }, (_, i) => ({
    patient_id: `MRN${100200 + i}`,
    birth_year: r.int(1932, 2004),
    sex: r.pick(["F", "M"]),
    zip3: r.pick(["021", "024", "019", "030"]),
    is_synthetic: i % 17 === 0,
  }))
  const encounters: Row[] = []
  const diagnoses: Row[] = []
  const claims: Row[] = []
  let n = 0
  for (const p of patients) {
    let t = at("2026-05-01") + r.int(0, 60) * DAY
    const visits = p.is_synthetic ? r.int(5, 9) : r.int(1, 5)
    for (let k = 0; k < visits; k++) {
      const cls = r.pick(["INPATIENT", "INPATIENT", "INPATIENT", "OBSERVATION", "EMERGENCY", "OUTPATIENT"])
      const hours = cls === "INPATIENT" ? r.int(20, 240) : cls === "OBSERVATION" ? r.int(8, 40) : r.int(2, 9)
      const admit = t + r.int(6, 20) * 3_600_000
      const discharge = admit + hours * 3_600_000
      const disposition = cls === "INPATIENT" ? r.pick(["HOME", "HOME", "HOME", "HOME", "SNF", "TRANSFER_ACUTE", "EXPIRED", "AMA"]) : "HOME"
      const id = `E${String(++n).padStart(5, "0")}`
      encounters.push({ encounter_id: id, patient_id: p.patient_id as string, encounter_class: cls, admit_ts: isoTs(admit), discharge_ts: isoTs(discharge), discharge_disposition: disposition, is_planned: cls === "INPATIENT" && r.chance(0.15), facility: r.pick(["Meridian North", "Meridian Bay", "Harbor Clinic"]) })
      diagnoses.push({ encounter_id: id, icd10_code: r.pick(["I50.9", "J44.1", "N39.0", "A41.9", "E11.65", "Z51.11"]), is_principal: true, present_on_admission: r.chance(0.8) })
      const billed = r.int(200_000, 6_500_000)
      claims.push({ claim_id: `CL${n}`, encounter_id: id, payer_id: r.pick(["MCR", "MCD", "BCX", "AET", "SELF"]), billed_cents: billed, allowed_cents: Math.round(billed * r.pick([0.32, 0.41, 0.55, 0.7])), status: r.pick(["PAID", "PAID", "PAID", "DENIED", "PENDING"]) })
      if (disposition === "EXPIRED") break
      // A third of inpatient discharges come back within a month.
      t = discharge + (r.chance(0.33) ? r.int(2, 29) : r.int(31, 80)) * DAY
    }
  }
  const payers: Row[] = [
    { payer_id: "MCR", name: "Medicare", kind: "GOVERNMENT" },
    { payer_id: "MCD", name: "Medicaid", kind: "GOVERNMENT" },
    { payer_id: "BCX", name: "Blue Crest", kind: "COMMERCIAL" },
    { payer_id: "AET", name: "Aetheria Health", kind: "COMMERCIAL" },
    { payer_id: "SELF", name: "Self-pay", kind: "SELF" },
  ]
  return { [T.patients]: patients, [T.encounters]: encounters, [T.diagnoses]: diagnoses, [T.claims]: claims, [T.payers]: payers }
}
const rows = build()

const Q3 = [at("2026-07-01"), at("2026-10-01")]
const ms = (s: unknown) => Date.parse(s as string)

function readmission(t: Rows, governed: boolean): string {
  const synthetic = new Set(t[T.patients].filter((p) => p.is_synthetic).map((p) => p.patient_id))
  const enc = t[T.encounters]
  const byPatient = new Map<string, Row[]>()
  for (const e of enc) {
    const list = byPatient.get(e.patient_id as string) ?? []
    list.push(e)
    byPatient.set(e.patient_id as string, list)
  }
  let index = 0
  let readmitted = 0
  for (const e of enc) {
    const d = ms(e.discharge_ts)
    if (d < Q3[0] || d >= Q3[1]) continue
    if (governed) {
      if (e.encounter_class !== "INPATIENT") continue
      if (synthetic.has(e.patient_id)) continue
      if (["EXPIRED", "TRANSFER_ACUTE", "AMA"].includes(e.discharge_disposition as string)) continue
    }
    index++
    const back = (byPatient.get(e.patient_id as string) ?? []).some((x) => {
      const a = ms(x.admit_ts)
      if (x === e || a <= d || a > d + 30 * DAY) return false
      return governed ? x.encounter_class === "INPATIENT" && !x.is_planned : true
    })
    if (back) readmitted++
  }
  return index ? ((100 * readmitted) / index).toFixed(1) : "0"
}

function los(t: Rows, governed: boolean): string {
  const synthetic = new Set(t[T.patients].filter((p) => p.is_synthetic).map((p) => p.patient_id))
  const stays = t[T.encounters].filter((e) => {
    const d = ms(e.discharge_ts)
    if (d < Q3[0] || d >= Q3[1]) return false
    return governed ? e.encounter_class === "INPATIENT" && !synthetic.has(e.patient_id) : true
  })
  const days = stays.map((e) =>
    governed
      ? Math.max(1, Math.round((at((e.discharge_ts as string).slice(0, 10)) - at((e.admit_ts as string).slice(0, 10))) / DAY))
      : (ms(e.discharge_ts) - ms(e.admit_ts)) / DAY,
  )
  return days.length ? (days.reduce((a, b) => a + b, 0) / days.length).toFixed(2) : "0"
}

const handbook: Record<string, string> = {
  "measures/readmission-30-day.md": `+++
title = "Thirty-day readmission"
tables = ["${T.encounters}", "${T.patients}"]
synonyms = ["readmission rate", "30-day readmit", "bounce-back"]
updated = 2026-10-02T00:00:00Z
+++

# Thirty-day readmission

The share of index admissions followed by an unplanned inpatient admission within 30 days of discharge, at any Meridian facility.

## Index admissions

An index admission is an INPATIENT encounter discharged in the period. Leave out patients who died in hospital (EXPIRED), transfers to another acute hospital (TRANSFER_ACUTE) and discharges against medical advice (AMA).

## What counts as a readmission

Only an INPATIENT admission counts. Observation stays and emergency visits do not, even when the patient stays overnight. The readmission's admit time must fall within 30 days after the index discharge.

## Planned readmissions

A readmission flagged \`is_planned\` (scheduled chemotherapy, staged surgery) is not counted.
`,
  "measures/length-of-stay.md": `+++
title = "Length of stay"
tables = ["${T.encounters}"]
synonyms = ["LOS", "ALOS"]
+++

Length of stay counts midnights: the number of calendar dates between admission and discharge, with a minimum of 1. It is reported for INPATIENT encounters only. Hours divided by 24 overstate short stays and must not be used.
`,
  "rules/synthetic-patients.md": `+++
title = "Synthetic patients"
tables = ["${T.patients}"]
synonyms = ["test patients", "training patients"]
+++

Patients with \`is_synthetic = true\` were created for EHR training. Exclude them from every measure. Their encounters are real rows in the encounters table, so join to patients to filter them.
`,
  "rules/observation-stays.md": `+++
title = "Observation stays"
tables = ["${T.encounters}"]
synonyms = ["obs"]
+++

An OBSERVATION encounter is outpatient status, even if it lasts two nights. It is never an index admission and never a readmission.
`,
  "coding/principal-diagnosis.md": `+++
title = "Principal diagnosis"
tables = ["${T.diagnoses}"]
synonyms = ["primary diagnosis"]
+++

The principal diagnosis is the condition chiefly responsible for the admission, flagged \`is_principal\`. Use it for condition-specific cohorts such as heart failure (I50.*).
`,
  "billing/denials.md": `+++
title = "Claim denials"
tables = ["${T.claims}"]
+++

A DENIED claim can be resubmitted. Denial rate is denied claims over submitted claims, by first submission.
`,
  "billing/payer-mix.md": `+++
title = "Payer mix"
tables = ["${T.claims}", "${T.payers}"]
+++

Payer mix is the share of allowed amount by payer kind: GOVERNMENT, COMMERCIAL or SELF. Amounts are in cents.
`,
  "joins/encounters-to-claims.md": `+++
kind = "JOIN_HINT"
title = "Encounters to claims"
tables = ["${T.encounters}", "${T.claims}"]
+++

\`claims.encounter_id = encounters.encounter_id\`, MANY_TO_ONE. A corrected claim adds a row, so take the latest claim per encounter.
`,
  "handbook/on-call-policy.md": `+++
title = "On-call policy"
synonyms = ["on call", "pager"]
+++

Data platform on-call answers pages within 15 minutes, around the clock. Escalate to the clinical informatics lead after 30 minutes.
`,
}

const glossary = `term,definition,synonyms,tables
AMA,Discharge against medical advice.,against medical advice,${T.encounters}
SNF,Skilled nursing facility. A discharge to a SNF still counts as an index admission.,skilled nursing,${T.encounters}
POA,Present on admission. Conditions not present on admission may be hospital-acquired.,present on admission,${T.diagnoses}
DRG,Diagnosis related group used for inpatient payment.,,${T.claims}
Allowed amount,"What the payer agreed to pay, in cents.",allowed,${T.claims}
HCAHPS,The national patient experience survey.,patient survey,
`

const ex = "https://ontology.meridian-health.example/"

export const health: World = {
  id: "health",
  name: "Meridian Health",
  industry: "Healthcare",
  summary: "A hospital network. Readmission and length of stay hinge on encounter classes, dispositions and synthetic patients, and the patient table is PHI.",
  catalog: C,
  schemas: [
    { fullName: `${C}.clinical`, comment: "Patients, encounters and diagnoses.", tags: { clinical: "" } },
    { fullName: `${C}.billing`, comment: "Claims and payers.", tags: { revenue_cycle: "" } },
  ],
  tables: [
    { fullName: T.patients, comment: "Protected health information. One row per patient.", columns: cols("patient_id STRING Medical record number | birth_year INT | sex STRING | zip3 STRING | is_synthetic BOOLEAN EHR training patient"), tags: { phi: "restricted" }, rows: rows[T.patients] },
    { fullName: T.encounters, comment: "One row per hospital encounter.", columns: cols("encounter_id STRING | patient_id STRING | encounter_class STRING INPATIENT, OBSERVATION, EMERGENCY or OUTPATIENT | admit_ts TIMESTAMP | discharge_ts TIMESTAMP | discharge_disposition STRING | is_planned BOOLEAN | facility STRING"), tags: { quality: "" }, rows: rows[T.encounters] },
    { fullName: T.diagnoses, comment: "Coded diagnoses per encounter.", columns: cols("encounter_id STRING | icd10_code STRING | is_principal BOOLEAN | present_on_admission BOOLEAN"), tags: { quality: "" }, rows: rows[T.diagnoses] },
    { fullName: T.claims, comment: "Claims sent to payers.", columns: cols("claim_id STRING | encounter_id STRING | payer_id STRING | billed_cents BIGINT | allowed_cents BIGINT | status STRING"), tags: {}, rows: rows[T.claims] },
    { fullName: T.payers, comment: "Insurance payers.", columns: cols("payer_id STRING | name STRING | kind STRING"), tags: {}, rows: rows[T.payers] },
  ],
  domains: [
    { id: "quality", name: "Quality", tagKey: "quality", subtitle: "Outcome measures", description: "Readmission, length of stay and coding rules.", draft: false },
    { id: "clinical", name: "Clinical", tagKey: "clinical", subtitle: "The clinical model", description: "Every table in the clinical schema.", draft: false },
    { id: "revenue-cycle", name: "Revenue cycle", tagKey: "revenue_cycle", subtitle: "Claims and payers", description: "Every table in the billing schema.", draft: false },
  ],
  pages: [
    cls("patient", "clinical", "Patient", "A person who receives care at a Meridian facility.", T.patients, { externalId: `${ex}Patient` }),
    cls("encounter", "clinical", "Encounter", "One visit: an inpatient stay, observation stay, emergency or outpatient visit.", T.encounters, { externalId: `${ex}Encounter` }),
    cls("diagnosis", "clinical", "Diagnosis", "An ICD-10 coded condition recorded on an encounter.", T.diagnoses),
    cls("claim", "revenue-cycle", "Claim", "A bill sent to a payer for one encounter.", T.claims),
    prop("encounter-class", "clinical", "Encounter class", "INPATIENT, OBSERVATION, EMERGENCY or OUTPATIENT.", "encounter", T.encounters, "encounter_class", "STRING", { externalId: `${ex}encounterClass` }),
    prop("discharge-disposition", "clinical", "Discharge disposition", "Where the patient went: HOME, SNF, TRANSFER_ACUTE, EXPIRED or AMA.", "encounter", T.encounters, "discharge_disposition", "STRING"),
    prop("planned-admission", "clinical", "Planned admission", "Whether the admission was scheduled in advance.", "encounter", T.encounters, "is_planned", "BOOLEAN"),
    prop("synthetic-patient", "clinical", "Synthetic patient", "Whether the patient was created for EHR training.", "patient", T.patients, "is_synthetic", "BOOLEAN"),
    prop("allowed-amount", "revenue-cycle", "Allowed amount", "What the payer agreed to pay, in cents.", "claim", T.claims, "allowed_cents", "INTEGER"),
    rel("for-patient", "clinical", "for patient", "The patient the encounter belongs to.", "encounter", "patient", "MANY_TO_ONE", { externalId: `${ex}forPatient` }),
    rel("recorded-on", "clinical", "recorded on", "The encounter a diagnosis was coded on.", "diagnosis", "encounter", "MANY_TO_ONE"),
    rel("bills", "revenue-cycle", "bills", "The encounter a claim bills for.", "claim", "encounter", "MANY_TO_ONE"),
    page("readmission", "quality", "Thirty-day readmission", "Unplanned inpatient admissions within 30 days of an eligible inpatient discharge.", {
      synonyms: ["readmission rate", "bounce-back"],
      body: "Index: INPATIENT discharges in the period, excluding EXPIRED, TRANSFER_ACUTE and AMA dispositions and synthetic patients.\n\nNumerator: index stays followed by an INPATIENT admission that is not planned, admitted within 30 days after discharge. Observation and emergency visits never count.",
      links: [table(T.encounters), table(T.patients), pageLink("synthetic-patient"), url("https://quality.meridian.example/measures/readmission")],
    }),
    page("length-of-stay", "quality", "Length of stay", "Midnights between admission and discharge, minimum 1, inpatient only.", { synonyms: ["LOS"], links: [table(T.encounters)] }),
    page("sepsis-bundle", "quality", "Sepsis bundle compliance", "The share of sepsis cases with lactate, cultures and antibiotics within three hours.", { state: "DRAFT", owners: ["analyst"], body: "Drafted by the quality analyst from the SEP-1 spec. Time zero rules still need review.", links: [table(T.diagnoses)] }),
  ],
  sources: [
    { id: "quality-handbook", name: "Quality handbook", connector: "markdown_folder", baseUrl: "https://quality.meridian.example", files: Object.entries(handbook).map(([path, text]) => ({ path, text })) },
    { id: "clinical-glossary", name: "Clinical glossary", connector: "csv_glossary", baseUrl: "", files: [{ path: "clinical-glossary.csv", text: glossary }] },
  ],
  personas: personas({ curatorName: "Quality curator", curatorDomain: "quality", analystName: "Quality analyst", analystTables: [T.encounters, T.diagnoses, T.claims, T.payers], analystNote: "Can read encounters, diagnoses and claims. Has no PHI grant, so cannot read the patients table." }),
  searches: ["readmission", "observation", "synthetic", "LOS", "planned readmissions", "meridian_health.clinical.patients", "on call"],
  turtle: `# Meridian Health clinical ontology, an extension the informatics team maintains.
# It shows what an import keeps, maps and drops.
@prefix ex:   <https://ontology.meridian-health.example/> .
@prefix dom:  <https://ontology.meridian-health.example/domains/> .
@prefix cat:  <https://catalog.meridian-health.example/tables/> .
@prefix owl:  <http://www.w3.org/2002/07/owl#> .
@prefix rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix sh:   <http://www.w3.org/ns/shacl#> .
@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
@prefix uc:   <https://unitycatalog.io/ns/knowledge#> .

# Not followed: the report lists owl:imports as unsupported.
<https://ontology.meridian-health.example/> a owl:Ontology ;
  owl:imports <http://purl.obolibrary.org/obo/ogms.owl> .

cat:encounters a uc:Table ; uc:fullName "${T.encounters}" .
cat:patients a uc:Table ; uc:fullName "${T.patients}" .
cat:lab_results a uc:Table ; uc:fullName "${C}.clinical.lab_results" .

ex:Encounter a owl:Class ;
  rdfs:label "Encounter" ;
  skos:definition "One visit: an inpatient stay, observation stay, emergency or outpatient visit." ;
  skos:altLabel "Visit" ;
  skos:inScheme dom:clinical ;
  uc:mapsTo cat:encounters .

ex:InpatientStay a owl:Class ;
  rdfs:label "Inpatient stay" ;
  skos:definition "An encounter with inpatient status, admitted by order of a physician." ;
  dcterms:description "Observation stays are not inpatient stays, however long they last." ;
  skos:inScheme dom:clinical ;
  rdfs:subClassOf ex:Encounter .

ex:Readmission a owl:Class ;
  rdfs:label "Readmission" ;
  skos:definition "An unplanned inpatient stay that starts within 30 days of an eligible discharge." ;
  skos:inScheme dom:quality ;
  rdfs:subClassOf ex:InpatientStay .

# Dropped: a class needs a description.
ex:LabResult a owl:Class ;
  rdfs:label "Lab result" ;
  skos:inScheme dom:clinical ;
  uc:mapsTo cat:lab_results .

ex:encounterClass a owl:DatatypeProperty ;
  rdfs:label "Encounter class" ;
  skos:definition "INPATIENT, OBSERVATION, EMERGENCY or OUTPATIENT." ;
  rdfs:domain ex:Encounter ;
  rdfs:range xsd:string ;
  uc:mapsTo cat:encounters ;
  uc:mapsToColumn "encounter_class" .

# The column does not exist, so the report flags the mapping.
ex:acuityScore a owl:DatatypeProperty ;
  rdfs:label "Acuity score" ;
  skos:definition "The triage acuity, 1 (most urgent) to 5." ;
  rdfs:domain ex:Encounter ;
  rdfs:range xsd:integer ;
  uc:mapsTo cat:encounters ;
  uc:mapsToColumn "acuity" .

ex:readmissionOf a owl:ObjectProperty ;
  rdfs:label "readmission of" ;
  skos:definition "The index stay a readmission follows." ;
  rdfs:domain ex:Readmission ;
  rdfs:range ex:InpatientStay ;
  sh:maxCount 1 ;
  rdfs:comment "Only the most recent eligible discharge is the index." .

ex:transferredTo a owl:ObjectProperty, owl:FunctionalProperty, owl:InverseFunctionalProperty ;
  rdfs:label "transferred to" ;
  skos:definition "The encounter at the receiving hospital after an acute transfer." ;
  rdfs:domain ex:InpatientStay ;
  rdfs:range ex:InpatientStay ;
  owl:propertyChainAxiom ex:dischargedTo .

# A SKOS concept without a scheme lands in the domain chosen for the import.
ex:BounceBack a skos:Concept ;
  skos:prefLabel "Bounce-back" ;
  skos:altLabel "return visit" ;
  skos:definition "An emergency visit within 72 hours of discharge. Tracked by the ED, not a readmission." .
`,
  scenarios: [
    {
      id: "readmission",
      question: "What was our 30-day readmission rate for Q3?",
      format: (v) => `${v}%`,
      naive: {
        sql: `SELECT AVG(CASE WHEN EXISTS (\n  SELECT 1 FROM ${T.encounters} n\n  WHERE n.patient_id = e.patient_id\n    AND n.admit_ts > e.discharge_ts\n    AND n.admit_ts <= e.discharge_ts + INTERVAL 30 DAYS) THEN 100.0 ELSE 0 END)\nFROM ${T.encounters} e\nWHERE e.discharge_ts >= '2026-07-01' AND e.discharge_ts < '2026-10-01'`,
        explanation: "Treats every encounter as an index and every return visit, observation and ED included, as a readmission. Keeps deaths, transfers and synthetic patients.",
        compute: (t) => readmission(t, false),
      },
      governed: {
        sql: `WITH idx AS (\n  SELECT e.* FROM ${T.encounters} e\n  JOIN ${T.patients} p USING (patient_id)\n  WHERE e.encounter_class = 'INPATIENT' AND NOT p.is_synthetic\n    AND e.discharge_disposition NOT IN ('EXPIRED','TRANSFER_ACUTE','AMA')\n    AND e.discharge_ts >= '2026-07-01' AND e.discharge_ts < '2026-10-01')\nSELECT AVG(CASE WHEN EXISTS (\n  SELECT 1 FROM ${T.encounters} n\n  WHERE n.patient_id = idx.patient_id AND n.encounter_class = 'INPATIENT'\n    AND NOT n.is_planned AND n.admit_ts > idx.discharge_ts\n    AND n.admit_ts <= idx.discharge_ts + INTERVAL 30 DAYS) THEN 100.0 ELSE 0 END)\nFROM idx`,
        explanation: "Eligible inpatient discharges only, unplanned inpatient returns only, synthetic patients removed.",
        needs: [T.encounters, T.patients],
        compute: (t) => readmission(t, true),
      },
      steps: [
        { tool: "ontology_search", arguments: { search_query: "readmission", user_question: "What was our 30-day readmission rate for Q3?" }, thought: "Find the measure definition." },
        { tool: "ontology_get_asset_info", arguments: { asset_type: "knowledge_page", asset_id: "readmission" }, thought: "Read the published page in full." },
        { tool: "ontology_search", arguments: { search_query: "observation" }, thought: "Do observation stays count as readmissions?" },
        { tool: "ontology_search", arguments: { search_query: "synthetic" }, thought: "The page links a synthetic-patient property. Find the rule." },
        { tool: "ontology_get_asset_info", arguments: { asset_type: "table", asset_id: T.patients }, thought: "The filter is on the patients table. Check the caller can read it." },
        { tool: "ontology_submit_feedback", arguments: { user_question: "What was our 30-day readmission rate for Q3?", search_query: "readmission", citations: [{ id: "readmission", kind: "page", rank: 1, category: "BUSINESS_CONCEPT" }], feedback: [{ id: "readmission", kind: "page", rating: "positive", reason: "Listed the exclusions." }], outcome: "answered" }, thought: "Send feedback once." },
      ],
      draft: {
        title: "Heart failure readmission cohort",
        content: "For the heart failure program, restrict index stays to a principal diagnosis in I50.*. All other readmission rules apply unchanged.",
        domain: "quality",
        description: "Index stays with a principal I50.* diagnosis.",
        synonyms: ["HF readmission"],
        linked_assets: [{ asset_type: "table", asset_id: T.diagnoses }, { asset_type: "page", asset_id: "readmission" }],
      },
    },
    {
      id: "los",
      question: "What was the average length of stay in Q3?",
      format: (v) => `${v} days`,
      naive: {
        sql: `SELECT AVG((unix_timestamp(discharge_ts) - unix_timestamp(admit_ts)) / 86400.0)\nFROM ${T.encounters}\nWHERE discharge_ts >= '2026-07-01' AND discharge_ts < '2026-10-01'`,
        explanation: "Averages hours over 24 across every encounter class, so short ED visits pull the figure down.",
        compute: (t) => los(t, false),
      },
      governed: {
        sql: `SELECT AVG(GREATEST(1, DATEDIFF(DATE(e.discharge_ts), DATE(e.admit_ts))))\nFROM ${T.encounters} e JOIN ${T.patients} p USING (patient_id)\nWHERE e.encounter_class = 'INPATIENT' AND NOT p.is_synthetic\n  AND e.discharge_ts >= '2026-07-01' AND e.discharge_ts < '2026-10-01'`,
        explanation: "Counts midnights, minimum 1, for inpatient stays of real patients.",
        needs: [T.encounters, T.patients],
        compute: (t) => los(t, true),
      },
      steps: [
        { tool: "ontology_search", arguments: { search_query: "LOS" }, thought: "Search the abbreviation; synonyms rank like titles." },
        { tool: "ontology_get_asset_info", arguments: { asset_type: "knowledge_page", asset_id: "length-of-stay" }, thought: "Read the governed page." },
        { tool: "ontology_search", arguments: { search_query: "length stay midnights" }, thought: "Every term must match; this finds the handbook snippet with the counting rule." },
        { tool: "ontology_list_domains", arguments: {}, thought: "See which domains exist to file a follow-up." },
        { tool: "ontology_submit_feedback", arguments: { user_question: "What was the average length of stay in Q3?", search_query: "LOS", citations: [{ id: "length-of-stay", kind: "page", rank: 1 }], feedback: [{ id: "length-of-stay", kind: "page", rating: "positive", reason: "Gave the midnight rule." }], outcome: "answered" }, thought: "Send feedback once." },
      ],
    },
  ],
}
