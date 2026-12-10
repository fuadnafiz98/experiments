import type { Dataset } from "@/lib/api"

/*
  One colour per department, from the dept-1 … dept-10 tokens in styles/app.css. The colour follows
  the department's position in the dataset list, so it is the same on every page. Personal memory
  datasets have no department colour.
*/
export function deptColor(datasets: Dataset[], name: string): string {
  const departments = datasets.filter((d) => !d.memory_of)
  const i = departments.findIndex((d) => d.name === name)
  return i < 0 ? "var(--muted-foreground)" : `var(--dept-${(i % 10) + 1})`
}
