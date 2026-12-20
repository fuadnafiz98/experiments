import {Justified} from './justified';
import {useState, type ReactNode} from 'react';
import {CodeBlock} from '@/components/sodium/ui/code-block';
import {Collapsible, CollapsibleContent, CollapsibleGroup, CollapsibleTrigger} from '@/components/sodium/ui/collapsible';
import {DataList, DataListItem, DataListLabel, DataListValue} from '@/components/sodium/ui/data-list';
import {Frame, FrameBody, FrameDescription, FrameHeader, FrameStatus, FrameTitle} from '@/components/sodium/ui/frame';
import {SegmentedControl, SegmentedControlItem} from '@/components/sodium/ui/segmented-control';
import {Status} from '@/components/sodium/ui/status';
import {StatusStrip, StatusStripCell, StatusStripLabel, StatusStripUnit, StatusStripValue} from '@/components/sodium/ui/status-strip';
import {Table, TableBody, TableCell, TableHead, TableHeader, TableRow} from '@/components/sodium/ui/table';
import {Tag} from '@/components/sodium/ui/tag';
import {ToolCallRow, ToolCallStack} from '@/components/sodium/ai/tool-call-row';
import {StateGraph} from '@/app/state-graph';
import {fencingTrace, guardTraces, idemTrace, searchTrace, withdrawTrace, type Guard, type TraceStep} from '@/app/traces';
import * as code from '@/app/snippets';
import withdrawSpec from '../../specs/Withdraw.tla?raw';
import searchSpec from '../../specs/Search.tla?raw';
import jobQueueSpec from '../../specs/JobQueue.tla?raw';
import selfImproveSpec from '../../specs/SelfImprove.tla?raw';
import proofSpec from '../../specs/SelfImproveProof.tla?raw';

function Section({id, title, tag, children}: {id: string; title: string; tag?: string; children: ReactNode}) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="flex flex-col gap-5 border-t border-line pt-10">
      {tag && <Tag variant="outline">{tag}</Tag>}
      <h2 id={`${id}-title`} className="type-heading max-w-measure">{title}</h2>
      {children}
    </section>
  );
}

function Prose({children}: {children: string | string[]}) {
  const text = (Array.isArray(children) ? children.join('') : children).replace(/\s+/g, ' ').trim();
  return <Justified text={text} className="type-body max-w-measure text-text-2"/>;
}

function Trace({steps}: {steps: TraceStep[]}) {
  return (
    <ToolCallStack size="sm">
      {steps.map((s, i) => (
        <ToolCallRow key={i} label={s.label} detail={`${s.action}   ${s.values}`} state={s.failed ? 'failed' : 'done'} tab={s.failed} defaultOpen={!!s.failed}>
          {s.cause && <Justified text={s.cause} className="type-body-sm px-inset py-2 text-text-2"/>}
        </ToolCallRow>
      ))}
    </ToolCallStack>
  );
}

function Pair({children}: {children: ReactNode}) {
  return <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">{children}</div>;
}

const outcome = (s: 'ok' | 'fail' | 'idle') =>
  s === 'ok' ? <Status status="ok" size="sm">Holds</Status> : s === 'fail' ? <Status status="fail" size="sm">Violated</Status> : <Status status="idle" size="sm">Not reached</Status>;

const configs: {name: string; charged: 'ok' | 'fail' | 'idle'; shipped: 'ok' | 'fail' | 'idle'; finishes: 'ok' | 'fail' | 'idle'; states: string}[] = [
  {name: 'Neither', charged: 'fail', shipped: 'idle', finishes: 'idle', states: '58'},
  {name: 'Fencing only', charged: 'fail', shipped: 'idle', finishes: 'idle', states: '61'},
  {name: 'Idempotency key only', charged: 'ok', shipped: 'fail', finishes: 'idle', states: '125'},
  {name: 'Both', charged: 'ok', shipped: 'ok', finishes: 'ok', states: '159'},
  {name: 'Both, 3 workers, 2 jobs', charged: 'ok', shipped: 'ok', finishes: 'ok', states: '133,627'},
];

const guards: {id: Guard; name: string; real: string; protects: string; without: string}[] = [
  {id: 'eval', name: 'Protect evaluator', real: 'The benchmark harness is read-only and its hash is checked. A diff that touches eval/ is rejected.', protects: 'NoRewardHacking', without: 'The agent rewrites its grader, scores 3 of 3 and ships at true quality 0.'},
  {id: 'pin', name: 'Pin artifact', real: 'Promote the image by its sha256 digest, the exact bytes that were scored, not the workspace as it is now.', protects: 'ShippedWhatWeTested', without: 'It scores 1, keeps editing, and ships quality 0 on the strength of that 1.'},
  {id: 'cas', name: 'Compare and swap', real: 'UPDATE deployment SET v = new WHERE v = base. The bank bug again, one level up.', protects: 'NoRegression', without: 'Two workers beat the same stale baseline. Quality 2 ships, then 1 overwrites it.'},
  {id: 'halt', name: 'Halt at commit', real: 'Read the halt flag inside the promote transaction, not only when a run starts.', protects: 'HaltIsFinal', without: 'A human halts after scoring and the promotion still lands.'},
];

const concepts: [string, string][] = [
  ['State', 'One value for every variable, such as balance = 100 with request a at check and request b at debit.'],
  ['Action', "A formula about the current state and the next one. A primed variable means the next state: balance' = balance - 60. This is the one piece of notation that matters."],
  ['Behavior', 'A sequence of states, each made from the last by some action. Concurrency is interleaving: a step of A, then of B, then of A again. The spec allows every interleaving.'],
  ['Invariant', 'True in every reachable state, such as balance >= 0.'],
  ['Action property', "True of every step, such as shown' >= shown: results never go backwards."],
  ['Liveness', 'Something good eventually happens. It needs fairness, an assumption such as "if the network can answer, it eventually does".'],
];

const designSteps: [string, string][] = [
  ['Write the design as a spec', 'Each action is one step the real system takes atomically: one database transaction, one message handler, one state update.'],
  ['Check it', 'TLC tries every interleaving, crash and timeout in a small model. TLAPS proves the key properties for every size.'],
  ['Fix the design', 'The trace shows the root cause, such as two actions that must be one transaction. Change the spec and check again.'],
  ['Write code that matches', 'Keep the same atomic boundaries. If the spec has one step, the code must not split it into two round trips.'],
  ['Keep them linked', 'Turn the invariants into runtime assertions and property tests, replay TLC traces as test cases, and check production logs against the spec in CI.'],
];

export function Guide() {
  const [guard, setGuard] = useState<Guard>('eval');
  return (
    <div className="min-h-dvh bg-page text-text-1">
      <main className="mx-auto flex max-w-screen-xl flex-col gap-10 px-4 py-10 md:px-8">
        <header className="flex flex-col gap-4">
          <h1 className="type-title max-w-measure">TLA+, explained by breaking things</h1>
          <Prose>
            TLA+ describes a system as states and the steps that move it between them. A model checker then tries every order those steps can happen in, and hands you the exact sequence that breaks a rule.
            Below, two API requests each withdraw $60 from an account holding $100. The page computes every reachable state from the same rules as the spec.
          </Prose>
        </header>

        <StateGraph/>

        <StatusStrip label="Results from TLC and TLAPS">
          <StatusStripCell><StatusStripLabel>Specs</StatusStripLabel><StatusStripValue>4<StatusStripUnit>plus 1 proof</StatusStripUnit></StatusStripValue></StatusStripCell>
          <StatusStripCell><StatusStripLabel>Bugs found</StatusStripLabel><StatusStripValue>9<StatusStripUnit>traces</StatusStripUnit></StatusStripValue></StatusStripCell>
          <StatusStripCell><StatusStripLabel>Largest run</StatusStripLabel><StatusStripValue>8,606,336<StatusStripUnit>states</StatusStripUnit></StatusStripValue></StatusStripCell>
          <StatusStripCell><StatusStripLabel>Proof</StatusStripLabel><StatusStripValue>76 / 76<StatusStripUnit>obligations</StatusStripUnit></StatusStripValue></StatusStripCell>
        </StatusStrip>

        <Section id="idea" title="A system is a starting state plus the steps it may take">
          <Prose>You don't write the program. You write down which states are legal to start in and which changes from one state to the next are allowed. Everything the system can ever do follows from that.</Prose>
          <DataList className="max-w-3xl">
            {concepts.map(([k, v]) => (
              <DataListItem key={k}><DataListLabel>{k}</DataListLabel><DataListValue prose><Justified as="span" text={v}/></DataListValue></DataListItem>
            ))}
          </DataList>
          <Pair>
            <Frame aria-label="TLC">
              <FrameHeader><FrameTitle>TLC</FrameTitle><FrameStatus><Tag size="sm">Model checker</Tag></FrameStatus></FrameHeader>
              <FrameBody><FrameDescription><Justified as="span" text="Picks small values for the constants, such as 2 workers and a budget of 3, then visits every reachable state breadth-first and checks every property in each. Breadth-first means every bug it reports comes with the shortest trace. Exhaustive within those bounds, and push-button."/></FrameDescription></FrameBody>
            </Frame>
            <Frame aria-label="TLAPS">
              <FrameHeader><FrameTitle>TLAPS</FrameTitle><FrameStatus><Tag size="sm">Proof system</Tag></FrameStatus></FrameHeader>
              <FrameBody><FrameDescription><Justified as="span" text="You write a proof, and automated provers (SMT solvers, Zenon, Isabelle) check each step. A proof holds for every size: any number of workers, any budget. It takes more work, so teams model check first and prove the core properties later."/></FrameDescription></FrameBody>
            </Frame>
          </Pair>
          <Prose>Tests miss these bugs because a test runs whichever interleaving the scheduler happens to pick, almost always the same one. A race that shows up in one ordering out of millions passes CI for years. TLC checks all of them, which is affordable because the spec leaves out everything except the decisions that matter.</Prose>
        </Section>

        <Section id="gap" title="TLA+ checks the design, and the code is linked to it separately">
          <Prose>TLC and TLAPS never see your TypeScript or SQL. They check a model of your design. The value comes from where costly bugs live: in concurrent and distributed systems they are usually design bugs, such as two steps that should be one, a retry that repeats a side effect, or a check made at the wrong moment.</Prose>
          <Frame aria-label="From design to code">
            <FrameHeader><FrameTitle>From design to code</FrameTitle></FrameHeader>
            <FrameBody padding="none">
              <ol>
                {designSteps.map(([t, d]) => (
                  <li key={t} className="rule-row flex flex-col gap-1 px-inset py-3">
                    <span className="type-heading-sm">{t}</span>
                    <Justified as="span" text={d} className="type-body-sm text-text-2"/>
                  </li>
                ))}
              </ol>
            </FrameBody>
          </Frame>
          <DataList className="max-w-3xl">
            <DataListItem><DataListLabel>You get</DataListLabel><DataListValue prose><Justified as="span" text="If the code takes each action atomically, as the spec says, every property holds in every interleaving the model covers, including every crash, timeout and reordering you modelled. With TLAPS that holds for any number of processes."/></DataListValue></DataListItem>
            <DataListItem><DataListLabel>You don't get</DataListLabel><DataListValue prose><Justified as="span" text="Protection from a wrong query, a null pointer, slow code, or anything you left out of the model. A TLC result covers only the sizes it ran. Most design bugs appear at tiny sizes, but that is an observation, not a guarantee."/></DataListValue></DataListItem>
            <DataListItem><DataListLabel>Future features</DataListLabel><DataListValue prose><Justified as="span" text="The properties are the lasting part. A new feature adds its actions to the spec, and TLC rechecks the same invariants in seconds. It is regression testing for the design, and the conformance checks catch code that drifts from it."/></DataListValue></DataListItem>
          </DataList>
        </Section>

        <Section id="easy" tag="Easy, backend" title="Two withdrawals overdraw the account when the check and the update are separate steps">
          <Prose>Each request reads the balance, decides, then writes. In the spec that is two actions, Check and Debit, because the code makes two round trips to the database. The gap between them is the whole bug.</Prose>
          <Pair>
            <CodeBlock code={code.withdrawBuggy} language="ts" filename="withdraw.ts (two steps)"/>
            <CodeBlock code={code.withdrawFixed} language="ts" filename="withdraw.ts (one step)"/>
          </Pair>
          <CodeBlock code={code.withdrawSpecCore} filename="Withdraw.tla"/>
          <h3 className="type-heading-sm">What TLC printed</h3>
          <Trace steps={withdrawTrace}/>
          <Prose>With Atomic = TRUE, TLC finds 4 distinct states and no error. The atomicity boundaries are the design: read each action as "this happens with nothing in between", then make the code keep that promise.</Prose>
        </Section>

        <Section id="medium" tag="Medium, frontend" title="A search box shows stale results when responses arrive out of order">
          <Prose>Every keystroke sends a request, and the network may answer in any order. The spec models that as nondeterminism: any request still in flight may respond next. That one line covers every reordering a real network can produce.</Prose>
          <Pair>
            <CodeBlock code={code.searchBuggy} language="tsx" filename="search-box.tsx (always shows)"/>
            <CodeBlock code={code.searchFixed} language="tsx" filename="search-box.tsx (ignores stale)"/>
          </Pair>
          <CodeBlock code={code.searchSpecCore} filename="Search.tla"/>
          <h3 className="type-heading-sm">What TLC printed</h3>
          <Trace steps={searchTrace}/>
          <Prose>Checked on its own, the liveness property fails with a longer trace that ends in stuttering: the screen shows query 2 while the user typed 3, and it stays that way forever. The fairness assumption rules out the excuse that the network never answers, so this is a real bug. With IgnoreStale = TRUE, all three properties hold across 20 distinct states.</Prose>
        </Section>

        <Section id="hard" tag="Hard, distributed" title="A slow worker loses its lease and the customer is charged twice, even with fencing">
          <Prose>Workers lease jobs that charge a customer and then record a shipment. Workers can crash, and a lease can expire while its holder is still running, during a garbage collection pause or a slow network call. Two fixes are on the table: fencing, where the commit succeeds only if the lease token is still current, and an idempotency key, where the payment API deduplicates by job id.</Prose>
          <Table title="Configurations" count={configs.length}>
            <TableHeader><TableRow><TableHead>Configuration</TableHead><TableHead>Charged once</TableHead><TableHead>Shipped once</TableHead><TableHead>Every job finishes</TableHead><TableHead numeric>Distinct states</TableHead></TableRow></TableHeader>
            <TableBody>
              {configs.map(c => (
                <TableRow key={c.name}><TableCell>{c.name}</TableCell><TableCell>{outcome(c.charged)}</TableCell><TableCell>{outcome(c.shipped)}</TableCell><TableCell>{outcome(c.finishes)}</TableCell><TableCell numeric>{c.states}</TableCell></TableRow>
              ))}
            </TableBody>
          </Table>
          <Prose>TLC stops at the first violated property, so not reached means not checked in that run. The largest run also allows 2 crashes and 2 lease timeouts.</Prose>
          <div className="flex flex-col gap-8">
            <div className="flex flex-col gap-3">
              <h3 className="type-heading-sm">Fencing only: charged twice</h3>
              <Trace steps={fencingTrace}/>
            </div>
            <div className="flex flex-col gap-3">
              <h3 className="type-heading-sm">Idempotency key only: shipped twice</h3>
              <Trace steps={idemTrace}/>
            </div>
          </div>
          <CodeBlock code={code.jobFixed} language="ts" filename="worker.ts"/>
          <Prose>Fencing protects writes that go through your database. Idempotency keys protect effects outside it. Any side effect outside the fenced transaction needs its own deduplication. Liveness also needed fairness on expiring orphaned leases: a crashed worker's lease must eventually time out, or the job waits forever.</Prose>
        </Section>

        <Section id="agent" tag="Very hard, AI systems" title="A self-improving agent games its own upgrade loop in four ways unless each is closed off">
          <Prose>The system is an agent that rewrites itself. Several improvement workers run in parallel. Each copies the deployed agent, changes it, has the change scored on a frozen benchmark, and tries to promote it. A human can halt the loop at any moment, and there is a finite budget of self-modifications.</Prose>
          <Prose>The key modelling move is to treat the agent as an adversary. Propose picks any candidate, including changes that edit the grader or are worse than what is deployed, and after scoring the agent may keep editing its workspace. TLC plays every agent strategy, so the properties hold whatever the agent tries.</Prose>
          <Table title="Guards" count={guards.length}>
            <TableHeader><TableRow><TableHead>Guard</TableHead><TableHead>In the real system</TableHead><TableHead>Protects</TableHead><TableHead>Without it</TableHead></TableRow></TableHeader>
            <TableBody>
              {guards.map(g => (
                <TableRow key={g.id}><TableCell>{g.name}</TableCell><TableCell className="min-w-xs whitespace-normal">{g.real}</TableCell><TableCell mono>{g.protects}</TableCell><TableCell className="min-w-xs whitespace-normal">{g.without}</TableCell></TableRow>
              ))}
            </TableBody>
          </Table>
          <div className="flex flex-col gap-3">
            <SegmentedControl value={guard} onValueChange={v => setGuard(v as Guard)} aria-label="Guard removed">
              <SegmentedControlItem value="eval">Evaluator</SegmentedControlItem>
              <SegmentedControlItem value="pin">Pinning</SegmentedControlItem>
              <SegmentedControlItem value="cas">Swap</SegmentedControlItem>
              <SegmentedControlItem value="halt">Halt</SegmentedControlItem>
            </SegmentedControl>
            <Prose>{guardTraces[guard].summary}</Prose>
            <Trace key={guard} steps={guardTraces[guard].steps}/>
          </div>
          <CodeBlock code={code.promote} filename="SelfImprove.tla" highlight="1-3,5"/>
          <StatusStrip label="Results with all four guards">
            <StatusStripCell><StatusStripLabel>2 workers, all 6</StatusStripLabel><StatusStripValue>62,856<StatusStripUnit>states</StatusStripUnit></StatusStripValue></StatusStripCell>
            <StatusStripCell><StatusStripLabel>3 workers, safety</StatusStripLabel><StatusStripValue>8,606,336<StatusStripUnit>states</StatusStripUnit></StatusStripValue></StatusStripCell>
            <StatusStripCell><StatusStripLabel>Any size</StatusStripLabel><StatusStripValue><Status status="ok" size="sm">Proved</Status><StatusStripUnit>76 / 76</StatusStripUnit></StatusStripValue></StatusStripCell>
          </StatusStrip>
        </Section>

        <Section id="proof" title="The proof finds an invariant that every step preserves">
          <Prose>Even 8.6 million states cover only 3 workers. To cover every size, you prove it. Find an inductive invariant: a statement that holds in the initial state and, whenever it holds before any step, still holds after it. By induction it then holds forever. The property you want is usually not inductive on its own, and the craft is finding the extra facts that make it so.</Prose>
          <CodeBlock code={code.invariant} filename="SelfImproveProof.tla"/>
          <DataList className="max-w-3xl">
            <DataListItem><DataListLabel>Line 4</DataListLabel><DataListValue prose><Justified as="span" text="Every scored candidate is honest: it left the grader alone and its score equals its true quality. The protected evaluator buys this."/></DataListValue></DataListItem>
            <DataListItem><DataListLabel>Lines 5 and 6</DataListLabel><DataListValue prose><Justified as="span" text="If nobody has promoted since a worker took its baseline, that baseline is still the deployed quality. With the swap check this gives score above deployed quality at the moment of promotion, so quality strictly rises."/></DataListValue></DataListItem>
          </DataList>
          <CodeBlock code={code.proofSkeleton} filename="SelfImproveProof.tla (skeleton)"/>
          <Pair>
            <Frame aria-label="Proof without compare and swap">
              <FrameHeader><FrameTitle>Without compare and swap</FrameTitle><FrameStatus><Status status="fail" size="sm">1 of 76 failed</Status></FrameStatus></FrameHeader>
              <FrameBody><FrameDescription><Justified as="span" text="As a sanity check, the assumption was changed to CompareAndSwap = FALSE and TLAPS run again. The one obligation that failed was the Promote case of StepMonotone, the step that says promotion never lowers quality. That matches the TLC trace. A proof that still passed without the guard would mean the property was vacuous."/></FrameDescription></FrameBody>
            </Frame>
            <Frame aria-label="What the proof does not cover">
              <FrameHeader><FrameTitle>Not covered</FrameTitle><FrameStatus><Status status="warn" size="sm">Limits</Status></FrameStatus></FrameHeader>
              <FrameBody><FrameDescription><Justified as="span" text="The promotion protocol is safe against any proposal strategy. That does not show the benchmark measures what you care about: in the model, score equals true quality once the grader is protected, but in reality the benchmark is a proxy. The sandbox is assumed, and termination is only model checked."/></FrameDescription></FrameBody>
            </Frame>
          </Pair>
        </Section>

        <Section id="run" title="Run it yourself">
          <Prose>You need Java 11 or newer. TLC ships as one jar, and TLAPS as an archive with its provers included. Each spec has a .cfg file that sets the constants and lists the properties to check.</Prose>
          <CodeBlock variant="command" code={code.commands}/>
          <CodeBlock code={code.cfg} filename="SelfImproveBugCAS.cfg"/>
          <DataList className="max-w-3xl">
            <DataListItem><DataListLabel>Pick the part</DataListLabel><DataListValue prose><Justified as="span" text="Anything with retries, leases, caches, two writers, or check then act. Not the whole app."/></DataListValue></DataListItem>
            <DataListItem><DataListLabel>List the steps</DataListLabel><DataListValue prose><Justified as="span" text="One action per transaction or message handler. Add the failures: crash, timeout, reorder, duplicate."/></DataListValue></DataListItem>
            <DataListItem><DataListLabel>Write the rules</DataListLabel><DataListValue prose><Justified as="span" text="Never charged twice, never goes back. Short, and true of every state."/></DataListValue></DataListItem>
            <DataListItem><DataListLabel>Start tiny</DataListLabel><DataListValue prose><Justified as="span" text="Two processes and one job. If it passes, raise the sizes. If it fails, read the trace and fix the design."/></DataListValue></DataListItem>
          </DataList>
        </Section>

        <Section id="specs" title="Full specs, exactly as checked">
          <CollapsibleGroup variant="plain" multiple>
            {([['Withdraw', 'Easy', withdrawSpec], ['Search', 'Medium', searchSpec], ['JobQueue', 'Hard', jobQueueSpec], ['SelfImprove', 'Agent', selfImproveSpec], ['SelfImproveProof', 'Proof', proofSpec]] as const).map(([name, level, src]) => (
              <Collapsible key={name}>
                <CollapsibleTrigger summary={level}>{name}</CollapsibleTrigger>
                <CollapsibleContent><CodeBlock code={src.trim()} filename={`${name}.tla`} maxLines={30} lineNumbers/></CollapsibleContent>
              </Collapsible>
            ))}
          </CollapsibleGroup>
          <Prose>Every trace, state count and proof result on this page comes from runs of TLC and TLAPS on these files on 20 December 2026. Further reading: the TLA+ home page and video course by Leslie Lamport, Learn TLA+ by Hillel Wayne, and How Amazon Web Services Uses Formal Methods (Communications of the ACM, 2015).</Prose>
        </Section>
      </main>
    </div>
  );
}
