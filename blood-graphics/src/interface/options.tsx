import { useEffect, useState } from "react"
import { Button } from "@workspace/ui/components/button"
import { Settings2Icon } from "@workspace/ui/components/icons"
import { Label } from "@workspace/ui/components/label"
import { Popover, PopoverContent, PopoverDescription, PopoverHeader, PopoverTitle, PopoverTrigger } from "@workspace/ui/components/popover"
import { Switch } from "@workspace/ui/components/switch"
import { setFeedback } from "../feedback"
import { command, listen } from "../main"
import { PALETTES, type SceneInfo } from "../scenes/catalog"
import { Choice, Range, reading, type Adjustable } from "./controls"

declare const BUILT_AT: string

const updated = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(BUILT_AT))

type Props = { info: SceneInfo; settings: Adjustable[]; values: Record<string, number>; onChange: (key: string, value: number) => void }

function Numbers() {
  const [stats, setStats] = useState({ rate: 0, simulation: 0, graphics: 0, width: 0, height: 0, detail: 1 })
  useEffect(() => listen((report) => { if (report.type === "stats") setStats(report) }), [])
  return (
    <dl className="grid grid-cols-[1fr_auto] gap-y-1 text-xs text-muted-foreground tabular-nums">
      <dt>Frame rate</dt><dd>{stats.rate ? Math.round(stats.rate) + " fps" : "Measuring"}</dd>
      <dt>Blood simulation</dt><dd>{stats.simulation.toFixed(1)} ms</dd>
      <dt>Graphics card</dt><dd>{stats.graphics ? stats.graphics.toFixed(1) + " ms" : "Not measured"}</dd>
      <dt>Resolution</dt><dd>{stats.width ? `${stats.width} × ${stats.height}` : "Measuring"}</dd>
      <dt>Detail</dt><dd>{Math.round(stats.detail * 100)}%</dd>
      <dt>Last updated</dt><dd><time dateTime={BUILT_AT}>{updated}</time></dd>
    </dl>
  )
}

/** What the scene shows, its less used settings, and the settings of the whole page. */
export function Options({ info, settings, values, onChange }: Props) {
  const [palette, setPalette] = useState(0)
  const [picture, setPicture] = useState(0)
  const [heard, setHeard] = useState(true)
  return (
    <Popover>
      <PopoverTrigger render={<Button variant="ghost" size="icon" aria-label="About and more settings" />}><Settings2Icon /></PopoverTrigger>
      <PopoverContent align="end" sideOffset={10} className="max-h-[calc(100dvh-5rem)] gap-4 overflow-y-auto p-4">
        <PopoverHeader>
          <PopoverTitle>{info.name}</PopoverTitle>
          <PopoverDescription>{info.about}</PopoverDescription>
        </PopoverHeader>
        {settings.map((setting) => setting.kind === "toggle"
          ? (
            <Label key={setting.key} className="flex justify-between">
              {setting.label}
              <Switch checked={values[setting.key] === 1} onCheckedChange={(on) => onChange(setting.key, on ? 1 : 0)} />
            </Label>
          ) : (
            <div key={setting.key} className="grid gap-1">
              <div className="flex justify-between"><span>{setting.label}</span><span className="tabular-nums">{reading(setting, values[setting.key])}</span></div>
              {setting.kind === "range"
                ? <Range setting={setting} value={values[setting.key]} onChange={(value) => onChange(setting.key, value)} />
                : <Choice label={setting.label} options={setting.options} value={values[setting.key]} onChange={(value) => onChange(setting.key, value)} />}
            </div>
          ))}
        <Label className="flex justify-between">
          Sound and vibration
          <Switch checked={heard} onCheckedChange={(on) => { setHeard(on); setFeedback(on) }} />
        </Label>
        <div className="grid gap-1">
          <span>Picture quality</span>
          <Choice label="Picture quality" options={["Automatic", "Highest"]} value={picture} onChange={(value) => { setPicture(value); command({ type: "picture", best: value === 1 }) }} />
        </div>
        <div className="grid gap-1">
          <span>Colours</span>
          <Choice label="Colours" options={PALETTES} value={palette} onChange={(value) => { setPalette(value); command({ type: "palette", value }) }} />
        </div>
        <Numbers />
      </PopoverContent>
    </Popover>
  )
}
