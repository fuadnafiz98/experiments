import { ToggleGroup, ToggleGroupItem } from "@workspace/ui/components/toggle-group"

import { dataSet, dataSets, switchDataSet, type DataSet } from "@/lib/data-switch"

/* Development-only switch between the demo, worst-case and empty backends. */
export function DataSwitch() {
  return (
    <div className="fixed right-3 bottom-3 z-50 rounded-lg bg-background p-1 ring-1 ring-border">
      <ToggleGroup
        size="sm"
        spacing={0}
        value={[dataSet]}
        onValueChange={(value) => value[0] && value[0] !== dataSet && switchDataSet(value[0] as DataSet)}
        aria-label="Data for UI testing"
      >
        {dataSets.map((d) => (
          <ToggleGroupItem key={d.value} value={d.value}>
            {d.label}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
    </div>
  )
}
