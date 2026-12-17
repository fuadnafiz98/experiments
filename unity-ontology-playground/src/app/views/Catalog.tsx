import { useState } from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table"
import { canReadTable, tableDomains } from "../../engine/access.ts"
import { usePlayground } from "../context.tsx"
import { SectionTitle } from "../parts.tsx"

export function CatalogView() {
  const { state, persona, focus, go } = usePlayground()
  const [selected, setSelected] = useState(focus && state.tables.some((t) => t.fullName === focus) ? focus : state.tables[0].fullName)
  const table = state.tables.find((t) => t.fullName === selected)!
  const readable = canReadTable(persona, table.fullName, state)
  const grounded = state.pages.filter((p) => p.dataMapping === table.fullName || p.links.some((l) => l.type === "table" && l.id === table.fullName))
  return (
    <div className="flex flex-col gap-6">
      <SectionTitle
        title={`Catalog ${state.world.catalog}`}
        description="The Unity Catalog tables the ontology describes, with generated sample rows. Linking knowledge to a table is optional; when it is linked, permissions on the table decide who sees the link."
      />
      <div className="grid items-start gap-6 lg:grid-cols-[260px_1fr]">
        <ul className="flex flex-col gap-0.5">
          {state.schemas.map((s) => (
            <li key={s.fullName}>
              <div className="px-3 pt-3 pb-1 text-xs font-semibold text-faint">
                {s.fullName.split(".")[1]}
                {Object.keys(s.tags).length > 0 && <span className="ml-1 font-normal">tags {Object.keys(s.tags).join(", ")}</span>}
              </div>
              <ul>
                {state.tables
                  .filter((t) => t.fullName.startsWith(s.fullName + "."))
                  .map((t) => (
                    <li key={t.fullName}>
                      <button onClick={() => setSelected(t.fullName)} className={`flex w-full items-center justify-between gap-2 rounded-lg px-3 py-1.5 text-left font-mono text-xs ${t.fullName === selected ? "bg-chip" : "hover:bg-panel"}`}>
                        {t.fullName.split(".")[2]}
                        {!canReadTable(persona, t.fullName, state) && <span className="font-sans text-faint">no access</span>}
                      </button>
                    </li>
                  ))}
              </ul>
            </li>
          ))}
        </ul>
        <div className="min-w-0">
          <h3 className="font-mono text-sm font-semibold text-title">{table.fullName}</h3>
          <p className="mt-1 text-sm text-muted-foreground">{table.comment}</p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {Object.keys(table.tags).map((t) => (
              <Badge key={t} variant="outline">
                tag {t}
              </Badge>
            ))}
            {tableDomains(table, state).map((d) => (
              <Badge key={d} variant="secondary">
                domain {d}
              </Badge>
            ))}
          </div>
          {grounded.length > 0 && (
            <p className="mt-3 text-sm text-muted-foreground">
              Grounds{" "}
              {grounded.map((p, i) => (
                <span key={p.id}>
                  {i > 0 && ", "}
                  <button className="underline-offset-4 hover:underline" onClick={() => go("pages", p.id)}>
                    {p.title}
                  </button>
                </span>
              ))}
            </p>
          )}
          {!readable ? (
            <p className="mt-6 rounded-xl bg-panel p-6 text-sm text-muted-foreground">{persona.name} cannot read this table. Pages that link it stay visible, but the link is hidden, and snippets that link it drop out of their search results.</p>
          ) : (
            <>
              <Table className="mt-5">
                <TableHeader>
                  <TableRow>
                    {table.columns.map((c) => (
                      <TableHead key={c.name} title={c.comment}>
                        <span className="font-mono text-xs">{c.name}</span> <span className="font-normal text-faint">{c.type.toLowerCase()}</span>
                      </TableHead>
                    ))}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {table.rows.slice(0, 40).map((r, i) => (
                    <TableRow key={i}>
                      {table.columns.map((c) => (
                        <TableCell key={c.name} className="font-mono text-xs tabular-nums">
                          {r[c.name] === null ? <span className="text-faint">null</span> : String(r[c.name])}
                        </TableCell>
                      ))}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              <p className="mt-2 text-xs text-faint">First 40 of {table.rows.length.toLocaleString()} rows.</p>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
