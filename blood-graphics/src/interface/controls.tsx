import { Button } from "@workspace/ui/components/button"
import { MinusIcon, PlusIcon } from "@workspace/ui/components/icons"
import { Slider } from "@workspace/ui/components/slider"
import { ToggleGroup, ToggleGroupItem } from "@workspace/ui/components/toggle-group"
import type { Setting } from "../scenes/catalog"

type Change = (value: number) => void

export type Adjustable = Exclude<Setting, { kind: "action" }>

/** The value of a setting in words. */
export function reading(setting: Adjustable, value: number) {
  if (setting.kind === "choice") return setting.options[value]
  if (setting.kind === "toggle") return value ? "On" : "Off"
  return `${value}${setting.unit ?? ""}`
}

export function Choice({ label, options, value, onChange, className = "" }: { label: string; options: string[]; value: number; onChange: Change; className?: string }) {
  return (
    <ToggleGroup
      aria-label={label}
      variant="outline"
      spacing={1}
      className={`flex-wrap ${className}`}
      value={[String(value)]}
      onValueChange={(next) => next[0] !== undefined && onChange(Number(next[0]))}
    >
      {options.map((option, i) => <ToggleGroupItem key={option} value={String(i)} className="aria-pressed:bg-primary aria-pressed:text-primary-foreground max-md:h-9">{option}</ToggleGroupItem>)}
    </ToggleGroup>
  )
}

export function Range({ setting, value, onChange }: { setting: Extract<Setting, { kind: "range" }>; value: number; onChange: Change }) {
  const { min, max, step, label } = setting
  const nudge = (by: number) => onChange(Math.min(max, Math.max(min, +(value + by * step).toFixed(3))))
  return (
    <div className="flex w-full items-center gap-2">
      <Button variant="ghost" size="icon-lg" aria-label={`Lower ${label.toLowerCase()}`} disabled={value <= min} onClick={() => nudge(-1)}><MinusIcon /></Button>
      <Slider
        aria-label={label}
        className="[&>div]:h-9"
        min={min}
        max={max}
        step={step}
        value={[value]}
        onValueChange={(next) => onChange(Array.isArray(next) ? next[0] : next)}
      />
      <Button variant="ghost" size="icon-lg" aria-label={`Raise ${label.toLowerCase()}`} disabled={value >= max} onClick={() => nudge(1)}><PlusIcon /></Button>
    </div>
  )
}
