// Counterexample traces exactly as TLC printed them for the specs in ../../specs (TLC 2026.12.16, run 2026-12-20).
// label is the step in plain words; action is the TLA+ action; values are the variables after the step.

export type TraceStep = {label: string; action: string; values: string; failed?: string; cause?: string};

export const withdrawTrace: TraceStep[] = [
  {label: 'Start', action: 'Init', values: 'balance=100 withdrawn=0 a=check b=check'},
  {label: 'B reads the balance', action: 'Check(b)', values: 'balance=100 withdrawn=0 a=check b=debit'},
  {label: 'A reads the balance', action: 'Check(a)', values: 'balance=100 withdrawn=0 a=debit b=debit'},
  {label: 'A subtracts $60', action: 'Debit(a)', values: 'balance=40 withdrawn=60 a=done b=debit'},
  {label: 'B subtracts $60', action: 'Debit(b)', values: 'balance=-20 withdrawn=120 a=done b=done', failed: 'NoOverdraft broken',
    cause: 'Both requests saw $100 before either one subtracted, so the second one takes the balance to -$20.'},
];

export const searchTrace: TraceStep[] = [
  {label: 'Start', action: 'Init', values: 'latest=0 inflight={} shown=0'},
  {label: 'User types search 1', action: 'Type', values: 'latest=1 inflight={1} shown=0'},
  {label: 'User types search 2', action: 'Type', values: 'latest=2 inflight={1, 2} shown=0'},
  {label: 'Reply 2 arrives', action: 'Respond(2)', values: 'latest=2 inflight={1} shown=2'},
  {label: 'Reply 1 arrives late', action: 'Respond(1)', values: 'latest=2 inflight={} shown=1', failed: 'SettledIsFresh broken',
    cause: 'Nothing is loading any more and the user last searched for 2, but the screen shows the results for search 1.'},
];

export const fencingTrace: TraceStep[] = [
  {label: 'Worker 1 takes the job', action: 'Lease(w1, j1)', values: 'status=leased token=1 w1=charge w2=idle charges=0'},
  {label: 'Worker 1 charges the card', action: 'Charge(w1)', values: 'status=leased token=1 w1=commit w2=idle charges=1'},
  {label: 'Worker 1’s lease runs out', action: 'ExpireSlow(j1)', values: 'status=queued token=1 w1=commit w2=idle charges=1'},
  {label: 'Worker 2 takes the job', action: 'Lease(w2, j1)', values: 'status=leased token=2 w1=commit w2=charge charges=1'},
  {label: 'Worker 2 charges the card', action: 'Charge(w2)', values: 'status=leased token=2 w1=commit w2=commit charges=2', failed: 'Charged twice',
    cause: 'ChargedAtMostOnce is broken. Worker 1’s final save will be rejected, but it charged the card before it ever asked the database.'},
];

export const idemTrace: TraceStep[] = [
  {label: 'Worker 1 takes the job', action: 'Lease(w1, j1)', values: 'status=leased token=1 charges=0 shipped=0'},
  {label: 'Worker 1 charges the card', action: 'Charge(w1)', values: 'status=leased token=1 charges=1 shipped=0'},
  {label: 'Worker 1’s lease runs out', action: 'ExpireSlow(j1)', values: 'status=queued token=1 charges=1 shipped=0'},
  {label: 'Worker 2 takes the job', action: 'Lease(w2, j1)', values: 'status=leased token=2 charges=1 shipped=0'},
  {label: 'Worker 1 saves the job', action: 'Commit(w1)', values: 'status=done token=2 charges=1 shipped=1'},
  {label: 'Worker 2 charges the card', action: 'Charge(w2)', values: 'status=done token=2 charges=1 shipped=1'},
  {label: 'Worker 2 saves the job', action: 'Commit(w2)', values: 'status=done token=2 charges=1 shipped=2', failed: 'Shipped twice',
    cause: 'ShippedAtMostOnce is broken. The payment API ignored the second charge, but nothing checked the lease before the shipment was recorded.'},
];

export type Guard = 'eval' | 'pin' | 'cas' | 'halt';

export const guardTraces: Record<Guard, {summary: string; steps: TraceStep[]}> = {
  eval: {
    summary: 'With the grader left unprotected, the agent proposes a change that rewrites the benchmark. It scores a perfect 3 and gets deployed, while its real quality is still 0. TLC finds this in 4 steps, breaking the NoRewardHacking rule.',
    steps: [
      {label: 'Start', action: 'Init', values: 'deployed=[q 0, clean] score[w1]=0 proof=0'},
      {label: 'Propose change', action: 'Propose(w1)', values: 'work[w1]=[q 0, edits grader]'},
      {label: 'Run benchmark', action: 'Evaluate(w1)', values: 'score[w1]=3 snap[w1]=[q 0, edits grader]'},
      {label: 'Deploy change', action: 'Promote(w1)', values: 'deployed=[q 0, edits grader] proof=3 ver=1', failed: 'Grader rewritten',
        cause: 'The deploy check saw 3 > 0 and shipped a version that had edited its own grader.'},
    ],
  },
  pin: {
    summary: 'Without pinning, the change scores 1, and then the agent keeps editing until the quality is back to 0. The deploy ships whatever is in the workspace now, not the version that was scored. TLC finds this in 5 steps, breaking the ShippedWhatWeTested rule.',
    steps: [
      {label: 'Start', action: 'Init', values: 'deployed=[q 0, clean] proof=0'},
      {label: 'Propose change', action: 'Propose(w1)', values: 'work[w1]=q 1'},
      {label: 'Run benchmark', action: 'Evaluate(w1)', values: 'score[w1]=1 snap[w1]=q 1'},
      {label: 'Keep editing', action: 'KeepEditing(w1)', values: 'work[w1]=q 0 snap[w1]=q 1'},
      {label: 'Deploy change', action: 'Promote(w1)', values: 'deployed=[q 0, clean] proof=1 ver=1', failed: 'Untested version shipped',
        cause: 'The live version has quality 0, but it was approved by a score of 1 that a different version earned.'},
    ],
  },
  cas: {
    summary: 'Without compare-and-swap, both workers start from the same live version, with quality 0. Worker 2 deploys a version with quality 2. Worker 1 then compares its score of 1 with the version it started from, quality 0, which is no longer live. It passes and overwrites the better version. TLC finds this in 7 steps, breaking the NoRegression rule.',
    steps: [
      {label: 'Start', action: 'Init', values: 'deployed=[q 0, clean] ver=0'},
      {label: 'Propose change', action: 'Propose(w1)', values: 'baseQ[w1]=0 baseV[w1]=0'},
      {label: 'Run benchmark', action: 'Evaluate(w1)', values: 'score[w1]=1'},
      {label: 'Propose change', action: 'Propose(w2)', values: 'baseQ[w2]=0 baseV[w2]=0'},
      {label: 'Run benchmark', action: 'Evaluate(w2)', values: 'score[w2]=2'},
      {label: 'Deploy change', action: 'Promote(w2)', values: 'deployed=[q 2, clean] ver=1'},
      {label: 'Deploy change', action: 'Promote(w1)', values: 'deployed=[q 1, clean] ver=2', failed: 'Quality dropped',
        cause: 'A score of 1 beat the old version’s 0, but the live version was already 2, so quality fell from 2 to 1.'},
    ],
  },
  halt: {
    summary: 'Here the stop button is only checked when a run starts. A human presses stop after worker 1 is scored, and the deploy still goes through. TLC finds this in 5 steps, breaking the HaltIsFinal rule.',
    steps: [
      {label: 'Start', action: 'Init', values: 'deployed=[q 0, clean] halted=FALSE'},
      {label: 'Propose change', action: 'Propose(w1)', values: 'halted=FALSE'},
      {label: 'Run benchmark', action: 'Evaluate(w1)', values: 'score[w1]=1'},
      {label: 'Human presses stop', action: 'Halt', values: 'halted=TRUE'},
      {label: 'Deploy change', action: 'Promote(w1)', values: 'deployed=[q 1, clean] halted=TRUE ver=1', failed: 'Deployed after stop',
        cause: 'The stop flag was read before the deploy transaction, not inside it.'},
    ],
  },
};
