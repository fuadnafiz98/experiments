// Retail, after the upstream knowledge demo's acme_enterprise showcase. The Turtle file is the
// upstream examples/knowledge-demo/ontology/acme-enterprise.ttl (Apache 2.0), unchanged in substance.
import type { Row, World } from "../engine/types.ts"
import { DAY, at, cls, cols, isoTs, page, pageLink, personas, prop, rel, rng, table, url, type Rows } from "./helpers.ts"

const C = "acme_enterprise"
const T = {
  customers: `${C}.sales.customers`,
  orders: `${C}.sales.orders`,
  refunds: `${C}.sales.refunds`,
  products: `${C}.supply_chain.products`,
  suppliers: `${C}.supply_chain.suppliers`,
  shipments: `${C}.supply_chain.shipments`,
  warehouses: `${C}.supply_chain.warehouses`,
}
const NOW = at("2026-12-01")

function build(): Rows {
  const r = rng(7)
  const customers: Row[] = []
  for (let i = 1; i <= 260; i++) {
    const test = i % 13 === 0
    customers.push({
      customer_id: `C${String(i).padStart(4, "0")}`,
      name: test ? `QA Load Test ${i}` : `Customer ${i}`,
      segment: test ? "SMB" : r.pick(["ENTERPRISE", "MIDMARKET", "SMB", "SMB", "CONSUMER", "CONSUMER"]),
      channel: r.pick(["WEB", "WEB", "PHONE", "PARTNER"]),
      is_test: test,
      signup_date: isoTs(at("2025-01-01") + r.int(0, 500) * DAY).slice(0, 10),
    })
  }
  const orders: Row[] = []
  const refunds: Row[] = []
  let n = 0
  for (const c of customers) {
    // Each customer's activity stops at some point, so churn has something to find.
    const lastActive = NOW - r.int(0, 150) * DAY
    const count = c.is_test ? r.int(10, 22) : r.int(3, 14)
    for (let k = 0; k < count; k++) {
      const ts = lastActive - r.int(0, 110) * DAY - r.int(0, 86_000) * 1000
      if (ts < at("2026-04-01")) continue
      const status = c.is_test ? r.pick(["COMPLETED", "CANCELLED"]) : r.pick(["COMPLETED", "COMPLETED", "COMPLETED", "COMPLETED", "COMPLETED", "COMPLETED", "CANCELLED", "PENDING"])
      const total = c.segment === "ENTERPRISE" ? r.int(40_000, 900_000) : r.int(1_500, 60_000)
      const id = `O${String(++n).padStart(5, "0")}`
      orders.push({ order_id: id, customer_id: c.customer_id as string, order_ts: isoTs(ts), status, channel: c.channel as string, order_total_cents: total, currency: "USD" })
      if (status === "COMPLETED" && r.chance(0.09)) refunds.push({ refund_id: `R${String(refunds.length + 1).padStart(4, "0")}`, order_id: id, amount_cents: Math.round(total * r.pick([0.25, 0.5, 1])), refund_ts: isoTs(ts + r.int(2, 20) * DAY) })
    }
  }
  orders.sort((a, b) => String(a.order_ts).localeCompare(String(b.order_ts)))
  const suppliers: Row[] = ["Nordlicht Components", "Baywater Plastics", "Kestrel Textiles", "Okapi Electronics", "Larchmont Paper"].map((name, i) => ({ supplier_id: `S${i + 1}`, name, country: r.pick(["DE", "US", "VN", "MX", "PL"]), risk_tier: "ABCDB"[i] }))
  const products: Row[] = Array.from({ length: 24 }, (_, i) => ({ product_id: `P${i + 1}`, sku: `SKU-${1000 + i}`, name: `${r.pick(["Desk", "Lamp", "Shelf", "Chair", "Cable", "Monitor arm"])} ${i + 1}`, list_price_cents: r.int(900, 49_900), supplier_id: `S${(i % 5) + 1}` }))
  const warehouses: Row[] = ["Reno", "Memphis", "Allentown"].map((city, i) => ({ warehouse_id: `W${i + 1}`, city, capacity_units: r.int(20_000, 80_000) }))
  const shipments: Row[] = orders.slice(-120).filter((o) => o.status === "COMPLETED").map((o, i) => ({ shipment_id: `SH${i + 1}`, order_id: o.order_id as string, warehouse_id: r.pick(warehouses).warehouse_id as string, dispatched_at: o.order_ts as string, carrier: r.pick(["UPS", "FedEx", "USPS"]) }))
  return { [T.customers]: customers, [T.orders]: orders, [T.refunds]: refunds, [T.products]: products, [T.suppliers]: suppliers, [T.warehouses]: warehouses, [T.shipments]: shipments }
}

const rows = build()

/** Latest non-cancelled order per customer. */
function lastOrders(t: Rows) {
  const last = new Map<string, number>()
  for (const o of t[T.orders]) {
    if (o.status === "CANCELLED") continue
    const ts = Date.parse(o.order_ts as string)
    last.set(o.customer_id as string, Math.max(last.get(o.customer_id as string) ?? 0, ts))
  }
  return last
}

const NOV = [at("2026-11-01"), at("2026-12-01")]
const inNov = (ts: string) => {
  const t = Date.parse(ts)
  return t >= NOV[0] && t < NOV[1]
}

const wiki = {
  "metrics/net-revenue.md": `+++
kind = "METRIC_DEFINITION"
headline = "Net revenue"
tables = ["${T.orders}", "${T.refunds}", "${T.customers}"]
synonyms = ["revenue", "net sales"]
updated = 2026-11-30T00:00:00Z

[sql]
alias = "net_revenue"
expression = """
WITH period_orders AS (
  SELECT o.order_id, o.order_total_cents
  FROM ${T.orders} o
  JOIN ${T.customers} c ON c.customer_id = o.customer_id
  WHERE o.status = 'COMPLETED' AND NOT c.is_test
    AND o.order_ts >= :start AND o.order_ts < :end
)
SELECT (SUM(order_total_cents)
  - (SELECT COALESCE(SUM(r.amount_cents), 0) FROM ${T.refunds} r
     WHERE r.order_id IN (SELECT order_id FROM period_orders))) / 100.0
FROM period_orders
"""
+++

Net revenue for a period is the sum of \`order_total_cents\` over \`COMPLETED\` orders placed in the period by non-test customers, minus all refunds on those orders, divided by 100 (USD). Periods are half-open: \`order_ts >= start AND order_ts < end\`.

Use this definition for every revenue question. Gross bookings and refund rate are built from the same orders.
`,
  "metrics/gross-bookings.md": `+++
headline = "Gross bookings"
tables = ["${T.orders}"]
synonyms = ["bookings", "GMV"]
+++

Gross bookings is the sum of \`order_total_cents\` over every order that is not \`CANCELLED\`, divided by 100. Refunds are not subtracted and test accounts are excluded.
`,
  "metrics/refund-rate.md": `+++
headline = "Refund rate"
tables = ["${T.orders}", "${T.refunds}"]
+++

Refund rate is refunded cents divided by completed-order cents for orders placed in the period. A refund belongs to the period of its order, not the period of the refund.
`,
  "metrics/average-order-value.md": `+++
headline = "Average order value"
tables = ["${T.orders}", "${T.customers}"]
synonyms = ["AOV"]
+++

Average order value is net revenue divided by the number of completed, non-test orders in the period.
`,
  "glossary/active-customer.md": `+++
headline = "Active customer"
tables = ["${T.customers}", "${T.orders}"]
synonyms = ["active account"]
+++

A customer is active when they placed a non-cancelled order in the trailing ninety days. The opposite of active is churned.
`,
  "glossary/sales-channel.md": `+++
headline = "Sales channel"
tables = ["${T.orders}"]
+++

# Sales channel

Every order carries the channel it came through.

## WEB

The web store, including the mobile app.

## PHONE

Orders taken by the phone desk. These are entered by staff on the customer's behalf.

## PARTNER

Orders placed through reseller partners. Partner customers are churned after 180 days, not 90, because partners reorder quarterly.
`,
  "glossary/fiscal-calendar.md": `+++
headline = "Fiscal calendar"
synonyms = ["fiscal year", "FY"]
+++

The fiscal year starts on February 1. FY2027 runs from 2026-02-01 to 2027-01-31. Fiscal quarters are three calendar months each.
`,
  "rules/test-accounts.md": `+++
headline = "Test accounts"
tables = ["${T.customers}"]
synonyms = ["QA accounts", "internal accounts"]
+++

Accounts with \`is_test = true\` exist only for load and QA testing. Exclude them from every customer count and every revenue figure. They place many cancelled orders, so leaving them in inflates both.
`,
  "rules/cancelled-orders.md": `+++
headline = "Cancelled orders"
tables = ["${T.orders}"]
+++

An order with status \`CANCELLED\` was never fulfilled. It does not count as customer activity and never counts toward revenue or bookings.
`,
  "data-quality/amounts-in-cents.md": `+++
headline = "Amounts in cents"
tables = ["${T.orders}", "${T.refunds}"]
synonyms = ["minor units"]
+++

Every amount column in the sales schema holds integer cents. Divide by 100 to report dollars.
`,
  "joins/orders-to-customers.md": `+++
kind = "JOIN_HINT"
headline = "Orders to customers"
tables = ["${T.orders}", "${T.customers}"]

[join]
left = "${T.orders}"
right = "${T.customers}"
cardinality = "MANY_TO_ONE"
+++

\`orders.customer_id = customers.customer_id\`, \`MANY_TO_ONE\`. Many orders belong to one customer, so join the customer table only when a question needs its columns.
`,
  "joins/refunds-to-orders.md": `+++
kind = "JOIN_HINT"
headline = "Refunds to orders"
tables = ["${T.refunds}", "${T.orders}"]
+++

\`refunds.order_id = orders.order_id\`. An order can have several partial refunds, so sum refunds before joining.
`,
  "handbook/travel-policy.md": `+++
headline = "Travel policy"
synonyms = ["expenses", "travel"]
+++

Book economy for flights under six hours. Hotels up to 220 USD a night in tier-one cities. Submit receipts within 30 days. This page links no table, so every signed-in reader can find it.
`,
}

const glossary = `term,definition,synonyms,tables
Warehouse dispatch,The moment a shipment leaves a warehouse. Measured by dispatched_at.,dispatch;shipment dispatch,${T.shipments}
Supplier risk,The supplier's risk tier from A (lowest) to D. Tier D needs a second source.,risk tier,${T.suppliers}
List price,The catalog price before discounts in cents.,MSRP,${T.products}
Order line,One product on an order. The demo catalog stores totals only.,line item,${T.orders}
Reorder point,The stock level that triggers a purchase order.,,
Partner channel,Sales through reseller partners.,reseller,${T.orders}
`

const ex = "https://ontology.acme-enterprise.example/"

export const acme: World = {
  id: "acme",
  name: "Acme retail",
  industry: "Retail",
  summary: "The upstream demo's retailer: customers, orders, refunds and a supply chain. Churn and net revenue are where agents disagree.",
  catalog: C,
  schemas: [
    { fullName: `${C}.sales`, comment: "Customers, orders and refunds.", tags: { finance: "" } },
    { fullName: `${C}.supply_chain`, comment: "Products, suppliers, warehouses and shipments.", tags: { supply_chain: "" } },
  ],
  tables: [
    { fullName: T.customers, comment: "One row per customer account.", columns: cols("customer_id STRING | name STRING | segment STRING Revenue band | channel STRING | is_test BOOLEAN Internal QA account | signup_date DATE"), tags: { marketing: "", customers: "" }, rows: rows[T.customers] },
    { fullName: T.orders, comment: "One row per order.", columns: cols("order_id STRING | customer_id STRING | order_ts TIMESTAMP | status STRING COMPLETED, CANCELLED or PENDING | channel STRING | order_total_cents BIGINT Minor units | currency STRING"), tags: { customers: "" }, rows: rows[T.orders] },
    { fullName: T.refunds, comment: "Refunds against orders. Restricted to finance.", columns: cols("refund_id STRING | order_id STRING | amount_cents BIGINT | refund_ts TIMESTAMP"), tags: {}, rows: rows[T.refunds] },
    { fullName: T.products, comment: "The product catalog.", columns: cols("product_id STRING | sku STRING | name STRING | list_price_cents BIGINT | supplier_id STRING"), tags: {}, rows: rows[T.products] },
    { fullName: T.suppliers, comment: "Suppliers and their risk tier.", columns: cols("supplier_id STRING | name STRING | country STRING | risk_tier STRING"), tags: {}, rows: rows[T.suppliers] },
    { fullName: T.warehouses, comment: "Fulfilment centres.", columns: cols("warehouse_id STRING | city STRING | capacity_units INT"), tags: {}, rows: rows[T.warehouses] },
    { fullName: T.shipments, comment: "Shipments leaving a warehouse.", columns: cols("shipment_id STRING | order_id STRING | warehouse_id STRING | dispatched_at TIMESTAMP | carrier STRING"), tags: {}, rows: rows[T.shipments] },
  ],
  domains: [
    { id: "finance", name: "Finance", tagKey: "finance", subtitle: "Revenue, bookings and refunds", description: "Every table in the sales schema, through the finance tag on the schema.", draft: false },
    { id: "marketing", name: "Marketing", tagKey: "marketing", subtitle: "Segments and campaigns", description: "Only the customers table carries the marketing tag, so it is in finance and marketing.", draft: false },
    { id: "customers", name: "Customers", tagKey: "customers", subtitle: "The customer model", description: "Classes, properties and relationships for customers and orders, and the churn rule.", draft: false },
    { id: "supply-chain", name: "Supply chain", tagKey: "supply_chain", subtitle: "Warehouses and shipments", description: "Fulfilment, through the supply_chain tag on the schema.", draft: false },
    { id: "pricing-lab", name: "Pricing lab", tagKey: "pricing_lab", subtitle: "Unreleased", description: "A draft domain. Only metastore admins can see it.", draft: true },
  ],
  pages: [
    cls("customer", "customers", "Customer", "A person or company that buys goods through any channel.", T.customers, { synonyms: ["Client", "Account"], externalId: `${ex}Customer`, body: "Customers span the web store, the phone desk and the partner channel. A lead becomes a customer once its first order is placed." }),
    cls("order", "customers", "Order", "A customer's request to buy goods in one session.", T.orders, { externalId: `${ex}Order`, body: "An order carries its channel, currency and totals in minor units." }),
    prop("test-account", "customers", "Test account", "Whether the account exists only for internal testing.", "customer", T.customers, "is_test", "BOOLEAN", { externalId: `${ex}testAccount` }),
    prop("order-total", "customers", "Order total", "The order's total in minor currency units.", "order", T.orders, "order_total_cents", "INTEGER", { externalId: `${ex}orderTotal` }),
    prop("order-status", "customers", "Order status", "COMPLETED, CANCELLED or PENDING. Only COMPLETED orders count toward revenue.", "order", T.orders, "status", "STRING"),
    prop("sales-channel", "customers", "Sales channel", "WEB, PHONE or PARTNER.", "customer", T.customers, "channel", "STRING"),
    rel("placed-by", "customers", "placed by", "The customer who placed the order.", "order", "customer", "MANY_TO_ONE", { externalId: `${ex}placedBy` }),
    page("churn", "customers", "Churn", "Customers who placed no order in the trailing ninety days.", {
      synonyms: ["attrition"],
      externalId: `${ex}Churn`,
      body: "Measured on the first of each month against the last order date; test accounts are excluded. Cancelled orders are not activity.\n\nA customer churned in a month when they were active on the first of that month and not active on the first of the next.",
      links: [table(T.customers), table(T.orders), pageLink("test-account")],
    }),
    page("net-revenue", "finance", "Net revenue", "Completed, non-test order totals minus refunds on those orders, in dollars.", {
      synonyms: ["revenue", "net sales"],
      body: "Sum `order_total_cents` over COMPLETED orders placed in the period by customers that are not test accounts. Subtract every refund on those orders, whenever it was issued. Divide by 100.\n\nThis page supersedes the wiki snippet when they disagree.",
      links: [table(T.orders), table(T.refunds), table(T.customers), url("https://wiki.acme.example/metrics/net-revenue")],
    }),
    page("gross-margin", "finance", "Gross margin", "Net revenue minus landed cost, as a share of net revenue.", { state: "DRAFT", owners: ["analyst"], body: "Draft from the analyst: landed cost is not in the catalog yet. Needs a curator before agents rely on it.", links: [table(T.orders)] }),
    page("campaign-attribution", "marketing", "Campaign attribution", "Last-touch attribution over a 7-day click window.", { body: "Marketing credits the last campaign a customer clicked in the seven days before an order. View-through is not counted. There is no attribution table in the catalog; the rule lives here." }),
    cls("shipment", "supply-chain", "Shipment", "Goods leaving a warehouse for one order.", T.shipments),
    cls("warehouse", "supply-chain", "Warehouse", "A fulfilment centre that holds stock.", T.warehouses),
    rel("ships-from", "supply-chain", "ships from", "The warehouse a shipment leaves from.", "shipment", "warehouse", "MANY_TO_ONE"),
    rel("fulfils", "supply-chain", "fulfils", "The order a shipment fulfils.", "shipment", "order", "MANY_TO_ONE"),
    prop("dispatched-at", "supply-chain", "Dispatched at", "When the shipment left the warehouse.", "shipment", T.shipments, "dispatched_at", "TIMESTAMP"),
    page("dynamic-pricing", "pricing-lab", "Dynamic pricing pilot", "Prices adjust daily within 8% of list price.", { body: "Unreleased. The domain is a draft, so only admins see this." }),
  ],
  sources: [
    { id: "acme-wiki", name: "Acme wiki", connector: "markdown_folder", baseUrl: "https://wiki.acme.example", files: Object.entries(wiki).map(([path, text]) => ({ path, text })) },
    { id: "acme-glossary", name: "Operations glossary", connector: "csv_glossary", baseUrl: "", files: [{ path: "glossary.csv", text: glossary }] },
  ],
  personas: personas({ curatorName: "Customer data curator", curatorDomain: "customers", analystName: "Sales analyst", analystTables: [T.customers, T.orders, T.products], analystNote: "Can read customers, orders and products, but not refunds or supplier data." }),
  searches: ["net revenue", "churn", "test account", "orders customers", "acme_enterprise.sales.refunds", "cents", "partner", "travel"],
  turtle: `# A sample enterprise ontology for the knowledge demo, invented for the
# example and grounded to the acme_enterprise showcase catalog. One deliberate
# owl:Restriction shows the report's drop.

@prefix ex:      <https://ontology.acme-enterprise.example/> .
@prefix dom:     <https://ontology.acme-enterprise.example/domains/> .
@prefix owl:     <http://www.w3.org/2002/07/owl#> .
@prefix rdf:     <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs:    <http://www.w3.org/2000/01/rdf-schema#> .
@prefix skos:    <http://www.w3.org/2004/02/skos/core#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix sh:      <http://www.w3.org/ns/shacl#> .
@prefix xsd:     <http://www.w3.org/2001/XMLSchema#> .
@prefix uc:      <https://unitycatalog.io/ns/knowledge#> .

# The grounding: the showcase tables the ontology describes.
<https://catalog.acme-enterprise.example/uc/tables/sales-customers> a uc:Table ;
  uc:fullName "${T.customers}" .
<https://catalog.acme-enterprise.example/uc/tables/sales-orders> a uc:Table ;
  rdfs:label "${T.orders}" .
<https://catalog.acme-enterprise.example/uc/tables/products> a uc:Table ;
  uc:fullName "${T.products}" .
<https://catalog.acme-enterprise.example/uc/tables/suppliers> a uc:Table ;
  uc:fullName "${T.suppliers}" .

# Classes.
ex:Customer a owl:Class ;
  rdfs:label "Customer" ;
  skos:altLabel "Client", "Account" ;
  skos:definition "A person or company that buys goods through any channel." ;
  dcterms:description "Customers span the web store, the phone desk and the partner channel. A lead becomes a customer once its first order is placed." ;
  skos:inScheme dom:customers ;
  uc:mapsTo <https://catalog.acme-enterprise.example/uc/tables/sales-customers> ;
  # Deliberately unsupported: the report shows this restriction as a drop.
  rdfs:subClassOf [
    a owl:Restriction ;
    owl:onProperty ex:placedBy ;
    owl:someValuesFrom ex:Order
  ] .

ex:RetailCustomer a owl:Class ;
  rdfs:label "Retail customer" ;
  skos:definition "A customer who buys through the web store or the phone desk." ;
  skos:inScheme dom:customers ;
  rdfs:subClassOf ex:Customer .

ex:Order a owl:Class ;
  rdfs:label "Order" ;
  skos:definition "A customer's request to buy goods in one session." ;
  dcterms:description "An order carries its channel, currency and totals in minor units; its lines hold the products." ;
  skos:inScheme dom:customers ;
  uc:mapsTo <https://catalog.acme-enterprise.example/uc/tables/sales-orders> .

ex:Product a owl:Class ;
  rdfs:label "Product" ;
  skos:definition "A sellable good with a stock keeping unit and a list price." ;
  skos:inScheme dom:customers ;
  uc:mapsTo <https://catalog.acme-enterprise.example/uc/tables/products> .

ex:Supplier a owl:Class ;
  rdfs:label "Supplier" ;
  skos:definition "A company that supplies components or finished goods." ;
  skos:inScheme dom:customers ;
  uc:mapsTo <https://catalog.acme-enterprise.example/uc/tables/suppliers> .

# Properties, each scoped to one class and mapped to a column.
ex:accountTier a owl:DatatypeProperty ;
  rdfs:label "Account tier" ;
  skos:definition "The revenue band the customer's account sits in." ;
  rdfs:domain ex:Customer ;
  rdfs:range xsd:string ;
  uc:mapsTo <https://catalog.acme-enterprise.example/uc/tables/sales-customers> ;
  uc:mapsToColumn "segment" .

ex:testAccount a owl:DatatypeProperty ;
  rdfs:label "Test account" ;
  skos:definition "Whether the account exists only for internal testing." ;
  rdfs:domain ex:Customer ;
  rdfs:range xsd:boolean ;
  uc:mapsTo <https://catalog.acme-enterprise.example/uc/tables/sales-customers> ;
  uc:mapsToColumn "is_test" .

ex:orderTotal a owl:DatatypeProperty ;
  rdfs:label "Order total" ;
  skos:definition "The order's total in minor currency units." ;
  rdfs:domain ex:Order ;
  rdfs:range xsd:integer ;
  uc:mapsTo <https://catalog.acme-enterprise.example/uc/tables/sales-orders> ;
  uc:mapsToColumn "order_total_cents" .

ex:listPrice a owl:DatatypeProperty ;
  rdfs:label "List price" ;
  skos:definition "The product's list price in minor currency units." ;
  rdfs:domain ex:Product ;
  rdfs:range xsd:integer ;
  uc:mapsTo <https://catalog.acme-enterprise.example/uc/tables/products> ;
  uc:mapsToColumn "list_price_cents" .

ex:riskTier a owl:DatatypeProperty ;
  rdfs:label "Risk tier" ;
  skos:definition "The supplier's risk tier, A through D." ;
  rdfs:domain ex:Supplier ;
  rdfs:range xsd:string ;
  uc:mapsTo <https://catalog.acme-enterprise.example/uc/tables/suppliers> ;
  uc:mapsToColumn "risk_tier" .

# Relationships, with cardinality.
ex:placedBy a owl:ObjectProperty, owl:FunctionalProperty ;
  rdfs:label "placed by" ;
  skos:definition "The customer who placed the order." ;
  rdfs:domain ex:Order ;
  rdfs:range ex:Customer ;
  owl:inverseOf ex:placed .

ex:supplies a owl:ObjectProperty, owl:InverseFunctionalProperty ;
  rdfs:label "supplies" ;
  skos:definition "The supplier a product is bought from." ;
  rdfs:domain ex:Supplier ;
  rdfs:range ex:Product .

ex:featuredOn a owl:ObjectProperty ;
  rdfs:label "featured on" ;
  skos:definition "The one order a product is currently featured on." ;
  rdfs:domain ex:Product ;
  rdfs:range ex:Order ;
  sh:maxCount 1 .

ex:orderedBy a owl:ObjectProperty ;
  rdfs:label "ordered by" ;
  skos:definition "The customer the order was placed by, as the fulfillment system records it." ;
  rdfs:domain ex:Order ;
  rdfs:range ex:Customer ;
  rdfs:subPropertyOf ex:placedBy .

ex:boughtBy a owl:ObjectProperty ;
  rdfs:label "bought by" ;
  skos:definition "The customer of an order, as the finance system records it." ;
  rdfs:domain ex:Order ;
  rdfs:range ex:Customer ;
  owl:equivalentProperty ex:placedBy .

# A freeform concept page.
ex:Churn a skos:Concept ;
  skos:prefLabel "Churn" ;
  skos:altLabel "attrition" ;
  skos:definition "Customers who placed no order in the trailing ninety days." ;
  skos:scopeNote "Measured on the first of each month against the last order date; test accounts are excluded." ;
  skos:inScheme dom:customers .
`,
  scenarios: [
    {
      id: "churn",
      question: "How many customers churned last month?",
      format: (v) => `${v} customers`,
      naive: {
        sql: `SELECT COUNT(*) FROM ${T.customers} c\nWHERE NOT EXISTS (\n  SELECT 1 FROM ${T.orders} o\n  WHERE o.customer_id = c.customer_id\n    AND o.order_ts >= '2026-11-01' AND o.order_ts < '2026-12-01')`,
        explanation: "Reads churn as \"no order in November\". It counts test accounts and treats a cancelled order as activity.",
        compute: (t) => {
          const active = new Set(t[T.orders].filter((o) => inNov(o.order_ts as string)).map((o) => o.customer_id))
          return t[T.customers].filter((c) => !active.has(c.customer_id)).length
        },
      },
      governed: {
        sql: `-- Churn page: trailing 90 days, measured on the first of the month,\n-- test accounts excluded, cancelled orders are not activity.\nWITH last_order AS (\n  SELECT customer_id, MAX(order_ts) AS last_ts\n  FROM ${T.orders} WHERE status <> 'CANCELLED'\n  GROUP BY customer_id)\nSELECT COUNT(*)\nFROM last_order l JOIN ${T.customers} c USING (customer_id)\nWHERE NOT c.is_test\n  AND l.last_ts >= DATE '2026-11-01' - INTERVAL 90 DAYS\n  AND l.last_ts <  DATE '2026-12-01' - INTERVAL 90 DAYS`,
        explanation: "Counts non-test customers who were active on November 1 and no longer active on December 1.",
        needs: [T.orders, T.customers],
        compute: (t) => {
          const last = lastOrders(t)
          const test = new Set(t[T.customers].filter((c) => c.is_test).map((c) => c.customer_id))
          let n = 0
          for (const [id, ts] of last) if (!test.has(id) && ts >= NOV[0] - 90 * DAY && ts < NOV[1] - 90 * DAY) n++
          return n
        },
      },
      steps: [
        { tool: "ontology_search", arguments: { search_query: "churn", user_question: "How many customers churned last month?" }, thought: "Look for the business definition of churn before writing SQL." },
        { tool: "ontology_get_asset_info", arguments: { asset_type: "knowledge_page", asset_id: "churn" }, thought: "The page summary may be a draft. Read the full body and its state." },
        { tool: "ontology_search", arguments: { search_query: "test account" }, thought: "The body says test accounts are excluded. Find which column marks them." },
        { tool: "ontology_get_asset_info", arguments: { asset_type: "table", asset_id: T.customers }, thought: "Check the customers table's columns before using is_test." },
        { tool: "ontology_search", arguments: { search_query: "orders customers" }, thought: "Find how orders join to customers." },
        { tool: "ontology_search", arguments: { search_query: "cancelled" }, thought: "Does a cancelled order count as activity?" },
        { tool: "ontology_submit_feedback", arguments: { user_question: "How many customers churned last month?", search_query: "churn", citations: [{ id: "churn", kind: "page", rank: 1, category: "BUSINESS_CONCEPT" }], feedback: [{ id: "churn", kind: "page", rating: "positive", reason: "Defined the window and the test-account exclusion." }], outcome: "answered" }, thought: "Report which results helped, once." },
      ],
      draft: {
        title: "Partner churn window",
        content: "Partner-channel customers churn after 180 days without an order, not 90, because partners reorder quarterly. Apply this before the general churn rule.",
        domain: "customers",
        description: "Partner customers use a 180-day churn window.",
        synonyms: ["partner churn"],
        linked_assets: [{ asset_type: "table", asset_id: T.customers }, { asset_type: "page", asset_id: "churn" }],
      },
    },
    {
      id: "net-revenue",
      question: "What was net revenue in November?",
      format: (v) => (typeof v === "number" ? `$${v.toLocaleString("en-US", { maximumFractionDigits: 2 })}` : String(v)),
      naive: {
        sql: `SELECT SUM(order_total_cents) AS revenue\nFROM ${T.orders}\nWHERE order_ts >= '2026-11-01' AND order_ts < '2026-12-01'`,
        explanation: "Sums every order, cancelled and test included, ignores refunds and reports cents as dollars.",
        compute: (t) => t[T.orders].filter((o) => inNov(o.order_ts as string)).reduce((s, o) => s + (o.order_total_cents as number), 0),
      },
      governed: {
        sql: `-- Net revenue page (published) over the wiki snippet; amounts in cents.\nWITH period_orders AS (\n  SELECT o.order_id, o.order_total_cents\n  FROM ${T.orders} o JOIN ${T.customers} c USING (customer_id)\n  WHERE o.status = 'COMPLETED' AND NOT c.is_test\n    AND o.order_ts >= '2026-11-01' AND o.order_ts < '2026-12-01')\nSELECT (SUM(order_total_cents) - (\n  SELECT COALESCE(SUM(amount_cents), 0) FROM ${T.refunds}\n  WHERE order_id IN (SELECT order_id FROM period_orders))) / 100.0\nFROM period_orders`,
        explanation: "Completed orders from non-test customers, minus refunds on those orders, divided by 100.",
        needs: [T.orders, T.customers, T.refunds],
        compute: (t) => {
          const test = new Set(t[T.customers].filter((c) => c.is_test).map((c) => c.customer_id))
          const period = t[T.orders].filter((o) => o.status === "COMPLETED" && !test.has(o.customer_id) && inNov(o.order_ts as string))
          const ids = new Set(period.map((o) => o.order_id))
          const gross = period.reduce((s, o) => s + (o.order_total_cents as number), 0)
          const refunded = t[T.refunds].filter((r) => ids.has(r.order_id)).reduce((s, r) => s + (r.amount_cents as number), 0)
          return Math.round(gross - refunded) / 100
        },
      },
      steps: [
        { tool: "ontology_search", arguments: { search_query: "net revenue", user_question: "What was net revenue in November?" }, thought: "Find the governed revenue definition." },
        { tool: "ontology_get_asset_info", arguments: { asset_type: "knowledge_page", asset_id: "net-revenue" }, thought: "A published page and a wiki snippet both came back. Prefer the published page; read it." },
        { tool: "ontology_search", arguments: { search_query: "cents" }, thought: "Check the unit of the amount columns." },
        { tool: "ontology_search", arguments: { search_query: "refunds orders" }, thought: "Find how refunds join to orders." },
        { tool: "ontology_get_asset_info", arguments: { asset_type: "table", asset_id: T.refunds }, thought: "Confirm the refunds table and that the caller can read it." },
        { tool: "ontology_submit_feedback", arguments: { user_question: "What was net revenue in November?", search_query: "net revenue", citations: [{ id: "net-revenue", kind: "page", rank: 1, category: "BUSINESS_CONCEPT" }], feedback: [{ id: "net-revenue", kind: "page", rating: "positive", reason: "Gave statuses, refunds and units." }], outcome: "answered" }, thought: "Send feedback once." },
      ],
    },
  ],
}
