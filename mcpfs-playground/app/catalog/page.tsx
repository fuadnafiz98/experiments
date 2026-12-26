"use client";

import { useCallback, useEffect, useState } from "react";
import { Alert, AlertDescription } from "@workspace/ui/components/alert";
import { Badge } from "@workspace/ui/components/badge";
import { Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator } from "@workspace/ui/components/breadcrumb";
import { Button } from "@workspace/ui/components/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card";
import { CodeBlock, CodeBlockActions, CodeBlockContent, CodeBlockCopyButton, CodeBlockHeader, CodeBlockTitle } from "@workspace/ui/components/code-block";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@workspace/ui/components/empty";
import { FileIcon, FolderIcon, SearchIcon, TerminalIcon } from "@workspace/ui/components/icons";
import { Input } from "@workspace/ui/components/input";
import { Item, ItemContent, ItemGroup, ItemMedia, ItemTitle } from "@workspace/ui/components/item";
import { ScrollArea } from "@workspace/ui/components/scroll-area";
import { Tabs, TabsList, TabsTrigger } from "@workspace/ui/components/tabs";
import { MountPanel } from "../mount-panel";
import { Header } from "../navigation";
import { useHealth } from "../use-health";

type Listing = { type: "directory"; path: string; entries: { name: string; directory: boolean }[]; total: number };
type Contents = { type: "file"; path: string; executable: boolean; text: string; truncated: boolean };

export default function Catalog() {
  const health = useHealth();
  const mounted = Boolean(health.mount?.mounted);
  const [dir, setDir] = useState<Listing>();
  const [file, setFile] = useState<Contents>();
  const [query, setQuery] = useState("");
  const [scope, setScope] = useState("all");
  const [results, setResults] = useState<{ paths: string[]; total: number; query: string }>();
  const [error, setError] = useState("");

  const open = useCallback(async (path: string) => {
    setError("");
    const response = await fetch(`/api/fs?path=${encodeURIComponent(path)}`, { cache: "no-store" });
    const data = await response.json() as Listing | Contents | { error: string };
    if ("error" in data) { setError(data.error); return; }
    if (data.type === "directory") { setDir(data); setFile(undefined); }
    else setFile(data);
  }, []);

  useEffect(() => { if (mounted) void open("."); }, [mounted, open]);

  async function search(event: React.FormEvent) {
    event.preventDefault();
    if (!query.trim()) return;
    const response = await fetch(`/api/fs?search=${encodeURIComponent(query.trim())}&scope=${scope}`, { cache: "no-store" });
    const data = await response.json() as { paths: string[]; total: number } | { error: string };
    if ("error" in data) setError(data.error);
    else setResults({ ...data, query: query.trim() });
  }

  const crumbs = dir && dir.path !== "." ? dir.path.split("/") : [];
  const fileName = file?.path.split("/").at(-1) ?? "";

  return <main className="mx-auto max-w-6xl px-5 pb-12 sm:px-8">
    <Header />
    <div className="py-7 sm:py-9">
      <h1 className="text-2xl font-semibold tracking-tight text-title">Catalog</h1>
      <p className="mt-1 max-w-2xl text-sm text-muted-foreground">Browse the mount the way the mcpfs agent sees it. Every server has its own folder, and the top-level tools, resources, and skills folders merge them. Same-named tools get a server prefix, such as identity:list_users.</p>
    </div>
    <div className="grid items-start gap-4 md:grid-cols-[17rem_minmax(0,1fr)]">
      <div className="space-y-4">
        <MountPanel mount={health.mount} busy={health.busy} error={health.error} onMount={health.mountCatalog} />
        <Card size="sm">
          <CardHeader><CardTitle>Search</CardTitle><CardDescription>Runs the mount’s search command. It matches names and descriptions locally, without an MCP request.</CardDescription></CardHeader>
          <CardContent>
            <form className="space-y-3" onSubmit={search}>
              <Input aria-label="Search text" placeholder="invoice" value={query} onChange={event => setQuery(event.target.value)} disabled={!mounted} />
              <Tabs value={scope} onValueChange={value => setScope(String(value))}>
                <TabsList aria-label="Search scope" className="w-full">
                  {["all", "tools", "resources", "skills"].map(value => <TabsTrigger key={value} value={value} className="capitalize">{value}</TabsTrigger>)}
                </TabsList>
              </Tabs>
              <Button type="submit" size="sm" className="w-full" disabled={!mounted || !query.trim()}><SearchIcon /> Search</Button>
            </form>
          </CardContent>
        </Card>
      </div>
      <section aria-label="Mounted files" className="min-w-0 space-y-3">
        {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
        {!mounted ? <Empty className="bg-panel"><EmptyHeader><EmptyTitle>Mount the catalog to browse it</EmptyTitle><EmptyDescription>Mounting starts every server and takes about a second.</EmptyDescription></EmptyHeader></Empty> : <>
          {results && <Card size="sm">
            <CardHeader>
              <CardTitle>search {scope === "all" ? "" : `--${scope} `}{results.query}</CardTitle>
              <CardDescription>{results.total.toLocaleString("en-US")} {results.total === 1 ? "match" : "matches"}{results.total > results.paths.length ? `, first ${results.paths.length} shown` : ""}</CardDescription>
            </CardHeader>
            <CardContent>
              <ScrollArea className="max-h-56">
                <ul className="space-y-0.5 font-mono text-xs">
                  {results.paths.map(path => <li key={path}><button className="cursor-pointer text-left hover:underline" onClick={() => void open(path)}>{path}</button></li>)}
                </ul>
              </ScrollArea>
            </CardContent>
          </Card>}
          <div className="grid items-start gap-3 lg:grid-cols-[18rem_minmax(0,1fr)]">
            <Card size="sm">
              <CardHeader>
                <Breadcrumb>
                  <BreadcrumbList>
                    <BreadcrumbItem>{crumbs.length ? <BreadcrumbLink render={<button onClick={() => void open(".")} />}>mount</BreadcrumbLink> : <BreadcrumbPage>mount</BreadcrumbPage>}</BreadcrumbItem>
                    {crumbs.map((part, index) => <span key={index} className="contents">
                      <BreadcrumbSeparator />
                      <BreadcrumbItem>{index === crumbs.length - 1 ? <BreadcrumbPage>{part}</BreadcrumbPage> :
                        <BreadcrumbLink render={<button onClick={() => void open(crumbs.slice(0, index + 1).join("/"))} />}>{part}</BreadcrumbLink>}</BreadcrumbItem>
                    </span>)}
                  </BreadcrumbList>
                </Breadcrumb>
                {dir && <CardDescription>{dir.total.toLocaleString("en-US")} {dir.total === 1 ? "entry" : "entries"}{dir.total > dir.entries.length ? `, first ${dir.entries.length} shown` : ""}</CardDescription>}
              </CardHeader>
              <CardContent>
                <ScrollArea className="h-[28rem]">
                  <ItemGroup className="gap-0 pr-2">
                    {dir?.entries.map(entry => {
                      const path = dir.path === "." ? entry.name : `${dir.path}/${entry.name}`;
                      return <Item key={entry.name} size="xs" variant={file?.path === path ? "muted" : "default"} className="w-full text-left" render={<button onClick={() => void open(path)} />}>
                        <ItemMedia variant="icon">{entry.directory ? <FolderIcon /> : <FileIcon />}</ItemMedia>
                        <ItemContent><ItemTitle className="truncate font-mono text-xs">{entry.name}</ItemTitle></ItemContent>
                      </Item>;
                    })}
                  </ItemGroup>
                </ScrollArea>
              </CardContent>
            </Card>
            {file ? <CodeBlock size="sm" className="min-w-0">
              <CodeBlockHeader>
                <CodeBlockTitle>{file.executable ? <TerminalIcon /> : <FileIcon />}{file.path}</CodeBlockTitle>
                {file.executable && <Badge variant="secondary">Executable tool</Badge>}
                <CodeBlockActions><CodeBlockCopyButton value={file.text} /></CodeBlockActions>
              </CodeBlockHeader>
              <CodeBlockContent className="max-h-[30rem] overflow-auto" wrap>{file.text + (file.truncated ? "\n[first 64 KiB shown]" : "")}</CodeBlockContent>
              {file.executable && <p className="px-3 pb-3 text-xs text-muted-foreground">Run it from the mount with <code>{file.path} --help</code> or <code>{file.path} --option value</code>. Help text lives in the script’s comments, so reading it never calls the tool.</p>}
            </CodeBlock> : <Empty className="bg-panel"><EmptyHeader><EmptyTitle>{fileName || "Choose a file"}</EmptyTitle><EmptyDescription>Open a tool script to read its help and schema, or a skill or resource to read its contents.</EmptyDescription></EmptyHeader></Empty>}
          </div>
        </>}
      </section>
    </div>
  </main>;
}
