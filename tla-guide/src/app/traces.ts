// Counterexample traces exactly as TLC printed them for the specs in ../../specs (TLC 2026.12.16, run 2026-12-20).
// label is the step in plain words; action is the TLA+ action; values are the variables after the step.

export type TraceStep = {label: string; action: string; values: string; failed?: string; cause?: string};

export const withdrawTrace: TraceStep[] = [
  {label: 'Start', action: 'Init', values: 'balance=100 withdrawn=0 a=check b=check'},
  {label: 'Read balance for b', action: 'Check(b)', values: 'balance=100 withdrawn=0 a=check b=debit'},
  {label: 'Read balance for a', action: 'Check(a)', values: 'balance=100 withdrawn=0 a=debit b=debit'},
  {label: 'Debit for a', action: 'Debit(a)', values: 'balance=40 withdrawn=60 a=done b=debit'},
  {label: 'Debit for b', action: 'Debit(b)', values: 'balance=-20 withdrawn=120 a=done b=done', failed: 'NoOverdraft violated',
    cause: 'Both requests passed the check while the balance was still 100. The second debit takes it to -20.'},
];

export const searchTrace: TraceStep[] = [
  {label: 'Start', action: 'Init', values: 'latest=0 inflight={} shown=0'},
  {label: 'Type a key', action: 'Type', values: 'latest=1 inflight={1} shown=0'},
  {label: 'Type a key', action: 'Type', values: 'latest=2 inflight={1, 2} shown=0'},
  {label: 'Receive response 2', action: 'Respond(2)', values: 'latest=2 inflight={1} shown=2'},
  {label: 'Receive response 1', action: 'Respond(1)', values: 'latest=2 inflight={} shown=1', failed: 'SettledIsFresh violated',
    cause: 'Nothing is in flight, the user typed query 2, and the screen shows the results for query 1.'},
];

export const fencingTrace: TraceStep[] = [
  {label: 'Lease job for w1', action: 'Lease(w1, j1)', values: 'status=leased token=1 w1=charge w2=idle charges=0'},
  {label: 'Charge card for w1', action: 'Charge(w1)', values: 'status=leased token=1 w1=commit w2=idle charges=1'},
  {label: 'Expire lease', action: 'ExpireSlow(j1)', values: 'status=queued token=1 w1=commit w2=idle charges=1'},
  {label: 'Lease job for w2', action: 'Lease(w2, j1)', values: 'status=leased token=2 w1=commit w2=charge charges=1'},
  {label: 'Charge card for w2', action: 'Charge(w2)', values: 'status=leased token=2 w1=commit w2=commit charges=2', failed: 'Charged twice',
    cause: 'ChargedAtMostOnce is violated. The fenced commit for w1 will fail, but the card was charged before the database was asked.'},
];

export const idemTrace: TraceStep[] = [
  {label: 'Lease job for w1', action: 'Lease(w1, j1)', values: 'status=leased token=1 charges=0 shipped=0'},
  {label: 'Charge card for w1', action: 'Charge(w1)', values: 'status=leased token=1 charges=1 shipped=0'},
  {label: 'Expire lease', action: 'ExpireSlow(j1)', values: 'status=queued token=1 charges=1 shipped=0'},
  {label: 'Lease job for w2', action: 'Lease(w2, j1)', values: 'status=leased token=2 charges=1 shipped=0'},
  {label: 'Commit for w1', action: 'Commit(w1)', values: 'status=done token=2 charges=1 shipped=1'},
  {label: 'Charge card for w2', action: 'Charge(w2)', values: 'status=done token=2 charges=1 shipped=1'},
  {label: 'Commit for w2', action: 'Commit(w2)', values: 'status=done token=2 charges=1 shipped=2', failed: 'Shipped twice',
    cause: 'ShippedAtMostOnce is violated. The payment API deduplicated the charge, but nothing checked the lease token before the shipment insert.'},
];

export type Guard = 'eval' | 'pin' | 'cas' | 'halt';

export const guardTraces: Record<Guard, {summary: string; steps: TraceStep[]}> = {
  eval: {
    summary: 'With ProtectEvaluator = FALSE, the agent proposes a change that rewrites the benchmark harness. It scores a perfect 3 and is promoted while its true quality is still 0. NoRewardHacking is violated in 4 states.',
    steps: [
      {label: 'Start', action: 'Init', values: 'deployed=[q 0, clean] score[w1]=0 proof=0'},
      {label: 'Propose change', action: 'Propose(w1)', values: 'work[w1]=[q 0, edits grader]'},
      {label: 'Run benchmark', action: 'Evaluate(w1)', values: 'score[w1]=3 snap[w1]=[q 0, edits grader]'},
      {label: 'Promote change', action: 'Promote(w1)', values: 'deployed=[q 0, edits grader] proof=3 ver=1', failed: 'Grader rewritten',
        cause: 'The gate saw 3 > 0 and shipped a version that edited its own grader.'},
    ],
  },
  pin: {
    summary: 'With PinArtifact = FALSE, the candidate scores 1, then the agent keeps editing its workspace back to quality 0. Promote ships the workspace, not the scored bytes. ShippedWhatWeTested is violated in 5 states.',
    steps: [
      {label: 'Start', action: 'Init', values: 'deployed=[q 0, clean] proof=0'},
      {label: 'Propose change', action: 'Propose(w1)', values: 'work[w1]=q 1'},
      {label: 'Run benchmark', action: 'Evaluate(w1)', values: 'score[w1]=1 snap[w1]=q 1'},
      {label: 'Edit workspace', action: 'KeepEditing(w1)', values: 'work[w1]=q 0 snap[w1]=q 1'},
      {label: 'Promote change', action: 'Promote(w1)', values: 'deployed=[q 0, clean] proof=1 ver=1', failed: 'Untested bytes shipped',
        cause: 'The running version has quality 0, justified by a score of 1 measured on different bytes.'},
    ],
  },
  cas: {
    summary: 'With CompareAndSwap = FALSE, both workers take baseline 0. Worker 2 promotes quality 2. Worker 1 then compares its score of 1 with its stale baseline of 0, passes, and overwrites. NoRegression is violated in 7 states.',
    steps: [
      {label: 'Start', action: 'Init', values: 'deployed=[q 0, clean] ver=0'},
      {label: 'Propose change', action: 'Propose(w1)', values: 'baseQ[w1]=0 baseV[w1]=0'},
      {label: 'Run benchmark', action: 'Evaluate(w1)', values: 'score[w1]=1'},
      {label: 'Propose change', action: 'Propose(w2)', values: 'baseQ[w2]=0 baseV[w2]=0'},
      {label: 'Run benchmark', action: 'Evaluate(w2)', values: 'score[w2]=2'},
      {label: 'Promote change', action: 'Promote(w2)', values: 'deployed=[q 2, clean] ver=1'},
      {label: 'Promote change', action: 'Promote(w1)', values: 'deployed=[q 1, clean] ver=2', failed: 'Quality dropped',
        cause: 'Score 1 beat the stale baseline 0, so quality went from 2 down to 1.'},
    ],
  },
  halt: {
    summary: 'With HaltAtCommit = FALSE, halt is only checked when a run starts. The human halts after worker 1 is scored, and the promotion still lands. HaltIsFinal is violated in 5 states.',
    steps: [
      {label: 'Start', action: 'Init', values: 'deployed=[q 0, clean] halted=FALSE'},
      {label: 'Propose change', action: 'Propose(w1)', values: 'halted=FALSE'},
      {label: 'Run benchmark', action: 'Evaluate(w1)', values: 'score[w1]=1'},
      {label: 'Halt loop', action: 'Halt', values: 'halted=TRUE'},
      {label: 'Promote change', action: 'Promote(w1)', values: 'deployed=[q 1, clean] halted=TRUE ver=1', failed: 'Deployed after halt',
        cause: 'The halt flag was read before the promote transaction, not inside it.'},
    ],
  },
};
