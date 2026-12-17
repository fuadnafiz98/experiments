import { useMemo, useState } from "react"
import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Label } from "@workspace/ui/components/label"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { Switch } from "@workspace/ui/components/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table"
import { Textarea } from "@workspace/ui/components/textarea"
import { DownloadIcon, TriangleAlertIcon, UploadIcon } from "@workspace/ui/components/icons"
import { applyImport } from "../../engine/store.ts"
import { exportTurtle, planImport, type ImportReport } from "../../engine/turtle.ts"
import { usePlayground } from "../context.tsx"
import { Json, SectionTitle, TYPE_LABEL } from "../parts.tsx"

export function RdfView() {
  const { state, persona, apply } = usePlayground()
  const [text, setText] = useState(state.world.turtle)
  const [domain, setDomain] = useState("")
  const [publish, setPublish] = useState(false)
  const [exportDomain, setExportDomain] = useState("")
  const plan = useMemo((): { report?: ImportReport; error?: string } => {
    try {
      return { report: planImport(text, state, domain || undefined) }
    } catch (error) {
      return { error: (error as Error).message }
    }
  }, [text, state, domain])
  const exported = useMemo(() => exportTurtle(state, exportDomain || undefined), [state, exportDomain])
  const short = (iri?: string) => (iri ? iri.replace(/^.*[/#]/, "") : "")

  return (
    <div className="flex flex-col gap-10">
      <section>
        <SectionTitle
          title="Import RDF or OWL"
          description={
            <>
              The playground's version of <code>uc-knowledge-import-rdf --file F [--domain D] [--dry-run] [--publish]</code>. OWL classes, datatype properties and object properties become typed pages; SKOS concepts become default pages. Functional and inverse-functional properties and <code>sh:maxCount 1</code> set a relationship's cardinality. Statements the mapping cannot use are kept as axioms or reported as drops.
            </>
          }
        />
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="flex min-w-0 flex-col gap-3">
            <div className="flex flex-wrap items-end gap-3">
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="rdf-domain">--domain</Label>
                <NativeSelect id="rdf-domain" value={domain} onChange={(e) => setDomain(e.target.value)}>
                  <NativeSelectOption value="">From skos:inScheme</NativeSelectOption>
                  {state.domains.map((d) => (
                    <NativeSelectOption key={d.id} value={d.id}>
                      {d.id}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </div>
              <div className="flex h-8 items-center gap-2">
                <Switch id="publish" checked={publish} onCheckedChange={setPublish} />
                <Label htmlFor="publish">--publish</Label>
              </div>
              <Button variant="ghost" size="sm" onClick={() => setText(state.world.turtle)}>
                Restore sample
              </Button>
            </div>
            <Textarea aria-label="Turtle" className="min-h-[520px] font-mono text-xs" value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} />
          </div>
          <div className="flex min-w-0 flex-col gap-3">
            {plan.error ? (
              <Alert variant="destructive">
                <TriangleAlertIcon />
                <AlertTitle>The file does not parse</AlertTitle>
                <AlertDescription>{plan.error}</AlertDescription>
              </Alert>
            ) : (
              plan.report && (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 className="font-semibold text-title">Dry run report</h3>
                    <Button
                      onClick={() => apply(applyImport(state, persona, plan.report!, publish))}
                      disabled={plan.report.pages.length === 0}
                    >
                      <UploadIcon />
                      Import {plan.report.pages.length} pages {publish ? "and publish" : "as drafts"}
                    </Button>
                  </div>
                  <p className="text-sm text-muted-foreground">
                    {plan.report.triples} triples read. {plan.report.pages.filter((p) => p.action === "create").length} pages to create, {plan.report.pages.filter((p) => p.action === "update").length} to update (matched by IRI), {plan.report.dropped.length} dropped.
                  </p>
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Page</TableHead>
                        <TableHead>Type</TableHead>
                        <TableHead>Domain</TableHead>
                        <TableHead>Mapping</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {plan.report.pages.map((p) => (
                        <TableRow key={p.externalId}>
                          <TableCell className="font-medium">
                            {p.title} <Badge variant={p.action === "create" ? "secondary" : "outline"}>{p.action}</Badge>
                          </TableCell>
                          <TableCell>{TYPE_LABEL[p.pageType]}</TableCell>
                          <TableCell className="text-muted-foreground">{p.domain}</TableCell>
                          <TableCell className="whitespace-normal text-xs text-muted-foreground">
                            {[
                              p.dataMapping && `${p.dataMapping.split(".").slice(1).join(".")}${p.column ? "." + p.column : ""}`,
                              p.datatype,
                              p.appliesTo && `on ${short(p.appliesTo)}`,
                              p.origin && `${short(p.origin)} → ${short(p.destination)}`,
                              p.cardinality,
                              p.subClassOf && `subclass of ${short(p.subClassOf)}`,
                              p.axioms && "axioms kept",
                            ]
                              .filter(Boolean)
                              .join(" · ")}
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                  {plan.report.problems.length > 0 && (
                    <div>
                      <h4 className="mb-1 text-sm font-semibold text-title">Problems</h4>
                      <ul className="flex flex-col gap-1 text-sm">
                        {plan.report.problems.map((p, i) => (
                          <li key={i} className="flex gap-2">
                            <Badge variant="outline">{p.kind}</Badge>
                            <span className="min-w-0 break-words text-muted-foreground">{p.detail}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {plan.report.dropped.length > 0 && (
                    <div>
                      <h4 className="mb-1 text-sm font-semibold text-title">Dropped</h4>
                      <ul className="list-inside list-disc text-sm break-words text-muted-foreground">
                        {plan.report.dropped.map((d, i) => (
                          <li key={i}>{d}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </>
              )
            )}
          </div>
        </div>
      </section>

      <section>
        <SectionTitle
          title="Export Turtle"
          description={
            <>
              What <code>GET /knowledge/export?format=TURTLE</code> returns to a metastore admin: domains as SKOS concept schemes and every page, with OWL for typed pages. It reflects your edits, so an export can be pasted back into the import above.
            </>
          }
          action={
            <>
              <NativeSelect value={exportDomain} onChange={(e) => setExportDomain(e.target.value)} aria-label="Export domain">
                <NativeSelectOption value="">All domains</NativeSelectOption>
                {state.domains.map((d) => (
                  <NativeSelectOption key={d.id} value={d.id}>
                    {d.name}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
              <Button
                variant="secondary"
                disabled={!persona.admin && state.settings.authorization}
                onClick={() => {
                  const a = document.createElement("a")
                  a.href = URL.createObjectURL(new Blob([exported], { type: "text/turtle" }))
                  a.download = `${state.world.id}-ontology.ttl`
                  a.click()
                }}
              >
                <DownloadIcon />
                Download .ttl
              </Button>
            </>
          }
        />
        {!persona.admin && state.settings.authorization ? <p className="text-sm text-muted-foreground">Export needs a metastore admin. Switch to the admin to see it.</p> : <Json value={exported} title={`${state.world.id}-ontology.ttl`} height="480px" />}
      </section>
    </div>
  )
}
