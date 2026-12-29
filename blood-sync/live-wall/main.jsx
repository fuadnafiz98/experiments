import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Area, AreaChart, ReferenceLine, XAxis, YAxis } from 'recharts'
import { Badge } from '@workspace/ui/components/badge'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@workspace/ui/components/card'
import { ChartContainer, ChartTooltip, ChartTooltipContent } from '@workspace/ui/components/chart'
import { Progress } from '@workspace/ui/components/progress'
import './style.css'
import { Screen, samples, totals } from './screens.js'

const query = new URLSearchParams(location.search)
const number = (name, fallback) => Number(query.get(name) ?? fallback)
const format = new Intl.NumberFormat('en')

function useStats() {
  const [history, append] = useState([])
  useEffect(() => {
    const source = new EventSource('/api/stats')
    source.onmessage = event => append(old => [...old.slice(-119), JSON.parse(event.data)])
    return () => source.close()
  }, [])
  return history
}

function Metric({ title, value, unit, note, history, field, max, target, badge, share }) {
  return (
    <Card size="sm" className="min-w-0 flex-1">
      <CardHeader>
        <CardDescription className="truncate">{title}</CardDescription>
        <CardTitle className="tabular-nums tracking-tight group-data-[size=sm]/card:text-2xl">{value}<span className="pl-1 text-sm text-muted-foreground">{unit}</span></CardTitle>
        {badge && <CardAction>{badge}</CardAction>}
      </CardHeader>
      <CardContent className="flex flex-1 flex-col justify-end gap-2">
        {share != null && <Progress value={share} aria-label={title} />}
        <ChartContainer config={{ [field]: { label: title, color: 'var(--chart-4)' } }} className="aspect-auto h-12 w-full">
          <AreaChart data={history} margin={{ top: 4, right: 0, bottom: 0, left: 0 }}>
            <XAxis dataKey="at" hide />
            <YAxis hide domain={[0, max ?? 'auto']} allowDataOverflow />
            <ChartTooltip content={<ChartTooltipContent hideLabel />} />
            {target && <ReferenceLine y={target} stroke="var(--warning)" strokeDasharray="4 4" />}
            <Area dataKey={field} type="linear" stroke={`var(--color-${field})`} strokeWidth={2} fill={`var(--color-${field})`} fillOpacity={0.12} isAnimationActive={false} />
          </AreaChart>
        </ChartContainer>
        <p className="truncate text-xs text-muted-foreground">{note}</p>
      </CardContent>
    </Card>
  )
}

function Monitor() {
  const history = useStats()
  const now = history.at(-1)
  if (!now) return null
  const within = now.paintP95 < 100
  return (
    <section className="flex h-screen flex-col gap-3 bg-background p-4">
      <header className="flex items-baseline gap-3">
        <h1 className="text-lg font-semibold whitespace-nowrap text-title">Blood Sync live wall</h1>
        <p className="text-sm text-muted-foreground">{now.instance}</p>
      </header>
      <div className="flex min-h-0 flex-1 gap-3">
        <Metric title="CPU" value={now.cpu.toFixed(0)} unit="%" share={now.cpu} history={history} field="cpu" max={100} note="Kernel network time included" />
        <Metric title="Memory" value={now.memory.toFixed(0)} unit={`MiB of ${format.format(now.memoryLimit)}`} share={now.memory / now.memoryLimit * 100} history={history} field="memory" max={256} note="Whole instance, with kernel sockets" />
        <Metric title="Messages delivered" value={format.format(now.deliveries)} unit="per second" history={history} field="deliveries" note={`${now.megabits.toFixed(0)} Mbit/s, ${format.format(now.commits)} saved edits/s`} />
        <Metric title="Connected people" value={format.format(now.people)} history={history} field="people" note={`${format.format(now.interactive)} interactive, ${format.format(now.people - now.interactive)} watching`} />
        <Metric title="Paint delay, p95" value={now.paintP95.toFixed(0)} unit="ms" history={history} field="paintP95" max={150} target={100}
          badge={<Badge variant="secondary" className={within ? 'bg-success-muted text-success' : 'bg-warning-muted text-warning'}>{within ? 'Under 100 ms' : 'Over 100 ms'}</Badge>}
          note="From click, through disk, to screen" />
      </div>
    </section>
  )
}

function Tile({ screen, label }) {
  const canvas = useRef(null)
  const size = number('tile', 160)
  useEffect(() => {
    const read = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim()
    const tones = {
      surface: read('--panel'),
      inks: [null, read('--chart-1'), read('--chart-2'), read('--chart-4')],
      peer: read('--chart-3'),
      live: read('--success'),
    }
    let frame
    let drawn = 0
    const paint = time => {
      if (time - drawn > (size < 100 ? 62 : 30)) {
        screen.draw(canvas.current, tones)
        drawn = time
      }
      frame = requestAnimationFrame(paint)
    }
    frame = requestAnimationFrame(paint)
    return () => cancelAnimationFrame(frame)
  }, [screen])
  return (
    <figure className="flex min-w-0 flex-col gap-1">
      <canvas ref={canvas} width={size} height={size * 10 / 16} data-person={screen.person.id}
        className="w-full cursor-pointer touch-none rounded-lg"
        aria-label={`Screen of person ${screen.person.id + 1}, drawing ${screen.person.screen + 1}`}
        onPointerDown={event => screen.point(event, true)}
        onPointerMove={event => screen.point(event, event.buttons === 1)}
        onPointerUp={() => { screen.last = null }} />
      {label && <figcaption className="text-xs text-muted-foreground">Person {screen.person.id + 1}{screen.person.id === number('hand', -1) && ', moved by a real mouse'}</figcaption>}
    </figure>
  )
}

function Wall() {
  const [screens, show] = useState([])
  useEffect(() => {
    let report
    const socket = new WebSocket(`${location.origin.replace('http', 'ws')}/paint`)
    const commit = (...stroke) => { if (socket.readyState === 1) socket.send(JSON.stringify({ stroke })) }
    socket.onopen = async () => {
      const { edge, people } = await (await fetch(`/api/people?from=${number('from', 0)}&count=${number('count', 12)}`)).json()
      show(people.map(person => new Screen(person, edge, commit)))
      report = setInterval(() => {
        socket.send(JSON.stringify({ samples: { cursor: samples.cursor.splice(0), paint: samples.paint.splice(0) }, totals }))
      }, 500)
    }
    return () => { clearInterval(report); socket.close() }
  }, [])
  const first = number('from', 0) + 1
  return (
    <section className="flex min-h-screen flex-col gap-2 bg-background p-3">
      <header className="flex items-baseline justify-between text-sm">
        <h2 className="font-medium text-title">People {first} to {first + number('count', 12) - 1}</h2>
        <p className="text-muted-foreground">Every screen has its own connection</p>
      </header>
      <div className="grid gap-1.5" style={{ gridTemplateColumns: `repeat(${number('columns', 4)}, minmax(0, 1fr))` }}>
        {screens.map(screen => <Tile key={screen.person.id} screen={screen} label={query.has('labels')} />)}
      </div>
    </section>
  )
}

createRoot(document.getElementById('root')).render(query.get('view') === 'monitor' ? <Monitor /> : <Wall />)
