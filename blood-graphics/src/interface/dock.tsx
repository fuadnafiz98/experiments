import type { Ref } from "react"
import { ToggleGroup, ToggleGroupItem } from "@workspace/ui/components/toggle-group"
import { Choice, Range, reading, type Adjustable } from "./controls"

type Props = {
  ref: Ref<HTMLElement>
  className: string
  settings: Adjustable[]
  values: Record<string, number>
  active: string | null
  onActive: (key: string | null) => void
  onChange: (key: string, value: number) => void
}

/** All main settings with their values, and the one that is being changed above them. */
export function Dock({ ref, className, settings, values, active, onActive, onChange }: Props) {
  const setting = settings.find((item) => item.key === active)
  const change = (value: number) => setting && onChange(setting.key, value)
  return (
    <section ref={ref} aria-label="Settings" className={`mx-auto grid w-full max-w-2xl gap-1 p-1.5 ${className}`}>
      {setting && (
        <div className="flex min-h-11 items-center justify-center px-1">
          {setting.kind === "range"
            ? <Range setting={setting} value={values[setting.key]} onChange={change} />
            : <Choice
                label={setting.label}
                options={setting.kind === "toggle" ? ["Off", "On"] : setting.options}
                value={values[setting.key]}
                onChange={change}
                className="justify-center"
              />}
        </div>
      )}
      <ToggleGroup
        aria-label="Setting to change"
        spacing={1}
        className="w-full max-w-full overflow-x-auto overscroll-x-contain"
        value={active ? [active] : []}
        onValueChange={(next) => onActive(next[0] ? String(next[0]) : null)}
      >
        {settings.map((item) => (
          <ToggleGroupItem key={item.key} value={item.key} className="h-12 grow flex-col gap-0 px-2 max-md:px-1.5">
            <span className="text-xs text-muted-foreground">{item.label}</span>
            <span className="tabular-nums">{reading(item, values[item.key])}</span>
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
    </section>
  )
}
