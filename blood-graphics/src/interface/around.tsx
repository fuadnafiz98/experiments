import type { Ref } from "react"
import { Button } from "@workspace/ui/components/button"
import { DropdownMenu, DropdownMenuContent, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuTrigger } from "@workspace/ui/components/dropdown-menu"
import { ChevronDownIcon } from "@workspace/ui/components/icons"
import { Slider } from "@workspace/ui/components/slider"
import { reading, type Adjustable } from "./controls"
import { Panel } from "./panel"

type Of<Kind extends Adjustable["kind"]> = Extract<Adjustable, { kind: Kind }>
type Props<Kind extends Adjustable["kind"]> = { setting: Of<Kind>; value: number; onChange: (value: number) => void }

const pictures = import.meta.glob<string>("../previews/lab/*.webp", { eager: true, query: "?url", import: "default" })

/** An upright slider at the side of the picture: a thermometer on the left or a piston on the right. */
export function Upright({ setting, value, onChange }: Props<"range">) {
  const { min, max, step, label } = setting
  return (
    <Panel bare label={label} className="grid w-12 justify-items-center gap-1 text-xs">
      <span className="tabular-nums">{reading(setting, value)}</span>
      <div className="h-[26dvh] max-h-52">
        <Slider
          aria-label={label}
          orientation="vertical"
          data-look={setting.place === "left" ? "heat" : "load"}
          className="gauge [&>div]:min-h-0 [&>div]:w-12 [&>div]:items-center"
          min={min}
          max={max}
          step={step}
          value={[value]}
          onValueChange={(next) => onChange(Array.isArray(next) ? next[0] : next)}
        />
      </div>
      <span>{label}</span>
    </Panel>
  )
}

/** A choice that opens as a menu. */
export function Menu({ setting, value, onChange }: Props<"choice">) {
  return (
    <Panel label={setting.label} className="p-0.5">
      <DropdownMenu>
        <DropdownMenuTrigger render={<Button variant="ghost" aria-label={`${setting.label}: ${setting.options[value]}`} />}>
          {setting.options[value]}
          <ChevronDownIcon data-icon="inline-end" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" sideOffset={8} className="w-auto min-w-40">
          <DropdownMenuRadioGroup value={String(value)} onValueChange={(next) => onChange(Number(next))}>
            {setting.options.map((option, i) => <DropdownMenuRadioItem key={option} value={String(i)} className="h-9">{option}</DropdownMenuRadioItem>)}
          </DropdownMenuRadioGroup>
        </DropdownMenuContent>
      </DropdownMenu>
    </Panel>
  )
}

type StripsProps = { ref: Ref<HTMLElement>; settings: Of<"choice">[]; values: Record<string, number>; onChange: (key: string, value: number) => void }

/** Rows of pictures, one for each choice. */
export function Pictures({ ref, settings, values, onChange }: StripsProps) {
  return (
    <Panel ref={ref} label="Settings" className="mx-auto grid w-full max-w-3xl gap-0.5 p-1 sm:grid-flow-col">
      {settings.map((setting) => (
        <div key={setting.key} role="group" aria-label={setting.label} className="grid auto-cols-fr grid-flow-col">
          {setting.options.map((option, i) => {
            const chosen = values[setting.key] === i
            return (
              <Button key={option} variant="ghost" aria-pressed={chosen} className="h-auto min-w-0 flex-col gap-0 p-0.5" onClick={() => onChange(setting.key, i)}>
                <img
                  src={pictures[`../previews/lab/${setting.key}-${i}.webp`]}
                  alt=""
                  width={128}
                  height={96}
                  draggable={false}
                  className={`aspect-4/3 w-full max-w-11 rounded-lg object-cover ${chosen ? "outline-2 outline-foreground" : "opacity-70"}`}
                />
                <span className={`text-xs ${chosen ? "" : "text-muted-foreground"}`}>{option}</span>
              </Button>
            )
          })}
        </div>
      ))}
    </Panel>
  )
}
