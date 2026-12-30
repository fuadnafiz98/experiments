"use client";

import { Alert, AlertDescription } from "@workspace/ui/components/alert";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card";
import { FolderIcon } from "@workspace/ui/components/icons";
import { Spinner } from "@workspace/ui/components/spinner";
import { Tabs, TabsList, TabsTrigger } from "@workspace/ui/components/tabs";
import { useState } from "react";
import type { MountState } from "./use-health";

const sizes = [
  { scale: 1, label: "1 region", detail: "53 servers · 1,853 tools" },
  { scale: 2, label: "2 regions", detail: "106 servers · 3,706 tools" },
];

export function MountPanel({ mount, busy, error, onMount }: { mount?: MountState; busy: boolean; error: string; onMount: (scale: number) => void }) {
  const [scale, setScale] = useState(mount?.scale ?? 1);
  const current = mount?.mounted ? mount.scale : null;
  const selected = sizes.find(size => size.scale === scale) ?? sizes[0];
  return <Card size="sm">
    <CardHeader>
      <CardTitle>Catalog mount</CardTitle>
      <CardDescription>Each server is a local stdio MCP process. mcpfs mounts them all at one path.</CardDescription>
    </CardHeader>
    <CardContent className="space-y-3">
      <Tabs value={String(scale)} onValueChange={value => setScale(Number(value))}>
        <TabsList aria-label="Catalog size" className="w-full">
          {sizes.map(size => <TabsTrigger key={size.scale} value={String(size.scale)}>{size.label}</TabsTrigger>)}
        </TabsList>
      </Tabs>
      <p className="text-xs text-muted-foreground">{selected.detail}</p>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={busy || !mount?.driverReady || current === scale} onClick={() => onMount(scale)}>
          {busy ? <Spinner /> : <FolderIcon />} {current && current !== scale ? "Remount" : "Mount catalog"}
        </Button>
        <Badge variant="secondary" aria-live="polite" className={current ? "bg-success-muted text-success" : undefined}>
          {busy ? "Mounting" : current ? `Mounted · ${sizes.find(size => size.scale === current)?.label}` : "Not mounted"}
        </Badge>
      </div>
      {mount && !mount.driverReady && <Alert><AlertDescription>mcpfs is not built yet. Run <code>npm run setup</code> in the project folder.</AlertDescription></Alert>}
      {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
    </CardContent>
  </Card>;
}
