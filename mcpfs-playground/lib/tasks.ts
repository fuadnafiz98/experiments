export type Mode = "mcpfs" | "gateway" | "search";
export type Action = { tool: string; input: Record<string, unknown> } | { answer: string };
/** The offline model: a fixed policy that reads earlier tool output to pick the next step. */
type Policy = (outputs: string[]) => Action;

export type Task = {
  title: string;
  description: string;
  prompt: string;
  /** Every string must appear in the final answer (case-insensitive). */
  expected: string[];
  services: string[];
  offline: Record<Mode, Policy>;
};

const json = (text: string | undefined) => { try { return JSON.parse(text ?? ""); } catch { return {}; } };
const items = (text: string | undefined): Record<string, unknown>[] => json(text).items ?? [];
const shell = (command: string): Action => ({ tool: "shell", input: { command } });
const find = (query: string): Action => ({ tool: "search_tools", input: { query } });
const call = (name: string, input: Record<string, unknown>): Action => ({ tool: "call_tool", input: { name, arguments: input } });

function largestOpen(text: string | undefined) {
  const invoice = items(text).sort((a, b) => Number(b.amount) - Number(a.amount))[0];
  return invoice ? `The largest open invoice for Northwind Traders is ${invoice.id} for $${Number(invoice.amount).toFixed(2)}.` : "I could not find an open invoice.";
}

function briefing(incident: string | undefined, schedule: string | undefined, channel: string | undefined) {
  const record = json(incident);
  const oncall = items(schedule)[0]?.current_oncall ?? "unknown";
  const room = items(channel)[0]?.name ?? "unknown";
  return `Incident ${record.id ?? "inc_1042"} is ${record.severity ?? "unknown"} (${record.status ?? "unknown"}): ${record.title ?? ""}. ${oncall} is on call for Checkout primary. Coordinate in #${room}.`;
}

const failed = (text: string | undefined) => `${json(text).total ?? 0} production deployments of checkout failed.`;

export const tasks = {
  invoice: {
    title: "Find an open invoice",
    description: "One service. Look up a customer, then filter its invoices.",
    prompt: "Northwind Traders is behind on payments. Find their open invoice with the largest amount. Reply with the invoice ID and the amount.",
    expected: ["inv_9002", "4820"],
    services: ["payments"],
    offline: {
      mcpfs: outputs => [
        shell("search --tools invoice"),
        shell("payments/tools/search_customers --query Northwind"),
        shell(`payments/tools/list_invoices --customer ${items(outputs[1])[0]?.id ?? "unknown"} --status open`),
      ][outputs.length] ?? { answer: largestOpen(outputs[2]) },
      gateway: outputs => [
        { tool: "payments__search_customers", input: { query: "Northwind" } },
        { tool: "payments__list_invoices", input: { customer: items(outputs[0])[0]?.id, status: "open" } },
      ][outputs.length] ?? { answer: largestOpen(outputs[1]) },
      search: outputs => [
        find("customer invoices"),
        call("payments__search_customers", { query: "Northwind" }),
        call("payments__list_invoices", { customer: items(outputs[1])[0]?.id, status: "open" }),
      ][outputs.length] ?? { answer: largestOpen(outputs[2]) },
    },
  },
  incident: {
    title: "Brief an incident",
    description: "Three services. Combine an incident, an on-call schedule, and a chat channel.",
    prompt: "Write a one-line briefing for incident inc_1042: its severity, who is currently on call for the \"Checkout primary\" schedule, and the name of the chat channel for checkout on-call.",
    expected: ["SEV-2", "Mateo Alvarez", "checkout-oncall"],
    services: ["incidents", "team-chat"],
    offline: {
      mcpfs: outputs => [
        shell("search --tools oncall"),
        shell("incidents/tools/get_incident --id inc_1042"),
        shell("incidents/tools/search_oncall_schedules --query 'Checkout primary'"),
        shell("search --tools channel"),
        shell("team-chat/tools/search_channels --query checkout"),
      ][outputs.length] ?? { answer: briefing(outputs[1], outputs[2], outputs[4]) },
      gateway: outputs => [
        { tool: "incidents__get_incident", input: { id: "inc_1042" } },
        { tool: "incidents__search_oncall_schedules", input: { query: "Checkout primary" } },
        { tool: "team-chat__search_channels", input: { query: "checkout" } },
      ][outputs.length] ?? { answer: briefing(outputs[0], outputs[1], outputs[2]) },
      search: outputs => [
        find("incident oncall schedule"),
        call("incidents__get_incident", { id: "inc_1042" }),
        call("incidents__search_oncall_schedules", { query: "Checkout primary" }),
        find("chat channel"),
        call("team-chat__search_channels", { query: "checkout" }),
      ][outputs.length] ?? { answer: briefing(outputs[1], outputs[2], outputs[4]) },
    },
  },
  deployments: {
    title: "Count failed deployments",
    description: "Read a tool's options, then let the server filter instead of paging through records.",
    prompt: "How many production deployments of the checkout service have the status failed? Reply with the number.",
    expected: ["4"],
    services: ["deployments"],
    offline: {
      mcpfs: outputs => [
        shell("search --tools deployment"),
        shell("deployments/tools/list_deployments --help | grep -A1 -- '--'"),
        shell("deployments/tools/list_deployments --service checkout --environment production --status failed --limit 100 | jq .total"),
      ][outputs.length] ?? { answer: `${outputs[2]?.trim() || "0"} production deployments of checkout failed.` },
      gateway: outputs => [
        { tool: "deployments__list_deployments", input: { service: "checkout", environment: "production", status: "failed", limit: 100 } },
      ][outputs.length] ?? { answer: failed(outputs[0]) },
      search: outputs => [
        find("list deployments"),
        call("deployments__list_deployments", { service: "checkout", environment: "production", status: "failed", limit: 100 }),
      ][outputs.length] ?? { answer: failed(outputs[1]) },
    },
  },
} satisfies Record<string, Task>;

export type TaskId = keyof typeof tasks;

export function isCorrect(task: Task, answer: string) {
  const text = answer.toLowerCase().replace(/[,$]/g, "");
  return task.expected.every(value => text.includes(value.toLowerCase()));
}

export const modes: Record<Mode, { title: string; summary: string }> = {
  mcpfs: {
    title: "mcpfs",
    summary: "One shell tool. The model searches the mounted catalog and reads only the help it needs.",
  },
  gateway: {
    title: "Gateway, all tools",
    summary: "Every tool definition from every server goes into each request, as an aggregating MCP gateway does.",
  },
  search: {
    title: "Gateway, tool search",
    summary: "Two meta-tools: search the catalog, then call a tool by name. Results include full schemas.",
  },
};
