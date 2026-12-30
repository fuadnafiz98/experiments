import type { Ref } from "react"
import { Button } from "@workspace/ui/components/button"
import { ChevronDownIcon, ChevronUpIcon } from "@workspace/ui/components/icons"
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

const COLUMNS = ["", "grid-cols-1", "grid-cols-2", "grid-cols-3", "grid-cols-2 sm:grid-cols-4", "grid-cols-3 sm:grid-cols-5", "grid-cols-3 sm:grid-cols-6"]

/** A button for each main setting with its value. The open setting shows its choices above the buttons. */
export function Dock({ ref, className, settings, values, active, onActive, onChange }: Props) {
  const setting = settings.find((item) => item.key === active)
  const change = (value: number) => setting && onChange(setting.key, value)
  return (
    <section ref={ref} aria-label="Settings" className={`mx-auto grid w-full max-w-3xl gap-2 p-2 ${className}`}>
      {setting && (
        <div id="choices" role="group" aria-label={setting.label} className="grid justify-items-center gap-1 px-1 pt-1">
          <h2 className="text-xs text-muted-foreground">{setting.kind === "range" ? "Change" : "Choose"} {setting.label.toLowerCase()}</h2>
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
      <div className={`grid gap-1 sm:gap-1.5 ${COLUMNS[Math.min(settings.length, 6)]}`}>
        {settings.map((item) => {
          const open = item.key === active
          return (
            <Button
              key={item.key}
              variant="outline"
              className={`h-12 min-w-0 justify-between gap-0.5 px-1.5 sm:px-2.5 ${open ? "border-foreground dark:border-foreground" : ""}`}
              aria-expanded={open}
              aria-controls="choices"
              onClick={() => onActive(open ? null : item.key)}
            >
              <span className="grid min-w-0 text-left">
                <span className="truncate text-xs text-muted-foreground">{item.label}</span>
                <span className="truncate tabular-nums">{reading(item, values[item.key])}</span>
              </span>
              {open ? <ChevronDownIcon /> : <ChevronUpIcon />}
            </Button>
          )
        })}
      </div>
    </section>
  )
}
