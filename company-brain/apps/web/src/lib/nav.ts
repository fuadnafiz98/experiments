export type NavItem = { href: string; title: string; description: string }

export const explore: NavItem[] = [
  { href: "/ask", title: "Ask the brain", description: "An agent on a local model answers from the departments you can read, with sources." },
  { href: "/experts", title: "Ask the experts", description: "Find the people who know, then search what each of them knows." },
  { href: "/compare", title: "Compare access", description: "Ask one question as two people and see how their answers differ." },
  { href: "/graph", title: "Knowledge graph", description: "Entities cognee extracted, and where departments share them." },
  { href: "/timeline", title: "Timeline", description: "Dated facts from Graphiti, including facts that stopped being true." },
  { href: "/search", title: "Search lab", description: "Run each cognee search type on its own and inspect the raw results." },
]

export const manage: NavItem[] = [
  { href: "/sources", title: "Sources", description: "Datasets, documents, uploads and folder imports." },
  { href: "/ontology", title: "Ontology", description: "The materials ontology and how the graph is grounded in it." },
  { href: "/access", title: "Access", description: "Roles, grants and the audit log of every read." },
]

export const allPages = [{ href: "/", title: "Home", description: "" }, ...explore, ...manage]
