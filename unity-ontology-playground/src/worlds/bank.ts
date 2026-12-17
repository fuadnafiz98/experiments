// An invented retail bank. Non-performing loans and the AML alert SLA depend on rules that
// risk and compliance own, and compliance data is closed to credit analysts.
import type { Row, World } from "../engine/types.ts"
import { DAY, at, cls, cols, iso, isoTs, page, pageLink, personas, prop, rel, rng, table, url, type Rows } from "./helpers.ts"

const C = "harbor_bank"
const T = {
  borrowers: `${C}.customers.borrowers`,
  loans: `${C}.lending.loans`,
  installments: `${C}.lending.installments`,
  alerts: `${C}.compliance.aml_alerts`,
  products: `${C}.lending.products`,
}
const ASOF = at("2026-11-30")

function build(): Rows {
  const r = rng(41)
  const borrowers: Row[] = Array.from({ length: 150 }, (_, i) => ({ borrower_id: `B${7000 + i}`, segment: r.pick(["RETAIL", "RETAIL", "PRIVATE", "SMALL_BUSINESS"]), is_employee: i % 19 === 0, country: r.pick(["US", "US", "US", "CA", "GB"]), kyc_risk: r.pick(["LOW", "LOW", "MEDIUM", "HIGH"]) }))
  const loans: Row[] = []
  const installments: Row[] = []
  let n = 0
  for (const b of borrowers) {
    const count = r.int(1, 3)
    for (let k = 0; k < count; k++) {
      const product = r.pick(["MORTGAGE", "AUTO", "AUTO", "CARD", "SMB_TERM"])
      const principal = product === "MORTGAGE" ? r.int(15_000_000, 60_000_000) : product === "SMB_TERM" ? r.int(2_000_000, 12_000_000) : r.int(300_000, 4_000_000)
      const origination = at("2025-01-01") + r.int(0, 540) * DAY
      const id = `L${String(++n).padStart(5, "0")}`
      const behaviour = r.pick(["GOOD", "GOOD", "GOOD", "GOOD", "GOOD", "LATE", "STOPPED", "STOPPED"])
      // Behaviour sets when a borrower stopped paying, if they did.
      const stopAt = behaviour === "STOPPED" ? ASOF - r.int(20, 220) * DAY : Infinity
      let unpaid = 0
      const monthly = Math.round(principal / 60)
      for (let m = 1; ; m++) {
        const due = origination + m * 30 * DAY
        if (due > ASOF) break
        const paid = due < stopAt ? (behaviour === "LATE" && r.chance(0.3) ? due + r.int(10, 40) * DAY : due - r.int(0, 3) * DAY) : null
        if (paid === null) unpaid += monthly
        installments.push({ loan_id: id, due_date: iso(due), paid_date: paid === null || paid > ASOF ? null : iso(paid), amount_cents: monthly })
      }
      const firstMissed = installments.find((x) => x.loan_id === id && x.paid_date === null)
      const dpd = firstMissed ? Math.round((ASOF - at(firstMissed.due_date as string)) / DAY) : 0
      // The status column lags: it is set by a monthly batch and only knows CURRENT or DELINQUENT (30+).
      let status = dpd >= 30 ? "DELINQUENT" : "CURRENT"
      if (dpd > 180 && r.chance(0.6)) status = "CHARGED_OFF"
      if (behaviour === "GOOD" && r.chance(0.08)) status = "PAID_OFF"
      loans.push({ loan_id: id, borrower_id: b.borrower_id as string, product, principal_cents: principal, outstanding_cents: status === "PAID_OFF" ? 0 : Math.round(principal * r.pick([0.4, 0.6, 0.8, 0.95])), origination_date: iso(origination), status })
      void unpaid
    }
  }
  const alerts: Row[] = []
  for (let i = 0; i < 140; i++) {
    const created = at("2026-06-15") + r.int(0, 120) * DAY + r.int(0, 86_000) * 1000
    const days = r.pick([3, 8, 14, 21, 27, 33, 45, 60, 90])
    const closed = created + days * DAY
    const rule = r.pick(["STRUCTURING", "RAPID_MOVEMENT", "HIGH_RISK_GEO", "CASH_INTENSIVE", "MODEL_TEST"])
    alerts.push({ alert_id: `A${9000 + i}`, borrower_id: r.pick(borrowers).borrower_id as string, rule_code: rule, created_ts: isoTs(created), closed_ts: closed > ASOF ? null : isoTs(closed), disposition: closed > ASOF ? "OPEN" : r.pick(["FALSE_POSITIVE", "FALSE_POSITIVE", "ESCALATED", "SAR_FILED"]) })
  }
  const products: Row[] = [
    { product: "MORTGAGE", name: "Residential mortgage", secured: true },
    { product: "AUTO", name: "Auto loan", secured: true },
    { product: "CARD", name: "Credit card", secured: false },
    { product: "SMB_TERM", name: "Small business term loan", secured: false },
  ]
  return { [T.borrowers]: borrowers, [T.loans]: loans, [T.installments]: installments, [T.alerts]: alerts, [T.products]: products }
}
const rows = build()

function npl(t: Rows, governed: boolean): string {
  if (!governed) {
    const loans = t[T.loans]
    return ((100 * loans.filter((l) => l.status === "DELINQUENT").length) / loans.length).toFixed(2)
  }
  const oldest = new Map<string, number>()
  for (const i of t[T.installments]) {
    if (i.paid_date !== null) continue
    const due = at(i.due_date as string)
    oldest.set(i.loan_id as string, Math.min(oldest.get(i.loan_id as string) ?? Infinity, due))
  }
  const book = t[T.loans].filter((l) => l.status !== "CHARGED_OFF" && l.status !== "PAID_OFF")
  const total = book.reduce((a, l) => a + (l.outstanding_cents as number), 0)
  const bad = book.filter((l) => {
    const due = oldest.get(l.loan_id as string)
    return due !== undefined && (ASOF - due) / DAY >= 90
  })
  return ((100 * bad.reduce((a, l) => a + (l.outstanding_cents as number), 0)) / total).toFixed(2)
}

const Q3 = [at("2026-07-01"), at("2026-10-01")]
function sla(t: Rows, governed: boolean): number {
  const inQ3 = t[T.alerts].filter((a) => {
    const c = Date.parse(a.created_ts as string)
    return c >= Q3[0] && c < Q3[1]
  })
  if (!governed) return inQ3.filter((a) => a.disposition === "OPEN").length
  return inQ3.filter((a) => {
    if (a.rule_code === "MODEL_TEST") return false
    const created = Date.parse(a.created_ts as string)
    const end = a.closed_ts ? Date.parse(a.closed_ts as string) : ASOF
    return end - created > 30 * DAY
  }).length
}

const policies: Record<string, string> = {
  "credit-risk/non-performing-loans.md": `+++
title = "Non-performing loans"
tables = ["${T.loans}", "${T.installments}"]
synonyms = ["NPL", "NPL ratio", "non-performing"]
updated = 2026-09-01T00:00:00Z
+++

# Non-performing loans

## Definition

A loan is non-performing when its oldest unpaid installment is 90 or more days past due on the reporting date.

## Ratio

The NPL ratio is the outstanding balance of non-performing loans divided by the outstanding balance of the active book. Charged-off and paid-off loans are not in the active book.

## Do not use the status column

\`loans.status\` is set by a monthly batch and only knows CURRENT or DELINQUENT (30 or more days). Compute days past due from installments instead.
`,
  "credit-risk/days-past-due.md": `+++
title = "Days past due"
tables = ["${T.installments}"]
synonyms = ["DPD", "delinquency"]
+++

Days past due is the number of days between the reporting date and the due date of the oldest installment with no \`paid_date\`.
`,
  "credit-risk/employee-loans.md": `+++
title = "Employee loans"
tables = ["${T.borrowers}", "${T.loans}"]
+++

Loans to employees (\`borrowers.is_employee\`) stay in every credit metric. They are excluded only from marketing campaigns.
`,
  "compliance/aml-alert-sla.md": `+++
title = "AML alert SLA"
tables = ["${T.alerts}"]
synonyms = ["alert SLA", "investigation deadline"]
+++

An AML alert must be closed within 30 calendar days of creation. An alert that is still open after 30 days is in breach. Alerts from the MODEL_TEST rule are generated by model validation and are excluded.
`,
  "compliance/sar-filing.md": `+++
title = "SAR filing"
tables = ["${T.alerts}"]
synonyms = ["suspicious activity report"]
+++

A SAR must be filed within 30 days of determining that activity is suspicious, or 60 days when no suspect is identified.
`,
  "joins/loans-to-installments.md": `+++
kind = "JOIN_HINT"
title = "Loans to installments"
tables = ["${T.loans}", "${T.installments}"]
+++

\`installments.loan_id = loans.loan_id\`, ONE_TO_MANY from loans.
`,
  "handbook/data-retention.md": `+++
title = "Data retention"
synonyms = ["retention"]
+++

Customer records are kept for seven years after the relationship ends. Model training extracts are deleted after 18 months.
`,
}

const glossary = `term,definition,synonyms,tables
Outstanding balance,Principal still owed in cents.,balance,${T.loans}
Charge-off,A loan written off as a loss. It leaves the active book.,write-off,${T.loans}
KYC risk,"The know-your-customer risk rating: LOW, MEDIUM or HIGH.",customer risk rating,${T.borrowers}
CECL,Current expected credit loss allowance.,allowance,
Structuring,Splitting cash deposits to stay below reporting thresholds.,smurfing,${T.alerts}
`

const ex = "https://ontology.harbor-bank.example/"

export const bank: World = {
  id: "bank",
  name: "Harbor Bank",
  industry: "Banking",
  summary: "A retail bank. The NPL ratio needs days past due from installments, not the lagging status column, and AML data is closed to credit analysts.",
  catalog: C,
  schemas: [
    { fullName: `${C}.lending`, comment: "Loans, installments and products.", tags: { credit_risk: "" } },
    { fullName: `${C}.customers`, comment: "Borrowers.", tags: { credit_risk: "", kyc: "" } },
    { fullName: `${C}.compliance`, comment: "AML monitoring. Restricted.", tags: { aml: "" } },
  ],
  tables: [
    { fullName: T.borrowers, comment: "One row per borrower.", columns: cols("borrower_id STRING | segment STRING | is_employee BOOLEAN | country STRING | kyc_risk STRING"), tags: {}, rows: rows[T.borrowers] },
    { fullName: T.loans, comment: "One row per loan.", columns: cols("loan_id STRING | borrower_id STRING | product STRING | principal_cents BIGINT | outstanding_cents BIGINT | origination_date DATE | status STRING Monthly batch: CURRENT, DELINQUENT, CHARGED_OFF, PAID_OFF"), tags: {}, rows: rows[T.loans] },
    { fullName: T.installments, comment: "Scheduled installments and when they were paid.", columns: cols("loan_id STRING | due_date DATE | paid_date DATE Null when unpaid | amount_cents BIGINT"), tags: {}, rows: rows[T.installments] },
    { fullName: T.products, comment: "Loan products.", columns: cols("product STRING | name STRING | secured BOOLEAN"), tags: {}, rows: rows[T.products] },
    { fullName: T.alerts, comment: "Transaction monitoring alerts.", columns: cols("alert_id STRING | borrower_id STRING | rule_code STRING | created_ts TIMESTAMP | closed_ts TIMESTAMP | disposition STRING"), tags: {}, rows: rows[T.alerts] },
  ],
  domains: [
    { id: "credit-risk", name: "Credit risk", tagKey: "credit_risk", subtitle: "Delinquency and losses", description: "The lending and customers schemas.", draft: false },
    { id: "aml", name: "Anti-money laundering", tagKey: "aml", subtitle: "Monitoring and SARs", description: "The compliance schema.", draft: false },
    { id: "kyc", name: "Know your customer", tagKey: "kyc", subtitle: "Customer due diligence", description: "The customers schema.", draft: false },
    { id: "climate-risk", name: "Climate risk", tagKey: "climate_risk", subtitle: "Pilot", description: "A draft domain for the climate stress test pilot.", draft: true },
  ],
  pages: [
    cls("borrower", "credit-risk", "Borrower", "A person or business with at least one loan.", T.borrowers, { externalId: `${ex}Borrower` }),
    cls("loan", "credit-risk", "Loan", "A credit agreement with a repayment schedule.", T.loans, { externalId: `${ex}Loan` }),
    cls("installment", "credit-risk", "Installment", "One scheduled repayment of a loan.", T.installments),
    cls("aml-alert", "aml", "AML alert", "A transaction monitoring hit awaiting investigation.", T.alerts),
    prop("outstanding-balance", "credit-risk", "Outstanding balance", "Principal still owed, in cents.", "loan", T.loans, "outstanding_cents", "INTEGER"),
    prop("loan-status", "credit-risk", "Loan status", "Set by a monthly batch. Lags days past due; do not use for NPL.", "loan", T.loans, "status", "STRING"),
    prop("paid-date", "credit-risk", "Paid date", "When the installment was paid; null when unpaid.", "installment", T.installments, "paid_date", "DATE"),
    prop("rule-code", "aml", "Rule code", "The monitoring rule that raised the alert.", "aml-alert", T.alerts, "rule_code", "STRING"),
    rel("borrowed-by", "credit-risk", "borrowed by", "The borrower on the loan.", "loan", "borrower", "MANY_TO_ONE", { externalId: `${ex}borrowedBy` }),
    rel("schedule", "credit-risk", "has installment", "A loan's repayment schedule.", "loan", "installment", "ONE_TO_MANY"),
    rel("raised-on", "aml", "raised on", "The borrower an alert concerns.", "aml-alert", "borrower", "MANY_TO_ONE"),
    page("npl-ratio", "credit-risk", "NPL ratio", "Outstanding balance 90+ days past due over the active book's outstanding balance.", {
      synonyms: ["non-performing loans", "NPL"],
      body: "Days past due come from the oldest unpaid installment, not from loans.status. Charged-off and paid-off loans leave the book. Report as a percentage of balance, not of loan count.",
      links: [table(T.loans), table(T.installments), pageLink("loan-status")],
    }),
    page("aml-sla", "aml", "AML alert SLA", "Alerts must close within 30 calendar days of creation; MODEL_TEST alerts are excluded.", { synonyms: ["alert SLA"], links: [table(T.alerts), url("https://policies.harbor.example/aml/alert-handling")] }),
    page("stress-scenario", "climate-risk", "Flood stress scenario", "Mortgage losses under a 1-in-100-year coastal flood.", { body: "Pilot only. The domain is a draft." }),
    page("early-warning", "credit-risk", "Early warning score", "A 30-day-ahead probability of a missed installment.", { state: "DRAFT", owners: ["analyst"], body: "Draft from the credit analyst. Feature list pending model risk review.", links: [table(T.installments)] }),
  ],
  sources: [
    { id: "policy-library", name: "Policy library", connector: "markdown_folder", baseUrl: "https://policies.harbor.example", files: Object.entries(policies).map(([path, text]) => ({ path, text })) },
    { id: "risk-glossary", name: "Risk glossary", connector: "csv_glossary", baseUrl: "", files: [{ path: "risk-glossary.csv", text: glossary }] },
  ],
  personas: personas({ curatorName: "Credit risk curator", curatorDomain: "credit-risk", analystName: "Credit analyst", analystTables: [T.borrowers, T.loans, T.installments, T.products], analystNote: "Reads lending and customer tables. Has no access to compliance data." }),
  searches: ["NPL", "days past due", "status", "AML SLA", "harbor_bank.compliance.aml_alerts", "employee", "retention"],
  turtle: `# Harbor Bank lending ontology, aligned in spirit with FIBO loan concepts.
@prefix ex:   <https://ontology.harbor-bank.example/> .
@prefix dom:  <https://ontology.harbor-bank.example/domains/> .
@prefix owl:  <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
@prefix uc:   <https://unitycatalog.io/ns/knowledge#> .

<https://catalog.harbor-bank.example/loans> a uc:Table ; uc:fullName "${T.loans}" .
<https://catalog.harbor-bank.example/collateral> a uc:Table ; uc:fullName "${C}.lending.collateral" .

ex:Loan a owl:Class ;
  rdfs:label "Loan" ;
  skos:definition "A credit agreement with a repayment schedule." ;
  dcterms:description "Mortgages, auto loans, cards and small business term loans." ;
  skos:altLabel "credit facility" ;
  skos:inScheme dom:credit-risk ;
  uc:mapsTo <https://catalog.harbor-bank.example/loans> .

ex:SecuredLoan a owl:Class ;
  rdfs:label "Secured loan" ;
  skos:definition "A loan backed by collateral that the bank can repossess." ;
  skos:inScheme dom:credit-risk ;
  rdfs:subClassOf ex:Loan .

ex:Collateral a owl:Class ;
  rdfs:label "Collateral" ;
  skos:definition "An asset pledged against a secured loan." ;
  skos:inScheme dom:credit-risk ;
  uc:mapsTo <https://catalog.harbor-bank.example/collateral> .

ex:securedBy a owl:ObjectProperty ;
  rdfs:label "secured by" ;
  skos:definition "The collateral that backs a secured loan." ;
  rdfs:domain ex:SecuredLoan ;
  rdfs:range ex:Collateral ;
  uc:cardinality uc:MANY_TO_MANY .

ex:loanToValue a owl:DatatypeProperty ;
  rdfs:label "Loan to value" ;
  skos:definition "Outstanding balance divided by the collateral's appraised value." ;
  rdfs:domain ex:SecuredLoan ;
  rdfs:range xsd:decimal .

ex:NonPerforming a skos:Concept ;
  skos:prefLabel "Non-performing" ;
  skos:altLabel "NPL" ;
  skos:definition "A loan whose oldest unpaid installment is 90 or more days past due." ;
  skos:scopeNote "Matches the EBA and Basel definitions for retail exposures. Unlikeliness-to-pay triggers are out of scope." ;
  skos:inScheme dom:credit-risk .
`,
  scenarios: [
    {
      id: "npl",
      question: "What is our NPL ratio as of November 30?",
      format: (v) => `${v}%`,
      naive: {
        sql: `SELECT 100.0 * COUNT_IF(status = 'DELINQUENT') / COUNT(*)\nFROM ${T.loans}`,
        explanation: "Uses the lagging status column (30+ days, not 90+), counts loans instead of balances and keeps charged-off and paid-off loans in the denominator.",
        compute: (t) => npl(t, false),
      },
      governed: {
        sql: `WITH oldest AS (\n  SELECT loan_id, MIN(due_date) AS due\n  FROM ${T.installments} WHERE paid_date IS NULL GROUP BY loan_id),\nbook AS (\n  SELECT l.*, DATEDIFF(DATE '2026-11-30', o.due) AS dpd\n  FROM ${T.loans} l LEFT JOIN oldest o USING (loan_id)\n  WHERE l.status NOT IN ('CHARGED_OFF', 'PAID_OFF'))\nSELECT 100.0 * SUM(CASE WHEN dpd >= 90 THEN outstanding_cents END)\n     / SUM(outstanding_cents)\nFROM book`,
        explanation: "Balance-weighted, from the oldest unpaid installment, over the active book.",
        needs: [T.loans, T.installments],
        compute: (t) => npl(t, true),
      },
      steps: [
        { tool: "ontology_search", arguments: { search_query: "NPL", user_question: "What is our NPL ratio as of November 30?" }, thought: "Find the ratio's definition." },
        { tool: "ontology_get_asset_info", arguments: { asset_type: "knowledge_page", asset_id: "npl-ratio" }, thought: "Read the published page." },
        { tool: "ontology_search", arguments: { search_query: "status" }, thought: "The page warns about loans.status. Find out why." },
        { tool: "ontology_search", arguments: { search_query: "days past due" }, thought: "Find how days past due are computed." },
        { tool: "ontology_get_asset_info", arguments: { asset_type: "table", asset_id: T.installments }, thought: "Check the installments columns." },
        { tool: "ontology_submit_feedback", arguments: { user_question: "NPL ratio as of November 30", search_query: "NPL", citations: [{ id: "npl-ratio", kind: "page", rank: 1 }], feedback: [{ id: "npl-ratio", kind: "page", rating: "positive", reason: "Warned off the status column." }], outcome: "answered" }, thought: "Send feedback once." },
      ],
      draft: {
        title: "Cure period",
        content: "A non-performing loan returns to performing only after three consecutive on-time installments. Until then it stays in the NPL numerator.",
        domain: "credit-risk",
        description: "Three on-time installments before a loan cures.",
        synonyms: ["cure"],
        linked_assets: [{ asset_type: "table", asset_id: T.installments }, { asset_type: "page", asset_id: "npl-ratio" }],
      },
    },
    {
      id: "sla",
      question: "How many AML alerts created in Q3 breached the 30-day SLA?",
      format: (v) => `${v} alerts`,
      naive: {
        sql: `SELECT COUNT(*) FROM ${T.alerts}\nWHERE disposition = 'OPEN'\n  AND created_ts >= '2026-07-01' AND created_ts < '2026-10-01'`,
        explanation: "Counts alerts that are open today, which misses alerts closed late and counts MODEL_TEST alerts.",
        compute: (t) => sla(t, false),
      },
      governed: {
        sql: `SELECT COUNT(*) FROM ${T.alerts}\nWHERE created_ts >= '2026-07-01' AND created_ts < '2026-10-01'\n  AND rule_code <> 'MODEL_TEST'\n  AND COALESCE(closed_ts, TIMESTAMP '2026-11-30') > created_ts + INTERVAL 30 DAYS`,
        explanation: "Closed after 30 days or still open past 30 days, MODEL_TEST excluded.",
        needs: [T.alerts],
        compute: (t) => sla(t, true),
      },
      steps: [
        { tool: "ontology_search", arguments: { search_query: "AML SLA" }, thought: "Find the SLA rule." },
        { tool: "ontology_get_asset_info", arguments: { asset_type: "knowledge_page", asset_id: "aml-sla" }, thought: "Read the page; its table link may be hidden from this caller." },
        { tool: "ontology_get_asset_info", arguments: { asset_type: "table", asset_id: T.alerts }, thought: "Check the alerts table." },
        { tool: "ontology_submit_feedback", arguments: { user_question: "AML SLA breaches in Q3", search_query: "AML SLA", citations: [{ id: "aml-sla", kind: "page", rank: 1 }], feedback: [], outcome: "answered" }, thought: "Send feedback once." },
      ],
    },
  ],
}
