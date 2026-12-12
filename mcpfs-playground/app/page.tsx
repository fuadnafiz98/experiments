"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge } from "@workspace/ui/components/badge";
import { buttonVariants } from "@workspace/ui/components/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card";
import { CodeBlock, CodeBlockContent, CodeBlockHeader, CodeBlockTitle } from "@workspace/ui/components/code-block";
import { ArrowRightIcon, CheckIcon, FolderIcon, MinusIcon, SearchIcon, TerminalIcon, TriangleAlertIcon } from "@workspace/ui/components/icons";
import { Separator } from "@workspace/ui/components/separator";
import { Skeleton } from "@workspace/ui/components/skeleton";
import { Table, TableBody, TableCaption, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table";
import { Header } from "./navigation";

type Row = { scale: number; services: number; tools: number; mcpfs: number; search: number; gateway: number };
const fmt = (n: number) => n.toLocaleString("en-US");

const session = `$ search --tools invoice
tools/create_invoice
tools/list_invoices
...
$ payments/tools/search_customers --query Northwind
{"items":[{"id":"cus_0420","name":"Northwind Traders",...}],"total":1}
$ payments/tools/list_invoices --customer cus_0420 --status open | jq -c '.items[] | [.id, .amount]'
["inv_9001",1200]
["inv_9002",4820]`;

const approaches = [
  {
    icon: FolderIcon, title: "mcpfs",
    detail: "Each MCP server becomes a directory. Tools are executable scripts with --help, resources and skills are files. The agent only needs a shell.",
  },
  {
    icon: SearchIcon, title: "Gateway with tool search",
    detail: "A gateway exposes search_tools and call_tool. Each search returns full JSON schemas, and every call passes through the gateway.",
  },
  {
    icon: TerminalIcon, title: "Gateway with all tools",
    detail: "An aggregating gateway merges every server's tools/list into one list and sends all of it with every model request.",
  },
];

type Mark = "yes" | "no" | "partly";
const comparison: [string, Mark, string, Mark, string, Mark, string][] = [
  ["Context before the first call", "yes", "About 250 tokens at any catalog size", "yes", "About 200 tokens", "no", "Grows with the catalog: 179,253 tokens for 1,853 tools"],
  ["Discovery", "yes", "search, ls, grep and --help, one tool at a time", "partly", "Keyword or semantic search that returns full schemas", "yes", "Everything is listed up front"],
  ["Filter and combine results", "yes", "Pipes and jq trim output before the model reads it", "no", "Each result goes back to the model whole", "no", "Each result goes back to the model whole"],
  ["Resources and skills", "yes", "Ordinary files, readable with cat", "partly", "Depends on the gateway", "partly", "Depends on the gateway"],
  ["Agent requirements", "partly", "A shell or code tool, and Linux with FUSE or a VM with virtio-fs", "yes", "Any tool-calling model", "yes", "Any tool-calling model, if the list fits"],
  ["Remote services and auth", "partly", "Bearer tokens per server; no interactive OAuth, prompts, or elicitation", "yes", "Gateways usually handle OAuth and policies", "yes", "Gateways usually handle OAuth and policies"],
  ["Catalog changes", "partly", "Remount to pick up new tools; one mount holds about 3,700 tools here", "yes", "Live", "yes", "Live, but changes the prompt cache"],
];

export default function Home() {
  const [rows, setRows] = useState<Row[]>();
  useEffect(() => {
    fetch("/api/context").then(response => response.json()).then((data: { rows: Row[] }) => setRows(data.rows)).catch(() => setRows([]));
  }, []);
  const first = rows?.[0];

  return <main className="mx-auto max-w-6xl px-5 pb-12 sm:px-8">
    <Header />
    <section className="grid items-center gap-9 py-12 sm:py-16 lg:grid-cols-[1fr_0.95fr] lg:gap-14">
      <div>
        <h1 className="max-w-[14ch] text-4xl leading-[1.07] font-semibold tracking-tight text-title sm:text-5xl">Thousands of MCP tools in one folder</h1>
        <p className="mt-4 max-w-lg text-base leading-relaxed text-muted-foreground sm:text-sm">
          OpenAI’s mcpfs mounts MCP servers as a read-only filesystem. This playground mounts 53 sample services with 1,853 tools, then runs the same tasks through mcpfs and two common MCP gateway designs so you can compare what the model has to read.
        </p>
        <div className="mt-6 flex flex-wrap items-center gap-4">
          <Link href="/playground" className={buttonVariants()}>Open playground <ArrowRightIcon /></Link>
          <Link href="/catalog" className={buttonVariants({ variant: "outline" })}>Browse the catalog</Link>
        </div>
        <p className="mt-3 text-xs text-faint">The offline example needs no API key. OpenRouter and Ollama models appear when configured.</p>
      </div>
      <CodeBlock size="sm">
        <CodeBlockHeader><CodeBlockTitle><TerminalIcon /> The mcpfs agent’s shell, in the mount</CodeBlockTitle></CodeBlockHeader>
        <CodeBlockContent>{session}</CodeBlockContent>
      </CodeBlock>
    </section>

    <section aria-labelledby="context" className="space-y-4 pb-10">
      <div>
        <h2 id="context" className="text-2xl font-semibold tracking-tight text-title">Context before the first tool call</h2>
        <p className="mt-1 max-w-2xl text-sm text-muted-foreground">The system prompt plus tool definitions each mode sends with every request, counted with the o200k_base tokenizer.</p>
      </div>
      <div className="grid gap-2 sm:grid-cols-3">
        <Stat label="Tools in the catalog" value={first ? fmt(first.tools) : undefined} detail={first ? `${first.services} MCP servers` : ""} />
        <Stat label="Gateway, all tools" value={first ? fmt(first.gateway) : undefined} detail="tokens in every request" />
        <Stat label="mcpfs" value={first ? fmt(first.mcpfs) : undefined} detail="tokens in every request" />
      </div>
      <Card size="sm">
        <CardContent>
          {!rows ? <Skeleton className="h-48 w-full" /> : <Table>
            <TableCaption className="text-left">Scales above two regions are measured from the servers’ tools/list output. One mcpfs mount holds about 3,700 of these tools before it reaches its 64 MiB catalog limit.</TableCaption>
            <TableHeader><TableRow>
              <TableHead>Tools</TableHead><TableHead>Servers</TableHead>
              <TableHead className="text-right">mcpfs</TableHead><TableHead className="text-right">Tool search</TableHead>
              <TableHead className="text-right">All tools</TableHead><TableHead>Fits a 200k context</TableHead>
            </TableRow></TableHeader>
            <TableBody>{rows.map(row => <TableRow key={row.scale}>
              <TableCell className="tabular-nums">{fmt(row.tools)}</TableCell>
              <TableCell className="tabular-nums">{row.services}</TableCell>
              <TableCell className="text-right tabular-nums">{fmt(row.mcpfs)}</TableCell>
              <TableCell className="text-right tabular-nums">{fmt(row.search)}</TableCell>
              <TableCell className="text-right tabular-nums">{fmt(row.gateway)}</TableCell>
              <TableCell>{row.gateway < 200_000 ?
                <Badge variant="secondary" className="bg-warning-muted text-warning"><TriangleAlertIcon /> Barely, with all tools</Badge> :
                <Badge variant="secondary" className="bg-destructive-muted text-destructive"><TriangleAlertIcon /> Not with all tools</Badge>}</TableCell>
            </TableRow>)}</TableBody>
          </Table>}
        </CardContent>
      </Card>
    </section>

    <Separator />
    <section aria-labelledby="modes" className="py-10">
      <h2 id="modes" className="text-2xl font-semibold tracking-tight text-title">Three ways to reach the same tools</h2>
      <p className="mt-1 max-w-2xl text-sm text-muted-foreground">All three modes call the same MCP servers through the mount, so only the way the model finds and calls tools changes.</p>
      <div className="mt-5 grid gap-2 sm:grid-cols-3">
        {approaches.map(({ icon: Icon, title, detail }) => <Card key={title} size="sm">
          <CardHeader><Icon className="mb-1 size-4 text-muted-foreground" /><CardTitle>{title}</CardTitle><CardDescription className="leading-relaxed">{detail}</CardDescription></CardHeader>
        </Card>)}
      </div>
    </section>

    <section aria-labelledby="tradeoffs" className="pb-10">
      <h2 id="tradeoffs" className="text-2xl font-semibold tracking-tight text-title">Benefits and trade-offs</h2>
      <Card size="sm" className="mt-5">
        <CardContent>
          <Table>
            <TableHeader><TableRow><TableHead className="w-44" /><TableHead>mcpfs</TableHead><TableHead>Gateway, tool search</TableHead><TableHead>Gateway, all tools</TableHead></TableRow></TableHeader>
            <TableBody>{comparison.map(([label, ...cells]) => <TableRow key={label}>
              <TableCell className="align-top font-semibold whitespace-normal">{label}</TableCell>
              {[0, 2, 4].map(index => <TableCell key={index} className="align-top whitespace-normal">
                <span className="flex items-start gap-1.5"><MarkIcon mark={cells[index] as Mark} /><span className="text-muted-foreground">{cells[index + 1]}</span></span>
              </TableCell>)}
            </TableRow>)}</TableBody>
          </Table>
        </CardContent>
      </Card>
      <p className="mt-4 max-w-3xl text-sm text-muted-foreground">mcpfs is a developer demo and is not production ready. It mounts only servers you trust, and a process that can run the mounted tools acts with the mount’s credentials.</p>
    </section>
  </main>;
}

function Stat({ label, value, detail }: { label: string; value?: string; detail: string }) {
  return <Card size="sm">
    <CardHeader>
      <CardDescription>{label}</CardDescription>
      {value ? <p className="text-2xl font-semibold tracking-tight text-title tabular-nums">{value}</p> : <Skeleton className="h-8 w-28" />}
      <p className="text-xs text-muted-foreground">{detail}</p>
    </CardHeader>
  </Card>;
}

function MarkIcon({ mark }: { mark: Mark }) {
  if (mark === "yes") return <CheckIcon aria-label="Strength" className="mt-0.5 size-4 shrink-0 text-success" />;
  if (mark === "no") return <TriangleAlertIcon aria-label="Weakness" className="mt-0.5 size-4 shrink-0 text-warning" />;
  return <MinusIcon aria-label="Depends" className="mt-0.5 size-4 shrink-0 text-muted-foreground" />;
}
