import type { Dataset } from "@/lib/api"

export function deptColor(datasets: Dataset[], name: string): string {
  const departments = datasets.filter((d) => !d.memory_of)
  const i = departments.findIndex((d) => d.name === name)
  return i < 0 ? "var(--muted-foreground)" : `var(--dept-${(i % 10) + 1})`
}
