# Unity Ontology Playground

A browser playground for the ontology layer on the [Unity Catalog `ontology` branch](https://github.com/unitycatalog/unitycatalog/tree/ontology). Everything runs in the browser against an in-memory model of the server, so you can change data, switch who you act as and see the effect right away.

A [4-minute tour video](../docs/videos/unity-ontology-tour.mp4) walks through every tab.

## Run it

```sh
npm ci --install-links
npm run dev     # http://localhost:5173
npm test        # engine tests
npm run build
```

`@workspace/ui` comes from `../wag-coding-workspace/packages/ui`.

## Worlds

| World | Topic | Agent questions |
| --- | --- | --- |
| Acme | Retail customers, orders and refunds | Churn, net revenue |
| Meridian Health | Encounters, claims and protected patient data | Readmission rate, length of stay |
| Gridline | Power grid outages and reliability | SAIDI, SAIFI |
| Harbor Bank | Loans, AML alerts and a draft climate risk domain | NPL ratio, AML review SLA |

The Acme Turtle file is adapted from the upstream `acme-enterprise.ttl` (Apache 2.0). The other worlds are invented.

Each world has four people to act as: a metastore admin, a domain curator, an analyst who cannot read some tables, and a new hire.

## Tabs

- **Overview**: counts, domains and suggested things to try.
- **Domains**: the domain graph, draft domains, tag keys and tag-based membership.
- **Pages**: class, property and relationship pages, drafts, publishing and links.
- **Knowledge**: connector sources (Markdown folder, CSV glossary), sync preview, the sync fail-safe, run history and promoting a snippet to a draft page.
- **Search**: the ranked keyword search with score tiers and the results each person cannot see.
- **Access**: visibility matrices for domains, pages and tables, the authorization switch and the audit log.
- **RDF**: Turtle import with a dry-run report and Turtle export.
- **MCP**: JSON-RPC requests to the five ontology tools, sent as the current person.
- **Agent**: a step-by-step agent run that compares a naive answer with one grounded in the ontology.
- **Catalog**: the tables, columns and tags behind each world.
