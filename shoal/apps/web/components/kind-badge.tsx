import { Badge } from "@workspace/ui/components/badge";
import { BadgeCheckIcon, CircleAlertIcon, CircleCheckIcon, CircleHelpIcon, SparklesIcon } from "@workspace/ui/components/icons";
import type { MemoryRecord } from "../lib/contract";

export type Kind = MemoryRecord["kind"];
export type Status = MemoryRecord["status"];

export const kinds: Record<Kind, { label: string; plural: string; icon: typeof BadgeCheckIcon; tone: string }> = {
  decision: { label: "Decision", plural: "Decisions", icon: BadgeCheckIcon, tone: "bg-primary text-primary-foreground" },
  problem: { label: "Problem", plural: "Problems", icon: CircleAlertIcon, tone: "bg-destructive-muted text-destructive" },
  solution: { label: "Solution", plural: "Solutions", icon: CircleCheckIcon, tone: "bg-success-muted text-success" },
  question: { label: "Question", plural: "Questions", icon: CircleHelpIcon, tone: "bg-warning-muted text-warning" },
  idea: { label: "Idea", plural: "Ideas", icon: SparklesIcon, tone: "bg-secondary text-secondary-foreground" },
};

export const isKind = (value: string | null): value is Kind => value !== null && value in kinds;

export function KindBadge({ kind }: { kind: Kind }) {
  const { label, icon: Icon, tone } = kinds[kind];
  return <Badge variant="secondary" className={tone}><Icon aria-hidden="true" />{label}</Badge>;
}

export const statuses: Record<Status, string> = { open: "Open", resolved: "Resolved", superseded: "Superseded" };

export function StatusBadge({ status }: { status: Status }) {
  return <Badge variant="outline" className={status === "open" ? undefined : "text-muted-foreground"}>{statuses[status]}</Badge>;
}
