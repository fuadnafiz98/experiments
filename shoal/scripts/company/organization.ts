/** The fictional company: teams, channels and the names people are drawn from. */

export const companyName = "Tarnwick Instruments";

export const teams: { name: string; size: number; titles: string[] }[] = [
  { name: "Leadership", size: 4, titles: ["Head of Operations", "Chief Executive", "Head of Engineering", "Head of Product"] },
  { name: "Firmware", size: 6, titles: ["Firmware Engineer", "Senior Firmware Engineer", "Firmware Lead"] },
  { name: "Hardware", size: 5, titles: ["Hardware Engineer", "Mechanical Designer", "Hardware Lead"] },
  { name: "Data Platform", size: 6, titles: ["Data Engineer", "Senior Data Engineer", "Data Platform Lead"] },
  { name: "Web", size: 6, titles: ["Frontend Engineer", "Backend Engineer", "Web Lead"] },
  { name: "Mobile", size: 4, titles: ["Mobile Engineer", "Mobile Lead"] },
  { name: "Field Operations", size: 6, titles: ["Field Technician", "Deployment Planner", "Field Lead"] },
  { name: "Support", size: 5, titles: ["Support Specialist", "Support Lead"] },
  { name: "Sales", size: 5, titles: ["Account Manager", "Sales Lead"] },
  { name: "Research", size: 4, titles: ["Hydrologist", "Research Lead"] },
  { name: "Security", size: 3, titles: ["Security Engineer", "Security Lead"] },
  { name: "Design", size: 3, titles: ["Product Designer", "Design Lead"] },
  { name: "People and Finance", size: 4, titles: ["People Partner", "Finance Analyst", "Finance Lead"] },
];

export const firstNames = [
  "Orla", "Tobin", "Ines", "Kasper", "Maren", "Dov", "Sunniva", "Ravi", "Talia", "Emeka", "Yuna", "Bram", "Noor", "Caspian", "Liesl",
  "Hamid", "Petra", "Quill", "Safiya", "Anselm", "Mirela", "Jarek", "Odette", "Kofi", "Thea", "Lucan", "Priya", "Stellan", "Wren", "Ivo",
  "Amara", "Florian", "Zofia", "Idris", "Greta", "Nils", "Hana", "Oskar", "Leila", "Corin", "Dagny", "Mateo", "Runa", "Farid", "Elodie",
  "Tomas", "Bettina", "Kian", "Sorrel", "Aldo", "Nadia", "Evander", "Mina", "Lorcan", "Ayla", "Rufus", "Signe", "Darius", "Vesna", "Hollis", "Juno",
];

export const lastNames = [
  "Fennwick", "Ashgrove", "Quillon", "Marrowby", "Tidewell", "Brackenridge", "Oakhollow", "Larkspur", "Wetherly", "Stonemere", "Hartsedge",
  "Pinderly", "Coppergate", "Dunmarsh", "Eldershaw", "Fallowmere", "Greywater", "Hollinfar", "Inkersley", "Juniperson", "Kestrelly",
  "Lowenbrook", "Mossgrave", "Netherwood", "Osierfield", "Plumbridge", "Reedmace", "Saltonby", "Thornquill", "Underbarrow", "Vetchling",
  "Willowmarsh", "Yarrowdale", "Birchanger", "Cloudesly", "Drakewater", "Emberley", "Foxmoor", "Gorsedale", "Heronshaw",
];

export interface ChannelSpec {
  name: string;
  kind: "public" | "private";
  topic: string;
  weight: number;
  teams: string[] | "all";
}

export const channelSpecs: ChannelSpec[] = [
  { name: "general", kind: "public", topic: "Company-wide conversation", weight: 6, teams: "all" },
  { name: "announcements", kind: "public", topic: "News everyone should read", weight: 1, teams: "all" },
  { name: "random", kind: "public", topic: "Anything not about work", weight: 6, teams: "all" },
  { name: "data-platform", kind: "public", topic: "Ingestion, storage and pipelines for sensor readings", weight: 5, teams: ["Data Platform", "Web", "Research"] },
  { name: "firmware", kind: "public", topic: "Code that runs on probes and gateways", weight: 5, teams: ["Firmware", "Hardware"] },
  { name: "hardware", kind: "public", topic: "Probe and gateway design", weight: 4, teams: ["Hardware", "Firmware"] },
  { name: "web-app", kind: "public", topic: "The Shoreline dashboard", weight: 5, teams: ["Web", "Design"] },
  { name: "mobile", kind: "public", topic: "The Shoreline field app", weight: 3, teams: ["Mobile", "Design", "Field Operations"] },
  { name: "field-ops", kind: "public", topic: "Installations, visits and site conditions", weight: 5, teams: ["Field Operations", "Hardware", "Support"] },
  { name: "support", kind: "public", topic: "Customer issues and escalations", weight: 6, teams: ["Support", "Web", "Firmware", "Field Operations"] },
  { name: "sales", kind: "public", topic: "Pipeline, proposals and renewals", weight: 4, teams: ["Sales", "Leadership"] },
  { name: "marketing", kind: "public", topic: "Website, events and newsletters", weight: 2, teams: ["Sales", "Design", "Leadership"] },
  { name: "design", kind: "public", topic: "Interface and product design reviews", weight: 3, teams: ["Design", "Web", "Mobile"] },
  { name: "security", kind: "public", topic: "Access, audits and safe practices", weight: 2, teams: ["Security", "Web", "Data Platform"] },
  { name: "infrastructure", kind: "public", topic: "Servers, networking and deployment", weight: 4, teams: ["Data Platform", "Web", "Security"] },
  { name: "research", kind: "public", topic: "Hydrology models and studies", weight: 2, teams: ["Research", "Data Platform"] },
  { name: "qa", kind: "public", topic: "Test plans and regressions", weight: 3, teams: ["Web", "Mobile", "Firmware"] },
  { name: "releases", kind: "public", topic: "What ships and when", weight: 2, teams: ["Web", "Mobile", "Firmware", "Leadership"] },
  { name: "incidents", kind: "public", topic: "Active and past outages", weight: 3, teams: ["Data Platform", "Web", "Security", "Support"] },
  { name: "public-api", kind: "public", topic: "The customer-facing API", weight: 2, teams: ["Web", "Data Platform", "Support"] },
  { name: "integrations", kind: "public", topic: "Connections to customer systems", weight: 2, teams: ["Web", "Sales", "Support"] },
  { name: "finance-help", kind: "public", topic: "Expenses, budgets and purchase orders", weight: 1, teams: ["People and Finance", "Leadership", "Sales"] },
  { name: "people-questions", kind: "public", topic: "Leave, benefits and policies", weight: 1, teams: "all" },
  { name: "onboarding", kind: "public", topic: "Help for new colleagues", weight: 1, teams: "all" },
  { name: "office", kind: "public", topic: "The building, desks and visitors", weight: 2, teams: "all" },
  { name: "customer-feedback", kind: "public", topic: "What customers tell us", weight: 2, teams: ["Support", "Sales", "Design", "Field Operations"] },
  { name: "manufacturing", kind: "public", topic: "Assembly line and yield", weight: 2, teams: ["Hardware", "Field Operations"] },
  { name: "supply-chain", kind: "public", topic: "Parts, suppliers and lead times", weight: 2, teams: ["Hardware", "People and Finance"] },
  { name: "analytics", kind: "public", topic: "Product metrics and reports", weight: 2, teams: ["Data Platform", "Leadership", "Design"] },
  { name: "training", kind: "public", topic: "Manuals and customer courses", weight: 1, teams: ["Support", "Field Operations"] },
  { name: "leadership", kind: "private", topic: "Leadership planning", weight: 1.5, teams: ["Leadership"] },
  { name: "compensation", kind: "private", topic: "Pay bands and reviews", weight: 0.7, teams: ["People and Finance"] },
  { name: "project-heron", kind: "private", topic: "Confidential product work", weight: 1.2, teams: ["Hardware", "Research"] },
  { name: "security-response", kind: "private", topic: "Confidential vulnerability handling", weight: 1, teams: ["Security"] },
  { name: "supplier-terms", kind: "private", topic: "Confidential contract negotiation", weight: 0.8, teams: ["People and Finance", "Leadership"] },
];
