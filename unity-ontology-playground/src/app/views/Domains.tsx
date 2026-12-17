import { useState } from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import { Field, FieldGroup, FieldLabel } from "@workspace/ui/components/field"
import { Input } from "@workspace/ui/components/input"
import { Switch } from "@workspace/ui/components/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table"
import { Textarea } from "@workspace/ui/components/textarea"
import { PlusIcon } from "@workspace/ui/components/icons"
import { canReadPage, canSeeDomain, snippetDomains, tableDomains } from "../../engine/access.ts"
import { createDomain, deleteDomain, setTag, updateDomain } from "../../engine/store.ts"
import { usePlayground } from "../context.tsx"
import { SectionTitle, StateBadge, TypeBadge } from "../parts.tsx"
import { DomainGraph } from "./Graph.tsx"

export function DomainsView() {
  const { state, persona, apply, go, focus } = usePlayground()
  const visible = state.domains.filter((d) => canSeeDomain(persona, d, state))
  const typedCount = (id: string) => state.pages.filter((p) => p.domain === id && p.pageType !== "DEFAULT").length
  const [selected, setSelected] = useState<string | undefined>(() => (focus && state.domains.some((d) => d.id === focus) ? focus : [...visible].sort((a, b) => typedCount(b.id) - typedCount(a.id))[0]?.id))
  const domain = state.domains.find((d) => d.id === selected && canSeeDomain(persona, d, state)) ?? visible[0]
  const [picked, setPicked] = useState<string>()
  const [creating, setCreating] = useState(false)
  const [form, setForm] = useState({ id: "", name: "", tagKey: "", subtitle: "", description: "" })

  const pages = domain ? state.pages.filter((p) => p.domain === domain.id) : []
  const readable = pages.filter((p) => canReadPage(persona, p, state))
  const snippets = domain ? state.snippets.filter((s) => snippetDomains(s, state).includes(domain.id)) : []
  const hiddenDomains = state.domains.length - visible.length

  return (
    <div className="flex flex-col gap-8">
      <SectionTitle
        title="Domains"
        description="A domain is a business area and the container for its pages. Assets join a domain through a tag: a table belongs when it, or its schema, carries the domain's tag key. The tag's value does not matter."
        action={
          <Button variant="secondary" onClick={() => setCreating((v) => !v)}>
            <PlusIcon />
            New domain
          </Button>
        }
      />
      {creating && (
        <form
          className="rounded-xl bg-panel p-4"
          onSubmit={(e) => {
            e.preventDefault()
            if (apply(createDomain(state, persona, { ...form, draft: false }))) {
              setSelected(form.id || undefined)
              setCreating(false)
              setForm({ id: "", name: "", tagKey: "", subtitle: "", description: "" })
            }
          }}
        >
          <FieldGroup className="grid gap-4 md:grid-cols-2">
            <Field>
              <FieldLabel htmlFor="d-name">Name</FieldLabel>
              <Input id="d-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Logistics" />
            </Field>
            <Field>
              <FieldLabel htmlFor="d-id">ID (optional)</FieldLabel>
              <Input id="d-id" value={form.id} onChange={(e) => setForm({ ...form, id: e.target.value })} placeholder="logistics" />
            </Field>
            <Field>
              <FieldLabel htmlFor="d-tag">Tag key</FieldLabel>
              <Input id="d-tag" value={form.tagKey} onChange={(e) => setForm({ ...form, tagKey: e.target.value })} placeholder="logistics" />
            </Field>
            <Field>
              <FieldLabel htmlFor="d-sub">Subtitle</FieldLabel>
              <Input id="d-sub" value={form.subtitle} onChange={(e) => setForm({ ...form, subtitle: e.target.value })} />
            </Field>
            <Field className="md:col-span-2">
              <FieldLabel htmlFor="d-desc">Description</FieldLabel>
              <Textarea id="d-desc" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </Field>
          </FieldGroup>
          <div className="mt-4 flex gap-2">
            <Button type="submit">Create as {persona.name}</Button>
            <Button type="button" variant="ghost" onClick={() => setCreating(false)}>
              Cancel
            </Button>
          </div>
        </form>
      )}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {visible.map((d) => (
          <button key={d.id} onClick={() => setSelected(d.id)} className={`rounded-xl p-4 text-left transition-colors ${d.id === domain?.id ? "bg-chip" : "bg-panel hover:bg-chip"}`}>
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-title">{d.name}</span>
              {d.draft && <Badge variant="outline">Draft domain</Badge>}
            </div>
            <div className="mt-0.5 text-sm text-muted-foreground">{d.subtitle}</div>
            <div className="mt-2 font-mono text-xs text-faint">tag {d.tagKey}</div>
          </button>
        ))}
      </div>
      {hiddenDomains > 0 && <p className="-mt-5 text-sm text-faint">{hiddenDomains} draft domain{hiddenDomains > 1 ? "s are" : " is"} hidden from {persona.name}. Only metastore admins see draft domains.</p>}

      {domain && (
        <>
          <section>
            <SectionTitle
              title={`${domain.name} graph`}
              description={domain.description}
              action={
                <>
                  <div className="flex items-center gap-2">
                    <Switch id="draft" checked={domain.draft} onCheckedChange={(on) => apply(updateDomain(state, persona, domain.id, { draft: on }))} />
                    <label htmlFor="draft" className="text-sm">
                      Draft
                    </label>
                  </div>
                  <Button variant="ghost" size="sm" onClick={() => apply(deleteDomain(state, persona, domain.id))}>
                    Delete domain
                  </Button>
                </>
              }
            />
            <div className="flex flex-col gap-4">
              <DomainGraph domainId={domain.id} selected={picked} onSelect={setPicked} />
              <PagePeek id={picked} onClose={() => setPicked(undefined)} />
            </div>
          </section>

          <section className="grid gap-8 lg:grid-cols-2">
            <div>
              <h3 className="mb-2 font-semibold text-title">
                Pages <span className="font-normal text-faint">{readable.length} of {pages.length} visible</span>
              </h3>
              <ul className="flex flex-col divide-y divide-border">
                {readable.map((p) => (
                  <li key={p.id} className="flex items-center gap-2 py-2">
                    <button className="min-w-0 flex-1 truncate text-left hover:underline" onClick={() => go("pages", p.id)}>
                      {p.title}
                    </button>
                    <TypeBadge type={p.pageType} />
                    <StateBadge state={p.state} />
                  </li>
                ))}
              </ul>
              <h3 className="mt-6 mb-2 font-semibold text-title">
                Snippets <span className="font-normal text-faint">through linked tables</span>
              </h3>
              <p className="text-sm text-muted-foreground">{snippets.length ? snippets.map((s) => s.title).join(", ") : "None."}</p>
            </div>
            <div>
              <h3 className="mb-2 font-semibold text-title">Tags and membership</h3>
              <p className="mb-3 text-sm text-muted-foreground">Tick a box to put the tag key <code>{domain.tagKey}</code> on a schema or table. Membership updates everywhere, including snippet domains and search results.</p>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Asset</TableHead>
                    <TableHead>Tagged</TableHead>
                    <TableHead>In domain</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {[...state.schemas.map((s) => ({ name: s.fullName, tags: s.tags, schema: true })), ...state.tables.map((t) => ({ name: t.fullName, tags: t.tags, schema: false }))]
                    .sort((a, b) => a.name.localeCompare(b.name))
                    .map((a) => {
                      const member = a.schema ? domain.tagKey in a.tags : tableDomains(state.tables.find((t) => t.fullName === a.name)!, state).includes(domain.id)
                      return (
                        <TableRow key={a.name}>
                          <TableCell className={`font-mono text-xs ${a.schema ? "font-semibold" : "pl-6"}`}>{a.name.split(".").slice(1).join(".")}</TableCell>
                          <TableCell>
                            <Checkbox checked={domain.tagKey in a.tags} onCheckedChange={(on) => apply(setTag(state, persona, a.name, domain.tagKey, !!on))} aria-label={`Tag ${a.name}`} />
                          </TableCell>
                          <TableCell className="text-xs text-muted-foreground">{member ? (a.schema ? "All its tables" : domain.tagKey in a.tags ? "Yes, own tag" : "Yes, from schema") : ""}</TableCell>
                        </TableRow>
                      )
                    })}
                </TableBody>
              </Table>
            </div>
          </section>
        </>
      )}
    </div>
  )
}

function PagePeek({ id, onClose }: { id?: string; onClose: () => void }) {
  const { state, go } = usePlayground()
  const page = state.pages.find((p) => p.id === id)
  if (!page) return null
  const title = (pid?: string) => state.pages.find((p) => p.id === pid)?.title
  return (
    <div className="flex flex-col gap-3 rounded-xl bg-panel p-4">
      <div className="flex flex-wrap gap-1.5">
        <TypeBadge type={page.pageType} />
        <StateBadge state={page.state} />
      </div>
      <h3 className="text-lg font-semibold text-title">{page.title}</h3>
      <p className="text-sm text-muted-foreground">{page.description}</p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
        {page.dataMapping && (
          <>
            <dt className="text-faint">Maps to</dt>
            <dd className="font-mono text-xs break-all">
              {page.dataMapping}
              {page.column ? `.${page.column}` : ""}
            </dd>
          </>
        )}
        {page.datatype && (
          <>
            <dt className="text-faint">Type</dt>
            <dd>{page.datatype}</dd>
          </>
        )}
        {page.appliesTo && (
          <>
            <dt className="text-faint">Applies to</dt>
            <dd>{title(page.appliesTo)}</dd>
          </>
        )}
        {page.origin && (
          <>
            <dt className="text-faint">From</dt>
            <dd>{title(page.origin) ?? "A page you cannot read"}</dd>
            <dt className="text-faint">To</dt>
            <dd>{title(page.destination) ?? "A page you cannot read"}</dd>
            <dt className="text-faint">Cardinality</dt>
            <dd>{page.cardinality?.toLowerCase().replace(/_/g, " ") ?? "Not set"}</dd>
          </>
        )}
        {page.synonyms.length > 0 && (
          <>
            <dt className="text-faint">Synonyms</dt>
            <dd>{page.synonyms.join(", ")}</dd>
          </>
        )}
      </dl>
      <div className="flex gap-2">
        <Button variant="secondary" size="sm" onClick={() => go("pages", page.id)}>
          Open page
        </Button>
        <Button variant="ghost" size="sm" onClick={onClose}>
          Close
        </Button>
      </div>
    </div>
  )
}
