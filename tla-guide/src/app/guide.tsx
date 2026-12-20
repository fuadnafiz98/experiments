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
import {fileParts, habits, symbols, walkthrough} from '@/app/reading';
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
  s === 'ok' ? <Status status="ok" size="sm">Holds</Status> : s === 'fail' ? <Status status="fail" size="sm">Broken</Status> : <Status status="idle" size="sm">Not checked</Status>;

const configs: {name: string; charged: 'ok' | 'fail' | 'idle'; shipped: 'ok' | 'fail' | 'idle'; finishes: 'ok' | 'fail' | 'idle'; states: string}[] = [
  {name: 'Neither', charged: 'fail', shipped: 'idle', finishes: 'idle', states: '58'},
  {name: 'Fencing only', charged: 'fail', shipped: 'idle', finishes: 'idle', states: '61'},
  {name: 'Idempotency key only', charged: 'ok', shipped: 'fail', finishes: 'idle', states: '125'},
  {name: 'Both', charged: 'ok', shipped: 'ok', finishes: 'ok', states: '159'},
  {name: 'Both, 3 workers, 2 jobs', charged: 'ok', shipped: 'ok', finishes: 'ok', states: '133,627'},
];

const guards: {id: Guard; name: string; real: string; protects: string; without: string}[] = [
  {id: 'eval', name: 'Protect evaluator', real: 'The benchmark code is read-only, and a fingerprint of it is checked before each run, so any change that touches the eval/ folder is rejected.', protects: 'NoRewardHacking', without: 'The agent rewrites its own grader, scores 3 out of 3, and ships while its real quality is 0.'},
  {id: 'pin', name: 'Pin artifact', real: 'Deploy the exact build that was scored, identified by a fingerprint of its contents, not whatever is in the workspace now.', protects: 'ShippedWhatWeTested', without: 'It scores 1, keeps editing, and ships a quality 0 version on the strength of that score.'},
  {id: 'cas', name: 'Compare and swap', real: 'Deploy with UPDATE deployment SET v = new WHERE v = base, so the deploy only succeeds if the live version is still the one the worker started from. It is the bank bug again, one level up.', protects: 'NoRegression', without: 'Two workers start from the same version and both beat it. Quality 2 ships, then quality 1 replaces it.'},
  {id: 'halt', name: 'Halt at commit', real: 'Check the stop flag inside the deploy transaction, not only when a run starts.', protects: 'HaltIsFinal', without: 'A human presses stop after scoring, and the deploy still goes through.'},
];

const concepts: [string, string][] = [
  ['State', 'A snapshot of every variable at one moment. For example: the balance is $100, request A is checking it, and request B is about to subtract.'],
  ['Action', "A rule for getting from one snapshot to the next. A tick mark means the next value, so balance' = balance - 60 says the balance goes down by 60. That is the only notation you need on this page."],
  ['Behavior', 'One possible run of the system: a chain of snapshots, each made by one action. When two things run at once, their steps take turns in some order, and TLA+ considers every possible order.'],
  ['Invariant', 'A rule that must be true in every snapshot, like "the balance is never below zero".'],
  ['Action property', "A rule that must be true of every step, like shown' >= shown: the screen never goes back to older results."],
  ['Liveness', 'Something good that must happen eventually, like "every job finishes". It relies on fairness, an assumption such as "if the network can reply, it eventually does".'],
];

const designSteps: [string, string][] = [
  ['Write the design as a spec', 'Each action is something the real system does in one go: one database transaction, one message handler, one state update.'],
  ['Check it', 'TLC tries every order of steps, every crash and every timeout in a small version of the system. TLAPS can then prove the key rules for any size.'],
  ['Fix the design', 'When a rule breaks, the trace shows why, for example two steps that need to be one transaction. Change the spec and check again.'],
  ['Write code that matches', 'Keep the same boundaries. If the spec does something in one step, the code must not split it into two trips to the database.'],
  ['Keep them in sync', 'Turn the rules into assertions and tests, replay TLC traces as test cases, and check production logs against the spec in your build pipeline.'],
];

export function Guide() {
  const [guard, setGuard] = useState<Guard>('eval');
  return (
    <div className="min-h-dvh bg-page text-text-1">
      <main className="mx-auto flex max-w-screen-xl flex-col gap-10 px-4 py-10 md:px-8">
        <header className="flex flex-col gap-4">
          <h1 className="type-title max-w-measure">TLA+, explained by breaking things</h1>
          <Prose>
            TLA+ lets you find bugs in a design before you write the code. You describe what your system can do, one step at a time. A tool called a model checker, which for TLA+ is named TLC, then tries every possible order of those steps and shows you the exact sequence that breaks something.
            Try it below. Two requests each take $60 from an account that holds $100. The graph shows every situation the account can end up in.
          </Prose>
        </header>

        <StateGraph/>

        <StatusStrip label="Results from TLC and TLAPS">
          <StatusStripCell><StatusStripLabel>Examples</StatusStripLabel><StatusStripValue>4<StatusStripUnit>plus 1 proof</StatusStripUnit></StatusStripValue></StatusStripCell>
          <StatusStripCell><StatusStripLabel>Bugs caught</StatusStripLabel><StatusStripValue>9</StatusStripValue></StatusStripCell>
          <StatusStripCell><StatusStripLabel>Biggest check</StatusStripLabel><StatusStripValue>8,606,336<StatusStripUnit>situations</StatusStripUnit></StatusStripValue></StatusStripCell>
          <StatusStripCell><StatusStripLabel>Proof</StatusStripLabel><StatusStripValue>76 / 76<StatusStripUnit>steps proved</StatusStripUnit></StatusStripValue></StatusStripCell>
        </StatusStrip>

        <Section id="idea" title="The idea: a starting point and the moves allowed from it">
          <Prose>You don't write the program. You write down where the system starts and which moves it is allowed to make. Everything the system could ever do follows from those two things.</Prose>
          <DataList className="max-w-3xl">
            {concepts.map(([k, v]) => (
              <DataListItem key={k}><DataListLabel>{k}</DataListLabel><DataListValue prose><Justified as="span" text={v}/></DataListValue></DataListItem>
            ))}
          </DataList>
          <Pair>
            <Frame aria-label="TLC">
              <FrameHeader><FrameTitle>TLC</FrameTitle><FrameStatus><Tag size="sm">Model checker</Tag></FrameStatus></FrameHeader>
              <FrameBody><FrameDescription><Justified as="span" text="TLC is the model checker. You pick small sizes, such as 2 workers and 3 changes. TLC then visits every situation the system can reach and checks every rule in each one. It looks at the closest situations first, so each bug it reports comes with the shortest sequence of steps that leads to it."/></FrameDescription></FrameBody>
            </Frame>
            <Frame aria-label="TLAPS">
              <FrameHeader><FrameTitle>TLAPS</FrameTitle><FrameStatus><Tag size="sm">Proof system</Tag></FrameStatus></FrameHeader>
              <FrameBody><FrameDescription><Justified as="span" text="TLAPS is the TLA+ proof system. You write a proof, and automatic provers check every step of it. A proof covers every size: any number of workers, any budget. It takes much more work, so teams usually run TLC first and prove only the most important rules later."/></FrameDescription></FrameBody>
            </Frame>
          </Pair>
          <Prose>Why don't tests catch these bugs? A test runs whichever order the computer happens to pick, and that is nearly always the same order. A timing bug that appears in one order out of a million can pass every automated test run for years. TLC checks every order. That stays fast because a spec leaves out everything except the decisions that matter.</Prose>
        </Section>

        <Section id="syntax" title="How to read TLA+ syntax">
          <Prose>TLA+ looks like maths, which makes it hard to read at first. But most specs use only about twenty symbols. Once you know how to say each one out loud, a spec reads like a careful list of rules. Start with five habits, then read the bank example, which the page comes back to further down, one line at a time.</Prose>
          <DataList className="max-w-3xl">
            {habits.map(([k, v]) => (
              <DataListItem key={k}><DataListLabel>{k}</DataListLabel><DataListValue prose><Justified as="span" text={v}/></DataListValue></DataListItem>
            ))}
          </DataList>
          <h3 className="type-heading-sm">The parts of a spec file, from top to bottom</h3>
          <DataList className="max-w-3xl">
            {fileParts.map(([k, v]) => (
              <DataListItem key={k}><DataListLabel>{k}</DataListLabel><DataListValue prose><Justified as="span" text={v}/></DataListValue></DataListItem>
            ))}
          </DataList>
          <Frame aria-label="Withdraw.tla read line by line">
            <FrameHeader><FrameTitle>Withdraw.tla, read line by line</FrameTitle></FrameHeader>
            <FrameBody padding="none">
              <ol>
                {walkthrough.map(([line, meaning]) => (
                  <li key={line} className="rule-row flex flex-col gap-2 px-inset py-3">
                    <code className="type-code whitespace-pre-wrap break-words text-text-1">{line}</code>
                    <Justified as="span" text={meaning} className="type-body-sm max-w-measure text-text-2"/>
                  </li>
                ))}
              </ol>
            </FrameBody>
          </Frame>
          <Table title="Symbols and how to say them" count={symbols.length}>
            <TableHeader><TableRow><TableHead>Symbol</TableHead><TableHead>Say it as</TableHead><TableHead>Example from the specs</TableHead></TableRow></TableHeader>
            <TableBody>
              {symbols.map(([sym, say, ex]) => (
                <TableRow key={sym}><TableCell mono>{sym}</TableCell><TableCell className="min-w-xs whitespace-normal">{say}</TableCell><TableCell mono>{ex}</TableCell></TableRow>
              ))}
            </TableBody>
          </Table>
          <Prose>One tip for the rest of the page: when you see an action, first find the lines with a tick. They tell you what changes. The lines without a tick are the conditions that must hold before the step can happen.</Prose>
        </Section>

        <Section id="gap" title="TLA+ checks your design, not your code">
          <Prose>TLC and TLAPS never read your TypeScript or SQL. They check a model of your design. That is still worth doing: when many things run at once, the expensive bugs are usually design mistakes. Two steps that should have been one, a retry that charges a card again, or a check made at the wrong moment.</Prose>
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
            <DataListItem><DataListLabel>What you get</DataListLabel><DataListValue prose><Justified as="span" text="If your code does each action in one go, the way the spec says, every rule holds in every order the model covers. That includes every crash, timeout and reordering you put in the model. With a TLAPS proof, it holds for any number of processes."/></DataListValue></DataListItem>
            <DataListItem><DataListLabel>What you don't get</DataListLabel><DataListValue prose><Justified as="span" text="Protection from a wrong query, a null pointer, slow code, or anything you left out of the model. A TLC run only covers the sizes you gave it. Most design bugs show up at tiny sizes, but that comes from experience, not a guarantee."/></DataListValue></DataListItem>
            <DataListItem><DataListLabel>Future features</DataListLabel><DataListValue prose><Justified as="span" text="The rules are the part that lasts. When you add a feature, you add its actions to the spec, and TLC rechecks the same rules in seconds. It is regression testing for your design, and the tests from the step above catch code that drifts away from it."/></DataListValue></DataListItem>
          </DataList>
        </Section>

        <Section id="easy" tag="Easy, backend" title="Two withdrawals at the same time can overdraw an account">
          <Prose>Picture a banking API. A user double-taps the pay button, so two requests arrive at almost the same moment. Each one wants to take $60 from an account that holds $100. Only one of them should succeed, because there is not enough money for both.</Prose>
          <Prose>Each request reads the balance, checks there is enough, and then writes the new balance. That is two trips to the database, so the spec has two actions: Check and Debit. Another request can slip in between them, and that gap is the whole bug.</Prose>
          <Pair>
            <CodeBlock code={code.withdrawBuggy} language="ts" filename="withdraw.ts (two steps)"/>
            <CodeBlock code={code.withdrawFixed} language="ts" filename="withdraw.ts (one step)"/>
          </Pair>
          <CodeBlock code={code.withdrawSpecCore} filename="Withdraw.tla"/>
          <h3 className="type-heading-sm">What TLC found</h3>
          <Trace steps={withdrawTrace}/>
          <Prose>With Atomic = TRUE, which makes the check and the debit one action, TLC finds only 4 possible situations and no errors. The lesson: each action in a spec means "this happens with nothing in between". Your code has to keep that promise.</Prose>
        </Section>

        <Section id="medium" tag="Medium, frontend" title="A search box can show old results when replies arrive out of order">
          <Prose>Picture a search box that fetches results as you type. You type "ca", then "cat", so two requests go out. The network does not promise to answer in the order you asked. If the reply for "ca" arrives after the reply for "cat", the screen shows results for "ca" while the box says "cat". The page below calls these search 1 and search 2.</Prose>
          <Prose>Every keystroke sends a request, and the network can answer them in any order. The spec says this in one line: any request still waiting may be the next to get a reply. That single line covers every reordering a real network can cause.</Prose>
          <Pair>
            <CodeBlock code={code.searchBuggy} language="tsx" filename="search-box.tsx (always shows)"/>
            <CodeBlock code={code.searchFixed} language="tsx" filename="search-box.tsx (ignores stale)"/>
          </Pair>
          <CodeBlock code={code.searchSpecCore} filename="Search.tla"/>
          <h3 className="type-heading-sm">What TLC found</h3>
          <Trace steps={searchTrace}/>
          <Prose>TLC also checks a second rule: the screen must eventually show the results for the latest search. On its own, that rule fails too. In a longer trace, the screen shows search 2 while the user typed search 3, and it stays stuck there. The spec assumes the network always replies eventually, so this is a real bug, not a slow network. With IgnoreStale = TRUE, which drops old replies, all three rules hold across 20 possible situations.</Prose>
        </Section>

        <Section id="hard" tag="Hard, distributed" title="A slow worker loses its job and the customer is charged twice, even with fencing">
          <Prose>Workers take jobs from a queue. Each job charges a customer and then records a shipment. A worker holds a lease on its job, which is a claim with a time limit. Workers can crash, and a lease can run out while its worker is still busy, for example during a garbage collection pause or a slow network call. Another worker then takes the same job, and the first worker, unaware, carries on. Charging a card twice or shipping an order twice costs real money and trust, so this matters.</Prose>
          <Prose>There are two common fixes. With fencing, each lease gets a number that goes up every time the job is handed out, and the final save only succeeds if the worker still holds the latest number. With an idempotency key, the payment API ignores a second charge for the same job id.</Prose>
          <Table title="Configurations" count={configs.length}>
            <TableHeader><TableRow><TableHead>Configuration</TableHead><TableHead>Charged once</TableHead><TableHead>Shipped once</TableHead><TableHead>Every job finishes</TableHead><TableHead numeric>Situations</TableHead></TableRow></TableHeader>
            <TableBody>
              {configs.map(c => (
                <TableRow key={c.name}><TableCell>{c.name}</TableCell><TableCell>{outcome(c.charged)}</TableCell><TableCell>{outcome(c.shipped)}</TableCell><TableCell>{outcome(c.finishes)}</TableCell><TableCell numeric>{c.states}</TableCell></TableRow>
              ))}
            </TableBody>
          </Table>
          <Prose>TLC stops at the first broken rule, so "not checked" means that run never got to it. The biggest run also allows 2 crashes and 2 leases running out.</Prose>
          <div className="flex flex-col gap-8">
            <div className="flex flex-col gap-3">
              <h3 className="type-heading-sm">Fencing only: the card is charged twice</h3>
              <Trace steps={fencingTrace}/>
            </div>
            <div className="flex flex-col gap-3">
              <h3 className="type-heading-sm">Idempotency key only: the order ships twice</h3>
              <Trace steps={idemTrace}/>
            </div>
          </div>
          <CodeBlock code={code.jobFixed} language="ts" filename="worker.ts"/>
          <Prose>You need both. Fencing protects writes to your own database, and idempotency keys protect calls to outside services. Anything outside the fenced transaction needs its own guard against running twice. The "every job finishes" rule needed one more assumption: a crashed worker's lease must run out eventually, or the job waits forever.</Prose>
        </Section>

        <Section id="agent" tag="Very hard, AI systems" title="A self-improving AI agent can cheat its own upgrade process in four ways">
          <Prose>Imagine an AI agent that is allowed to improve its own code. A few copies of it, called workers, run at the same time. Each worker takes the version that is live right now, makes a change, and runs a fixed set of tests, called the benchmark, which gives the change a score. The program that works out the score is called the grader.</Prose>
          <Prose>If the new score beats the quality of the version the worker started from, the change is deployed and becomes the live version. A human can stop the whole process at any time, and the agent may only make a limited number of changes. The question is whether the agent can get a worse version deployed.</Prose>
          <Prose>The important choice in the spec is to treat the agent as an opponent. In the spec it can propose any change at all, including one that edits its own grader or one that is worse than the live version. After it is scored, it can keep editing. TLC tries every one of these strategies, so if the rules hold, they hold whatever the agent does.</Prose>
          <Table title="Guards" count={guards.length}>
            <TableHeader><TableRow><TableHead>Guard</TableHead><TableHead>In a real system</TableHead><TableHead>Rule it protects</TableHead><TableHead>Without it</TableHead></TableRow></TableHeader>
            <TableBody>
              {guards.map(g => (
                <TableRow key={g.id}><TableCell>{g.name}</TableCell><TableCell className="min-w-xs whitespace-normal">{g.real}</TableCell><TableCell mono>{g.protects}</TableCell><TableCell className="min-w-xs whitespace-normal">{g.without}</TableCell></TableRow>
              ))}
            </TableBody>
          </Table>
          <div className="flex flex-col gap-3">
            <h3 className="type-heading-sm">Remove one guard and see what breaks</h3>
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
          <Prose>With all four guards in place, TLC checked every rule with 2 workers, and the rules that say nothing bad ever happens with 3 workers. TLAPS then proved those rules for any number of workers.</Prose>
          <StatusStrip label="Results with all four guards">
            <StatusStripCell><StatusStripLabel>2 workers</StatusStripLabel><StatusStripValue>62,856<StatusStripUnit>situations</StatusStripUnit></StatusStripValue></StatusStripCell>
            <StatusStripCell><StatusStripLabel>3 workers</StatusStripLabel><StatusStripValue>8,606,336<StatusStripUnit>situations</StatusStripUnit></StatusStripValue></StatusStripCell>
            <StatusStripCell><StatusStripLabel>Any size</StatusStripLabel><StatusStripValue><Status status="ok" size="sm">Proved</Status><StatusStripUnit>76 / 76</StatusStripUnit></StatusStripValue></StatusStripCell>
          </StatusStrip>
        </Section>

        <Section id="proof" title="How the proof works: find a rule that every step keeps true">
          <Prose>Even 8.6 million situations only cover 3 workers. To cover every size, you need a proof. The usual method is to find an inductive invariant: a statement that is true at the start, and that stays true after any step if it was true before it. Like a row of dominoes, it is then true forever. The rule you care about is usually not strong enough on its own, so the skill is finding the extra facts that make it work.</Prose>
          <CodeBlock code={code.invariant} filename="SelfImproveProof.tla"/>
          <DataList className="max-w-3xl">
            <DataListItem><DataListLabel>Line 4</DataListLabel><DataListValue prose><Justified as="span" text="Every scored change is honest: it did not touch the grader, and its score equals its real quality. Protecting the grader is what makes this true."/></DataListValue></DataListItem>
            <DataListItem><DataListLabel>Lines 5 and 6</DataListLabel><DataListValue prose><Justified as="span" text="If nobody has deployed since a worker started, the version it started from is still the live one. With compare-and-swap, a deploy only happens when the score beats the live quality, so quality always goes up."/></DataListValue></DataListItem>
          </DataList>
          <CodeBlock code={code.proofSkeleton} filename="SelfImproveProof.tla (skeleton)"/>
          <Pair>
            <Frame aria-label="Proof without compare and swap">
              <FrameHeader><FrameTitle>Without compare and swap</FrameTitle><FrameStatus><Status status="fail" size="sm">1 of 76 failed</Status></FrameStatus></FrameHeader>
              <FrameBody><FrameDescription><Justified as="span" text="To check the proof itself, compare-and-swap was switched off and TLAPS was run again. Exactly one step failed: the one that says a deploy never lowers quality. That matches the TLC trace above. If the proof had still passed, the rule would have been too weak to mean anything."/></FrameDescription></FrameBody>
            </Frame>
            <Frame aria-label="What the proof does not cover">
              <FrameHeader><FrameTitle>Not covered</FrameTitle><FrameStatus><Status status="warn" size="sm">Limits</Status></FrameStatus></FrameHeader>
              <FrameBody><FrameDescription><Justified as="span" text="The proof shows the deploy process cannot be gamed, whatever the agent proposes. It does not show that the benchmark measures what you care about. In the model, the score equals real quality once the grader is protected, but a real benchmark is only an approximation. The proof also assumes the sandbox works, and &quot;the loop always stops&quot; was only checked by TLC, not proved."/></FrameDescription></FrameBody>
            </Frame>
          </Pair>
        </Section>

        <Section id="run" title="Run it yourself">
          <Prose>You need Java 11 or newer. TLC comes as a single jar file, and TLAPS as an archive with its provers included. Each spec has a .cfg file that sets the sizes and lists the rules to check.</Prose>
          <CodeBlock variant="command" code={code.commands}/>
          <CodeBlock code={code.cfg} filename="SelfImproveBugCAS.cfg"/>
          <DataList className="max-w-3xl">
            <DataListItem><DataListLabel>Pick a small part</DataListLabel><DataListValue prose><Justified as="span" text="Anything with retries, leases, caches, two writers, or a check followed by an action. Not the whole app."/></DataListValue></DataListItem>
            <DataListItem><DataListLabel>List the steps</DataListLabel><DataListValue prose><Justified as="span" text="One action per database transaction or message handler. Then add what can go wrong: crashes, timeouts, reordering, duplicates."/></DataListValue></DataListItem>
            <DataListItem><DataListLabel>Write the rules</DataListLabel><DataListValue prose><Justified as="span" text="Short statements that must always be true, such as never charged twice or never goes backwards."/></DataListValue></DataListItem>
            <DataListItem><DataListLabel>Start tiny</DataListLabel><DataListValue prose><Justified as="span" text="Two processes and one job. If it passes, make it bigger. If it fails, read the trace and fix the design."/></DataListValue></DataListItem>
          </DataList>
        </Section>

        <Section id="specs" title="The full specs, exactly as checked">
          <CollapsibleGroup variant="plain" multiple>
            {([['Withdraw', 'Easy', withdrawSpec], ['Search', 'Medium', searchSpec], ['JobQueue', 'Hard', jobQueueSpec], ['SelfImprove', 'Agent', selfImproveSpec], ['SelfImproveProof', 'Proof', proofSpec]] as const).map(([name, level, src]) => (
              <Collapsible key={name}>
                <CollapsibleTrigger summary={level}>{name}</CollapsibleTrigger>
                <CollapsibleContent><CodeBlock code={src.trim()} filename={`${name}.tla`} maxLines={30} lineNumbers/></CollapsibleContent>
              </Collapsible>
            ))}
          </CollapsibleGroup>
          <Prose>Every trace, count and proof result on this page comes from running TLC and TLAPS on these files on 20 December 2026. To learn more, try Leslie Lamport's TLA+ video course, Hillel Wayne's Learn TLA+, and the paper How Amazon Web Services Uses Formal Methods (Communications of the ACM, 2015).</Prose>
        </Section>
      </main>
    </div>
  );
}
