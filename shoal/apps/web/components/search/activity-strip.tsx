"use client";

import { Bar, BarChart, Cell, XAxis } from "recharts";
import { Button } from "@workspace/ui/components/button";
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@workspace/ui/components/chart";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import type { Facet } from "../../lib/contract";
import { formatNumber } from "../format";
import { everyMonth, monthRange } from "./describe-search";
import type { Filters } from "./use-filters";

const config = { count: { label: "Results", color: "var(--chart-3)" } } satisfies ChartConfig;
const monthName = new Intl.DateTimeFormat(undefined, { month: "short", year: "numeric", timeZone: "UTC" });
const nameOf = (month: string) => monthName.format(new Date(`${month}-01T00:00:00Z`));

/** Shows the number of results per month. A click on a month shows only that month, and the select does the same without a mouse. */
export function ActivityStrip({ facet, filters, update }: { facet: Facet | undefined; filters: Filters; update: (change: Partial<Filters>) => void }) {
  const data = everyMonth(facet?.values ?? []);
  const chosen = data.find(({ month }) => monthRange(month).from === filters.from && monthRange(month).to === filters.to)?.month;
  if (data.length < 2 && !chosen) return null;
  const choose = (month: string) => update(month && month !== chosen ? monthRange(month) : { from: "", to: "" });
  return (
    <section aria-label="Activity over time" className="flex flex-col gap-2 border-b px-4 py-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-xs text-muted-foreground">{chosen ? `Results in ${nameOf(chosen)}` : "Results per month"}</h2>
        {chosen ? <Button variant="ghost" size="xs" onClick={() => choose("")}>Show all months</Button> : (
          <NativeSelect size="sm" aria-label="Show one month" value="" onChange={(event) => choose(event.target.value)}>
            <NativeSelectOption value="">All months</NativeSelectOption>
            {data.filter(({ count }) => count > 0).reverse().map(({ month, count }) => <NativeSelectOption key={month} value={month}>{`${nameOf(month)} (${formatNumber(count)})`}</NativeSelectOption>)}
          </NativeSelect>
        )}
      </div>
      {data.length > 1 && (
        <ChartContainer config={config} className="aspect-auto h-16 w-full" role="img" aria-label={`Results per month from ${nameOf(data[0]!.month)} to ${nameOf(data.at(-1)!.month)}`}>
          <BarChart data={data} margin={{ left: 0, right: 0, top: 4, bottom: 0 }} barCategoryGap={2} accessibilityLayer={false}>
            <XAxis dataKey="month" tickLine={false} axisLine={false} height={18} interval="preserveStartEnd" minTickGap={48} tickFormatter={nameOf} />
            <ChartTooltip cursor isAnimationActive={false} content={<ChartTooltipContent labelFormatter={(_, payload) => nameOf(String(payload[0]?.payload?.month))} />} />
            <Bar dataKey="count" fill="var(--color-count)" radius={[4, 4, 0, 0]} maxBarSize={24} isAnimationActive={false} onClick={(_, index) => { const item = data[index]; if (item) choose(item.month); }}>
              {data.map(({ month }) => <Cell key={month} className="cursor-pointer" />)}
            </Bar>
          </BarChart>
        </ChartContainer>
      )}
    </section>
  );
}
