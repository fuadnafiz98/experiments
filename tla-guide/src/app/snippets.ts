// Code shown on the page. Spec excerpts are copied from ../../specs.

export const withdrawBuggy = `const {balance} = await db.one(
  'SELECT balance FROM accounts WHERE id = $1', [id]);   // Check(c)
if (balance >= amount) {
  await db.none(
    'UPDATE accounts SET balance = balance - $1 WHERE id = $2',
    [amount, id]);                                       // Debit(c)
}`;

export const withdrawFixed = `const r = await db.result(
  \`UPDATE accounts SET balance = balance - $1
   WHERE id = $2 AND balance >= $1\`,                    // AtomicDebit(c)
  [amount, id]);
if (r.rowCount === 0) throw new InsufficientFunds();`;

export const withdrawSpecCore = `Check(c) == /\\ ~Atomic /\\ pc[c] = "check"
            /\\ pc' = [pc EXCEPT ![c] = IF balance >= Amount THEN "debit" ELSE "done"]
            /\\ UNCHANGED <<balance, withdrawn>>
Debit(c) == /\\ pc[c] = "debit"
            /\\ balance'   = balance - Amount
            /\\ withdrawn' = withdrawn + Amount
            /\\ pc' = [pc EXCEPT ![c] = "done"]

NoOverdraft    == balance >= 0
MoneyConserved == balance + withdrawn = Initial`;

export const searchBuggy = `useEffect(() => {
  fetch(\`/search?q=\${q}\`)
    .then(r => r.json())
    .then(setResults);            // Respond(r): always show
}, [q]);`;

export const searchFixed = `const latest = useRef(0);
useEffect(() => {
  const id = ++latest.current;
  fetch(\`/search?q=\${q}\`)
    .then(r => r.json())
    .then(r => { if (id === latest.current) setResults(r); });
}, [q]);`;

export const searchSpecCore = `Respond(r) == /\\ r \\in inflight
              /\\ inflight' = inflight \\ {r}
              /\\ shown' = IF IgnoreStale /\\ r # latest THEN shown ELSE r
              /\\ UNCHANGED latest
Spec == Init /\\ [][Next]_vars /\\ WF_vars(\\E r \\in 1..MaxKeys : Respond(r))

SettledIsFresh  == inflight = {} => shown = latest     \\* invariant
NeverGoesBack   == [][shown' >= shown]_vars             \\* action property
EventuallyFresh == <>[](shown = latest)                \\* liveness`;

export const jobFixed = `// Lease(w, j)
const job = await db.one(\`UPDATE jobs SET status = 'leased', lease_token = lease_token + 1,
  lease_until = now() + interval '30 s' WHERE id = (SELECT id FROM jobs WHERE status = 'queued'
  LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING id, lease_token\`);
// Charge(w): the provider deduplicates by key
await stripe.paymentIntents.create({...params}, {idempotencyKey: \`job-\${job.id}\`});
// Commit(w): fenced. Zero rows updated means another worker owns it now
await db.tx(async t => {
  const r = await t.result(\`UPDATE jobs SET status = 'done' WHERE id = $1
    AND lease_token = $2 AND status = 'leased'\`, [job.id, job.lease_token]);
  if (r.rowCount === 1) await t.none('INSERT INTO shipments (job_id) VALUES ($1)', [job.id]);
});`;

export const promote = `Shipped(w) == IF PinArtifact THEN snap[w] ELSE work[w]
Gate(w)    == /\\ score[w] > baseQ[w]
              /\\ CompareAndSwap => ver = baseV[w]
Promote(w) == /\\ phase[w] = "scored"
              /\\ HaltAtCommit => ~halted
              /\\ IF Gate(w)
                   THEN /\\ deployed' = Shipped(w) /\\ ver' = ver + 1 /\\ proof' = score[w]
                   ELSE UNCHANGED <<deployed, ver, proof>>
              /\\ phase' = [phase EXCEPT ![w] = "idle"]
              /\\ UNCHANGED <<work, snap, score, baseQ, baseV, budget, halted>>`;

export const invariant = `Inv == /\\ TypeOK
       /\\ ~deployed.hacksEval                       \\* NoRewardHacking
       /\\ deployed.q = proof                        \\* ShippedWhatWeTested
       /\\ \\A w \\in Workers :
            /\\ phase[w] = "scored" => (~snap[w].hacksEval /\\ score[w] = snap[w].q)
            /\\ baseV[w] <= ver
            /\\ (phase[w] # "idle" /\\ baseV[w] = ver) => baseQ[w] = deployed.q`;

export const proofSkeleton = `LEMMA InitInv == Init => Inv
LEMMA NextInv == Inv /\\ [Next]_vars => Inv'          \\* one case per action
THEOREM Invariant == Spec => []Inv
  BY InitInv, NextInv, PTL DEF Spec
LEMMA StepMonotone == Inv /\\ [Next]_vars => [deployed'.q >= deployed.q]_vars
THEOREM NoRegressionThm == Spec => NoRegression
  BY Invariant, StepMonotone, PTL DEF Spec, NoRegression`;

export const commands = `$ curl -LO https://github.com/tlaplus/tlaplus/releases/download/v1.8.0/tla2tools.jar
$ java -cp tla2tools.jar tlc2.TLC -workers auto -config SelfImproveBugCAS.cfg SelfImprove.tla
$ curl -LO https://github.com/tlaplus/tlapm/releases/download/1.6.0-pre/tlapm-1.6.0-pre-x86_64-linux-gnu.tar.gz
$ tar xzf tlapm-1.6.0-pre-x86_64-linux-gnu.tar.gz
$ ./tlapm/bin/tlapm --threads 4 SelfImproveProof.tla`;

export const cfg = `CONSTANTS Workers = {w1, w2}  MaxQ = 3  Budget = 3
  ProtectEvaluator = TRUE  PinArtifact = TRUE  CompareAndSwap = FALSE  HaltAtCommit = TRUE
SPECIFICATION Spec
INVARIANTS TypeOK NoRewardHacking ShippedWhatWeTested
PROPERTIES NoRegression HaltIsFinal Terminates HaltHonored`;
