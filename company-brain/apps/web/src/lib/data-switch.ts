export type DataSet = "demo" | "worst" | "empty"

export const dataSets: { value: DataSet; label: string }[] = [
  { value: "demo", label: "Demo data" },
  { value: "worst", label: "Worst case" },
  { value: "empty", label: "Empty" },
]

function read(): DataSet {
  if (!import.meta.env.DEV) return "demo"
  const value = new URLSearchParams(window.location.search).get("data")
  return value === "worst" || value === "empty" ? value : "demo"
}

export const dataSet: DataSet = read()

export function apiUrl(path: string) {
  return dataSet === "demo" ? path : `/__${dataSet}${path}`
}

export function withDataSet(url: URL) {
  if (dataSet !== "demo" && !url.searchParams.has("data")) url.searchParams.set("data", dataSet)
  return url
}

export function switchDataSet(next: DataSet) {
  const url = new URL(window.location.href)
  if (next === "demo") url.searchParams.delete("data")
  else url.searchParams.set("data", next)
  window.location.assign(url.toString())
}
