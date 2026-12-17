import { Badge } from "@workspace/ui/components/badge"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table"
import { CheckIcon, MinusIcon } from "@workspace/ui/components/icons"
import { canCreateDomain, canListSnippets, canReadPage, canReadTable, canSeeDomain, canSeeSnippetInSearch, isCurator, pageReadReason } from "../../engine/access.ts"
import { usePlayground } from "../context.tsx"
import { SectionTitle } from "../parts.tsx"

function Mark({ on, title }: { on: boolean; title?: string }) {
  return (
    <span title={title} className="inline-flex">
      {on ? <CheckIcon className="size-4 text-foreground" aria-label="Yes" /> : <MinusIcon className="size-4 text-faint" aria-label="No" />}
    </span>
  )
}

const RULES = [
  ["Domains", "Anyone can read a domain, except a draft domain, which only metastore admins see. Creating one needs CREATE DOMAIN on the metastore; changing or deleting one needs MANAGE on it."],
  ["Pages", "A published page is readable by any signed-in user who can see its domain. A draft is visible to its owner, the domain's curators and metastore admins. The rule depends only on the domain and the state, never on tables."],
  ["Links on a page", "Filtered per reader: a table link needs SELECT on the table, a page link follows that page's rule, a URL always shows."],
  ["Snippets", "Only admins list or read them directly. Through search, a snippet shows only to a caller who can read every table it links. One with no table links shows to anyone signed in."],
  ["Sources, syncs and export", "Need a metastore admin."],
  ["Agents", "Every MCP tool runs as the caller. No tool changes or publishes an existing page."],
]

export function AccessView() {
  const { state, personas } = usePlayground()
  return (
    <div className="flex flex-col gap-10">
      <section>
        <SectionTitle title="Who can see what" description="The access rules, evaluated live for each person in this world. Change a tag, publish a page or switch authorization off, and the tables below follow." />
        <dl className="grid gap-x-6 gap-y-3 md:grid-cols-2">
          {RULES.map(([k, v]) => (
            <div key={k} className="rounded-xl bg-panel p-4">
              <dt className="font-semibold text-title">{k}</dt>
              <dd className="mt-1 text-sm text-muted-foreground">{v}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section>
        <h3 className="mb-2 font-semibold text-title">People</h3>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Person</TableHead>
              <TableHead>Tables</TableHead>
              <TableHead>Curates</TableHead>
              <TableHead>Create domain</TableHead>
              <TableHead>List snippets, sync, export</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {personas.map((p) => (
              <TableRow key={p.id}>
                <TableCell className="font-medium">{p.name}</TableCell>
                <TableCell className="text-muted-foreground">{p.tables === "*" ? "All" : `${p.tables.length} of ${state.tables.length}`}</TableCell>
                <TableCell className="text-muted-foreground">{p.admin ? "Every domain" : p.curates.join(", ") || "None"}</TableCell>
                <TableCell>
                  <Mark on={canCreateDomain(p, state)} />
                </TableCell>
                <TableCell>
                  <Mark on={canListSnippets(p, state)} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </section>

      <section>
        <h3 className="mb-2 font-semibold text-title">Pages</h3>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Page</TableHead>
              <TableHead>State</TableHead>
              {personas.map((p) => (
                <TableHead key={p.id}>{p.name}</TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {state.pages.map((page) => (
              <TableRow key={page.id}>
                <TableCell className="font-medium">
                  {page.title} <span className="text-xs text-faint">{page.domain}</span>
                </TableCell>
                <TableCell>
                  <Badge variant={page.state === "PUBLISHED" ? "secondary" : "outline"}>{page.state.toLowerCase()}</Badge>
                </TableCell>
                {personas.map((p) => (
                  <TableCell key={p.id}>
                    <Mark on={canReadPage(p, page, state)} title={pageReadReason(p, page, state) + (isCurator(p, page.domain, state) ? " Can publish." : "")} />
                  </TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </section>

      <section className="grid gap-8 lg:grid-cols-2">
        <div>
          <h3 className="mb-2 font-semibold text-title">Tables</h3>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Table</TableHead>
                {personas.map((p) => (
                  <TableHead key={p.id}>{p.name.split(" ")[0]}</TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {state.tables.map((t) => (
                <TableRow key={t.fullName}>
                  <TableCell className="font-mono text-xs">{t.fullName.split(".").slice(1).join(".")}</TableCell>
                  {personas.map((p) => (
                    <TableCell key={p.id}>
                      <Mark on={canReadTable(p, t.fullName, state)} />
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <h3 className="mt-6 mb-2 font-semibold text-title">Domains</h3>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Domain</TableHead>
                {personas.map((p) => (
                  <TableHead key={p.id}>{p.name.split(" ")[0]}</TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {state.domains.map((d) => (
                <TableRow key={d.id}>
                  <TableCell className="font-medium">
                    {d.name} {d.draft && <span className="text-xs text-faint">draft</span>}
                  </TableCell>
                  {personas.map((p) => (
                    <TableCell key={p.id}>
                      <Mark on={canSeeDomain(p, d, state)} />
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
        <div>
          <h3 className="mb-2 font-semibold text-title">Snippets in search</h3>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Snippet</TableHead>
                {personas.map((p) => (
                  <TableHead key={p.id}>{p.name.split(" ")[0]}</TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {state.snippets.map((s) => (
                <TableRow key={s.id}>
                  <TableCell className="max-w-48 truncate">{s.title}</TableCell>
                  {personas.map((p) => (
                    <TableCell key={p.id}>
                      <Mark on={canSeeSnippetInSearch(p, s, state)} />
                    </TableCell>
                  ))}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </section>

      <section>
        <h3 className="mb-2 font-semibold text-title">Audit log</h3>
        {state.audit.length === 0 ? (
          <p className="text-sm text-faint">Every write you make, allowed or refused, appears here.</p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Result</TableHead>
                <TableHead>Who</TableHead>
                <TableHead>Action</TableHead>
                <TableHead>Detail</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {state.audit.map((a, i) => (
                <TableRow key={i}>
                  <TableCell>{a.allowed ? <Badge variant="secondary">Allowed</Badge> : <Badge variant="destructive">Refused</Badge>}</TableCell>
                  <TableCell>{a.actor}</TableCell>
                  <TableCell>{a.action}</TableCell>
                  <TableCell className="whitespace-normal text-muted-foreground">{a.detail}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </section>
    </div>
  )
}
