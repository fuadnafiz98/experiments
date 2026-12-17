import type { ReactNode } from "react";
import { cn } from "@workspace/ui/lib/utils";

/**
 * Small read-only views shared by the panels. The design system has no diff
 * or line-selection component, so these are plain lists styled with its
 * tokens; full diffs open in the Kumo block.
 */

export function PatchLines({ patch, maxLines = 120 }: { patch: string; maxLines?: number }) {
  const lines = patch.split("\n").filter((line) => !line.startsWith("diff --git") && !line.startsWith("index ") && !line.startsWith("--- ") && !line.startsWith("+++ "));
  const shown = lines.slice(0, maxLines);
  return (
    <pre className="overflow-x-auto rounded-lg bg-background py-1.5 font-mono text-xs leading-5" data-patch>
      {shown.map((line, index) => (
        <div
          key={index}
          className={cn(
            "px-3 whitespace-pre",
            line.startsWith("+") && "bg-success-muted",
            line.startsWith("-") && "bg-destructive-muted",
            line.startsWith("@@") && "text-muted-foreground",
          )}
        >
          {line || " "}
        </div>
      ))}
      {lines.length > maxLines && <div className="px-3 text-muted-foreground">… {lines.length - maxLines} more lines</div>}
    </pre>
  );
}

export function TextBlock({ text, label }: { text: string; label?: string }) {
  return (
    <pre aria-label={label} className="max-h-80 overflow-auto rounded-lg bg-background px-3 py-2 font-mono text-xs leading-5 whitespace-pre-wrap">
      {text}
    </pre>
  );
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="flex flex-col gap-0.5 rounded-lg bg-background px-3 py-2">
      <span className="text-xs text-muted-foreground">{label}</span>
      <span className="text-lg font-semibold text-title tabular-nums">{value}</span>
      {hint && <span className="text-xs text-faint">{hint}</span>}
    </div>
  );
}

export function Section({ title, description, actions, children }: { title: string; description?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <div className="flex flex-wrap items-end gap-2">
        <div className="min-w-0">
          <h3 className="font-semibold text-title">{title}</h3>
          {description && <p className="text-xs text-muted-foreground">{description}</p>}
        </div>
        {actions && <div className="ml-auto flex flex-wrap gap-1.5">{actions}</div>}
      </div>
      {children}
    </section>
  );
}

/** The memory tree as an indented path list, with changed paths marked. */
export function PathTree({ paths, changed }: { paths: readonly string[]; changed?: Map<string, string> }) {
  const sorted = [...paths].sort();
  let lastFolder = "";
  return (
    <ul className="flex flex-col font-mono text-xs leading-5" aria-label="Memory tree">
      {sorted.flatMap((path) => {
        const folder = path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "";
        const rows: ReactNode[] = [];
        if (folder !== lastFolder) {
          lastFolder = folder;
          if (folder) rows.push(<li key={`${folder}/`} className="pt-1 text-muted-foreground">{folder}/</li>);
        }
        const status = changed?.get(path);
        rows.push(
          <li key={path} className={cn("flex gap-2 rounded px-1", folder && "pl-4", status === "added" && "bg-success-muted", status === "modified" && "bg-warning-muted")} data-status={status}>
            <span className="truncate">{path.slice(folder ? folder.length + 1 : 0)}</span>
            {status && <span className="ml-auto text-muted-foreground">{status}</span>}
          </li>,
        );
        return rows;
      })}
    </ul>
  );
}
