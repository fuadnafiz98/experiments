"use client";

import { useState } from "react";
import { Button } from "@workspace/ui/components/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@workspace/ui/components/dropdown-menu";
import { Field, FieldContent, FieldDescription, FieldLabel } from "@workspace/ui/components/field";
import { DownloadIcon, SettingsIcon } from "@workspace/ui/components/icons";
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from "@workspace/ui/components/popover";
import { Switch } from "@workspace/ui/components/switch";
import { exportSearch } from "../../lib/api";
import type { SearchRequest } from "../../lib/contract";
import { formatNumber, plural } from "../format";
import { errorText } from "../use-resource";
import type { Filters } from "./use-filters";

export function SearchOptions({ filters, update }: { filters: Filters; update: (change: Partial<Filters>) => void }) {
  return (
    <Popover>
      <PopoverTrigger render={<Button variant="outline" size="sm" />}><SettingsIcon />Options</PopoverTrigger>
      <PopoverContent align="end" className="w-80 gap-4 p-4">
        <PopoverTitle>Search options</PopoverTitle>
        {filters.scope === "messages" && (
          <Field orientation="horizontal">
            <FieldContent>
              <FieldLabel htmlFor="one-per-thread">One result per thread</FieldLabel>
              <FieldDescription>Shows the best message of each thread and how many more it has.</FieldDescription>
            </FieldContent>
            <Switch id="one-per-thread" checked={filters.perThread} onCheckedChange={(perThread) => update({ perThread })} />
          </Field>
        )}
        <Field orientation="horizontal">
          <FieldContent>
            <FieldLabel htmlFor="rerank">Rerank the best results</FieldLabel>
            <FieldDescription>Reef compares the best 50 with your words once more. Only when sorted by most relevant. The time it takes is shown.</FieldDescription>
          </FieldContent>
          <Switch id="rerank" checked={filters.rerank} onCheckedChange={(rerank) => update({ rerank })} />
        </Field>
      </PopoverContent>
    </Popover>
  );
}

/** Saves all results of the search, not only the ones on the page. */
export function ExportMenu({ request, onNotice }: { request: SearchRequest; onNotice: (text: string, failed?: boolean) => void }) {
  const [busy, setBusy] = useState(false);

  async function save(format: "csv" | "json") {
    setBusy(true);
    onNotice("");
    try {
      const { file, name, rows, truncated } = await exportSearch({ ...request, format });
      const link = document.createElement("a");
      link.href = URL.createObjectURL(file);
      link.download = name;
      link.click();
      // The browser needs the address until it has begun to save.
      setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
      onNotice(truncated ? `The file has the first ${formatNumber(rows)} results. Add filters to export the others.` : `Exported ${plural(rows, "result")}.`);
    } catch (error) {
      onNotice(`The export failed. ${errorText(error)}`, true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger render={<Button variant="outline" size="sm" disabled={busy} />}><DownloadIcon />{busy ? "Exporting…" : "Export"}</DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem onClick={() => void save("csv")}>As CSV</DropdownMenuItem>
        <DropdownMenuItem onClick={() => void save("json")}>As JSON</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
