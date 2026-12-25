"use client";

import { Bar, BarChart, CartesianGrid, XAxis, YAxis } from "recharts";
import { ChartContainer, ChartLegend, ChartLegendContent, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@workspace/ui/components/chart";
import type { ReefCall } from "../../lib/contract";

const config = {
  server: { label: "Reef", color: "var(--chart-3)" },
  rest: { label: "Network and client", color: "var(--chart-1)" },
} satisfies ChartConfig;

/**
 * Shows one bar per request, oldest first.
 * The full height is the time that Shoal waited. The darker part is the time spent inside Reef.
 */
export function LatencyChart({ calls }: { calls: ReefCall[] }) {
  const data = calls.map((call, index) => ({
    index, name: call.namespace, server: call.serverMs ?? 0, rest: Math.max(0, call.clientMs - (call.serverMs ?? 0)),
  })).reverse();
  return (
    <ChartContainer config={config} className="aspect-auto h-48 w-full" role="img" aria-label={`Latency of the last ${calls.length} Reef requests in milliseconds`}>
      <BarChart data={data} margin={{ left: 0, right: 0, top: 8 }} accessibilityLayer={false}>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="index" hide />
        <YAxis width={64} tickLine={false} axisLine={false} tickFormatter={(value: number) => `${Math.round(value)} ms`} />
        <ChartTooltip cursor isAnimationActive={false} content={<ChartTooltipContent labelFormatter={(_, payload) => String(payload[0]?.payload?.name ?? "")} />} />
        <ChartLegend content={<ChartLegendContent />} />
        <Bar dataKey="server" stackId="time" fill="var(--color-server)" maxBarSize={20} isAnimationActive={false} />
        <Bar dataKey="rest" stackId="time" fill="var(--color-rest)" maxBarSize={20} isAnimationActive={false} />
      </BarChart>
    </ChartContainer>
  );
}
