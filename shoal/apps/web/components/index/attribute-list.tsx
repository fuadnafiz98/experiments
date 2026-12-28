"use client";

import { useState } from "react";
import { Badge } from "@workspace/ui/components/badge";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { Switch } from "@workspace/ui/components/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table";
import { Tabs, TabsList, TabsTrigger } from "@workspace/ui/components/tabs";
import { changeOption, getSchema } from "../../lib/api-actions";
import type { AttributeView, SearchScope } from "../../lib/contract";
import { ErrorState, LoadingRows } from "../states";
import { errorText, useResource } from "../use-resource";
import { OperationList, useOperations } from "./operation-list";

const scopes: [SearchScope, string][] = [["messages", "Messages"], ["threads", "Threads"], ["memory", "Memory"], ["documents", "Documents"]];
const switches = [["filterable", "Filter"], ["search", "Word search"], ["fuzzy", "Typing errors"], ["regex", "Patterns"], ["glob", "Wildcards"]] as const;

export function AttributeList() {
  const [scope, setScope] = useState<SearchScope>("messages");
  const { data, error, reload } = useResource("schema", getSchema);
  const { operations, running, reload: reloadOperations } = useOperations(true, reload);
  const [problem, setProblem] = useState<string>();
  const changes = operations.filter(({ kind }) => kind === "schema");

  function change(attribute: AttributeView, option: string, value: boolean | string) {
    setProblem(undefined);
    changeOption({ scope, attribute: attribute.name, option, value }).then(() => { reloadOperations(); reload(); }, (reason: unknown) => setProblem(errorText(reason)));
  }

  if (error) return <ErrorState title="The attributes did not load" message={error} onRetry={reload} />;
  if (!data) return <LoadingRows rows={8} label="Loading attributes" />;
  const shown = data.attributes.filter((attribute) => attribute.scope === scope);
  const text = shown.filter(({ options }) => options.language !== null);
  return (
    <section aria-label="Attributes" className="flex flex-col gap-3">
      <p className="text-sm text-muted-foreground">What Reef can do with each attribute. A change builds the new index at once for all namespaces of the kind. Writes wait meanwhile, searches go on. What Shoal needs says "Yes" and cannot be switched off.</p>
      <Tabs value={scope} onValueChange={(value) => setScope(value as SearchScope)} className="max-w-full overflow-x-auto">
        <TabsList aria-label="Kind of namespace">{scopes.map(([value, label]) => <TabsTrigger key={value} value={value}>{label}</TabsTrigger>)}</TabsList>
      </Tabs>
      {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
      <OperationList operations={changes.slice(0, 2)} />
      {!shown.length ? <p className="text-sm">Nothing of this kind is indexed yet.</p> : (
        <Table>
          <TableHeader><TableRow><TableHead>Attribute</TableHead><TableHead>Type</TableHead>{switches.map(([name, label]) => <TableHead key={name}>{label}</TableHead>)}</TableRow></TableHeader>
          <TableBody>
            {shown.map((attribute) => (
              <TableRow key={attribute.name}>
                <TableCell><code>{attribute.name}</code></TableCell>
                <TableCell><code>{attribute.type}</code></TableCell>
                {switches.map(([option, label]) => (
                  <TableCell key={option}>
                    {attribute.changeable.includes(option) ? <Switch size="sm" aria-label={`${label} for ${attribute.name}`} checked={attribute.options[option]} disabled={running} onCheckedChange={(on) => change(attribute, option, on)} />
                      : attribute.options[option] ? "Yes" : <span className="text-muted-foreground">No</span>}
                  </TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {text.map((attribute) => (
        <div key={attribute.name} className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-xl bg-panel p-3 text-sm">
          <code>{attribute.name}</code>
          <label className="flex items-center gap-2">Language of the words
            <NativeSelect aria-label={`Language of ${attribute.name}`} disabled={running} value={attribute.options.language!} onChange={(event) => change(attribute, "language", event.target.value)}>
              {data.languages.map((language) => <NativeSelectOption key={language} value={language}>{language[0]!.toUpperCase() + language.slice(1)}</NativeSelectOption>)}
            </NativeSelect>
          </label>
          {attribute.changeable.includes("stemming") && <label className="flex items-center gap-2"><Switch size="sm" checked={attribute.options.stemming} disabled={running} onCheckedChange={(on) => change(attribute, "stemming", on)} />Match word forms</label>}
          {attribute.options.precision && (
            <label className="flex items-center gap-2">Precision of vectors
              <NativeSelect aria-label={`Precision of ${attribute.name}`} disabled={running} value={attribute.needsRebuild ? other(attribute.options.precision) : attribute.options.precision} onChange={(event) => change(attribute, "precision", event.target.value)}>
                <NativeSelectOption value="f32">32 bits</NativeSelectOption><NativeSelectOption value="f16">16 bits, half the space</NativeSelectOption>
              </NativeSelect>
            </label>
          )}
          {attribute.needsRebuild && <Badge variant="secondary" className="bg-warning-muted text-warning">Applied by the next rebuild</Badge>}
        </div>
      ))}
      <p className="text-sm text-muted-foreground">
        {data.encryption.active ? "Private channels and direct messages are in encrypted namespaces with your own key. Reef builds no index for them and reads every row of the asked part instead."
          : data.encryption.configured ? "A key for private channels is configured. The next rebuild moves them into encrypted namespaces." : "Private channels are not encrypted in the index. See SHOAL_PRIVATE_KEY_NAME in the README."}
      </p>
    </section>
  );
}

const other = (precision: string) => precision === "f32" ? "f16" : "f32";
