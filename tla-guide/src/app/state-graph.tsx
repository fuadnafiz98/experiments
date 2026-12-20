import {Justified} from './justified';
import {useEffect, useMemo, useRef, useState} from 'react';
import {Button} from '@/components/sodium/ui/button';
import {Frame, FrameBody, FrameFooter, FrameHeader, FrameMeta, FrameStatus, FrameTitle} from '@/components/sodium/ui/frame';
import {SegmentedControl, SegmentedControlItem} from '@/components/sodium/ui/segmented-control';
import {Status} from '@/components/sodium/ui/status';
import {reducedMotion} from '@/lib/sodium/utils';

// A small breadth-first model checker for Withdraw.tla: two requests withdraw 60 from 100.
type Pc = 'check' | 'debit' | 'done';
type State = {bal: number; a: Pc; b: Pc};
type Node = {s: State; depth: number; parent: string | null; action: string};
const AMOUNT = 60;
const key = (s: State) => `${s.bal}|${s.a}|${s.b}`;

function next(s: State, atomic: boolean): [string, State][] {
  const out: [string, State][] = [];
  for (const c of ['a', 'b'] as const) {
    if (!atomic && s[c] === 'check') out.push([`Check(${c})`, {...s, [c]: s.bal >= AMOUNT ? 'debit' : 'done'}]);
    if (s[c] === 'debit') out.push([`Debit(${c})`, {...s, bal: s.bal - AMOUNT, [c]: 'done'}]);
    if (atomic && s[c] === 'check') {
      out.push([`AtomicDebit(${c})`, s.bal >= AMOUNT ? {...s, bal: s.bal - AMOUNT, [c]: 'done'} : {...s, [c]: 'done'}]);
    }
  }
  return out;
}

function explore(atomic: boolean) {
  const init: State = {bal: 100, a: 'check', b: 'check'};
  const nodes = new Map<string, Node>([[key(init), {s: init, depth: 0, parent: null, action: 'Init'}]]);
  const edges: [string, string][] = [];
  let frontier = [init];
  let bad: string | null = null;
  while (frontier.length) {
    const nextFrontier: State[] = [];
    for (const s of frontier) {
      const n = nodes.get(key(s))!;
      if (s.bal < 0 && !bad) bad = key(s);
      for (const [action, t] of next(s, atomic)) {
        edges.push([key(s), key(t)]);
        if (!nodes.has(key(t))) {
          nodes.set(key(t), {s: t, depth: n.depth + 1, parent: key(s), action});
          nextFrontier.push(t);
        }
      }
    }
    frontier = nextFrontier;
  }
  const path: string[] = [];
  for (let k = bad; k; k = nodes.get(k)!.parent) path.unshift(k);
  return {nodes, edges, bad, path};
}

const short: Record<Pc, string> = {check: 'chk', debit: 'deb', done: 'done'};
const BOX_W = 116;
const BOX_H = 48;
const ROW = 68;

export function StateGraph() {
  const [mode, setMode] = useState('split');
  const [shown, setShown] = useState(-1);
  const model = useMemo(() => explore(mode === 'atomic'), [mode]);
  const svgRef = useRef<SVGSVGElement>(null);
  const [width, setWidth] = useState(672);
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => {
    const el = svgRef.current;
    if (!el) return;
    const observer = new ResizeObserver(() => setWidth(el.clientWidth));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  useEffect(() => () => window.clearInterval(timer.current), []);

  const changeMode = (value: string) => {
    window.clearInterval(timer.current);
    setShown(-1);
    setMode(value);
  };
  const play = () => {
    window.clearInterval(timer.current);
    const last = model.path.length - 1;
    if (reducedMotion(svgRef.current)) {
      setShown(last);
      return;
    }
    let step = 0;
    setShown(0);
    timer.current = window.setInterval(() => {
      step += 1;
      setShown(step);
      if (step >= last) window.clearInterval(timer.current);
    }, 650);
  };

  const columns: string[][] = [];
  for (const [k, n] of model.nodes) (columns[n.depth] ??= []).push(k);
  const height = Math.max(240, Math.max(...columns.map(c => c.length)) * ROW + 24);
  const pos: Record<string, [number, number]> = {};
  columns.forEach((col, i) => col.forEach((k, j) => {
    const x = 16 + i * ((width - 32 - BOX_W) / Math.max(1, columns.length - 1));
    const y = (height - col.length * ROW) / 2 + j * ROW + 10;
    pos[k] = [x, y];
  }));
  const onPath = new Set(model.path.slice(0, shown + 1));
  const onEdge = new Set(model.path.slice(1, shown + 1).map((k, i) => `${model.path[i]}>${k}`));
  const steps = model.path.slice(1, Math.max(0, shown) + 1).map(k => model.nodes.get(k)!.action);

  return (
    <Frame aria-label="Withdraw state graph">
      <FrameHeader>
        <FrameTitle>Withdraw.tla</FrameTitle>
        <FrameStatus>
          {model.bad ? <Status status="fail" size="sm">Invariant violated</Status> : <Status status="ok" size="sm">Invariants hold</Status>}
        </FrameStatus>
      </FrameHeader>
      <FrameBody>
        <SegmentedControl value={mode} onValueChange={v => changeMode(String(v))} aria-label="Implementation" size="sm">
          <SegmentedControlItem value="split">Check, then update</SegmentedControlItem>
          <SegmentedControlItem value="atomic">One update</SegmentedControlItem>
        </SegmentedControl>
      </FrameBody>
      <FrameBody padding="none" className="overflow-x-auto">
        <svg ref={svgRef} role="img" aria-label={`${model.nodes.size} reachable states`} viewBox={`0 0 ${width} ${height}`} height={height} className="block w-full min-w-(--container-2xl)">
          {model.edges.map(([a, b]) => {
            const [x1, y1] = pos[a];
            const [x2, y2] = pos[b];
            const hot = onEdge.has(`${a}>${b}`);
            return (
              <path key={`${a}>${b}`} d={`M${x1 + BOX_W} ${y1 + BOX_H / 2} C${x1 + BOX_W + 28} ${y1 + BOX_H / 2} ${x2 - 28} ${y2 + BOX_H / 2} ${x2} ${y2 + BOX_H / 2}`}
                className={hot ? 'fill-transparent stroke-fail stroke-2' : 'fill-transparent stroke-line-control stroke-1'}/>
            );
          })}
          {[...model.nodes].map(([k, n]) => {
            const [x, y] = pos[k];
            const bad = n.s.bal < 0;
            const hot = onPath.has(k);
            return (
              <g key={k}>
                <title>{`${n.action}: balance ${n.s.bal}, a ${n.s.a}, b ${n.s.b}`}</title>
                <rect x={x} y={y} width={BOX_W} height={BOX_H} className={`${bad ? 'fill-fail-tint' : 'fill-page'} ${hot ? 'stroke-fail stroke-2' : 'stroke-line stroke-1'}`}/>
                <text x={x + 8} y={y + 20} className={`type-code ${bad ? 'fill-fail-text' : 'fill-text-1'}`}>{`$${n.s.bal}`}</text>
                <text x={x + 8} y={y + 38} className="type-code-sm fill-text-2">{`a:${short[n.s.a]} b:${short[n.s.b]}`}</text>
              </g>
            );
          })}
        </svg>
      </FrameBody>
      <FrameBody>
        <Justified
          className="type-body-sm text-text-2"
          text={steps.length ? steps.join(' then ') : model.bad
            ? 'Each column is one step further from the start. Two requests interleave, so one state ends at -$20.'
            : 'The check and the debit happen in one step, so nothing can run between them.'}
        />
      </FrameBody>
      <FrameFooter>
        <FrameMeta>{`${model.nodes.size} reachable states`}</FrameMeta>
        <Button size="sm" onClick={play} disabled={!model.bad}>Play shortest trace</Button>
      </FrameFooter>
    </Frame>
  );
}
