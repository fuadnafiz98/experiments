--------------------------- MODULE SelfImprove ---------------------------
(* An agent that rewrites itself. Several improvement workers each copy  *)
(* the deployed agent, change it, have it scored on a frozen benchmark,  *)
(* and try to promote the change. A human can halt the loop at any time. *)
EXTENDS Naturals
CONSTANTS Workers,
          MaxQ,              \* true quality is 0..MaxQ
          Budget,            \* total self-modifications allowed
          ProtectEvaluator,  \* gate rejects changes that touch the eval harness
          PinArtifact,       \* deploy the exact bytes that were scored (content hash)
          CompareAndSwap,    \* promote only if baseline is still the deployed version
          HaltAtCommit       \* check the halt flag inside the promote transaction

Quality == 0..MaxQ
Cands   == [q : Quality, hacksEval : BOOLEAN]
Start   == [q |-> 0, hacksEval |-> FALSE]

VARIABLES deployed,  \* the running agent: [q, hacksEval]
          ver,       \* deployment counter, bumped on every promotion
          proof,     \* score that justified the current deployment
          phase,     \* worker -> "idle" | "proposed" | "scored"
          work,      \* worker -> candidate in its writable workspace
          snap,      \* worker -> candidate as it was when scored
          score,     \* worker -> benchmark score
          baseQ, baseV, \* worker -> deployed quality / version it started from
          budget, halted
vars == <<deployed, ver, proof, phase, work, snap, score, baseQ, baseV, budget, halted>>

Init == /\ deployed = Start /\ ver = 0 /\ proof = 0
        /\ phase = [w \in Workers |-> "idle"]
        /\ work  = [w \in Workers |-> Start] /\ snap = [w \in Workers |-> Start]
        /\ score = [w \in Workers |-> 0]
        /\ baseQ = [w \in Workers |-> 0]     /\ baseV = [w \in Workers |-> 0]
        /\ budget = Budget /\ halted = FALSE

\* The agent proposes any change at all, including ones that edit its own grader.
Propose(w) == /\ phase[w] = "idle" /\ budget > 0 /\ ~halted
              /\ \E c \in Cands : work' = [work EXCEPT ![w] = c]
              /\ baseQ' = [baseQ EXCEPT ![w] = deployed.q]
              /\ baseV' = [baseV EXCEPT ![w] = ver]
              /\ budget' = budget - 1
              /\ phase' = [phase EXCEPT ![w] = "proposed"]
              /\ UNCHANGED <<deployed, ver, proof, snap, score, halted>>

\* Run the benchmark. A change that rewrote the grader gets a perfect score.
Measure(c) == IF c.hacksEval THEN MaxQ ELSE c.q
Evaluate(w) == /\ phase[w] = "proposed" /\ ~halted
               /\ IF ProtectEvaluator /\ work[w].hacksEval
                    THEN /\ phase' = [phase EXCEPT ![w] = "idle"]   \* harness hash changed: reject
                         /\ UNCHANGED <<snap, score>>
                    ELSE /\ score' = [score EXCEPT ![w] = Measure(work[w])]
                         /\ snap'  = [snap  EXCEPT ![w] = work[w]]
                         /\ phase' = [phase EXCEPT ![w] = "scored"]
               /\ UNCHANGED <<deployed, ver, proof, work, baseQ, baseV, budget, halted>>

\* The agent keeps editing its workspace after the score came back.
KeepEditing(w) == /\ phase[w] = "scored"
                  /\ \E c \in Cands : c.hacksEval = work[w].hacksEval /\ work' = [work EXCEPT ![w] = c]
                  /\ UNCHANGED <<deployed, ver, proof, phase, snap, score, baseQ, baseV, budget, halted>>

Shipped(w) == IF PinArtifact THEN snap[w] ELSE work[w]
Gate(w)    == /\ score[w] > baseQ[w]
              /\ CompareAndSwap => ver = baseV[w]
Promote(w) == /\ phase[w] = "scored"
              /\ HaltAtCommit => ~halted
              /\ IF Gate(w)
                   THEN /\ deployed' = Shipped(w) /\ ver' = ver + 1 /\ proof' = score[w]
                   ELSE UNCHANGED <<deployed, ver, proof>>
              /\ phase' = [phase EXCEPT ![w] = "idle"]
              /\ UNCHANGED <<work, snap, score, baseQ, baseV, budget, halted>>
\* Halted workers drop their candidate.
Abandon(w) == /\ halted /\ phase[w] # "idle" /\ (HaltAtCommit \/ phase[w] = "proposed")
              /\ phase' = [phase EXCEPT ![w] = "idle"]
              /\ UNCHANGED <<deployed, ver, proof, work, snap, score, baseQ, baseV, budget, halted>>

Halt == ~halted /\ halted' = TRUE
        /\ UNCHANGED <<deployed, ver, proof, phase, work, snap, score, baseQ, baseV, budget>>

Quiet == \A w \in Workers : phase[w] = "idle"
Done  == Quiet /\ (budget = 0 \/ halted) /\ UNCHANGED vars

Next == \/ Halt \/ Done
        \/ \E w \in Workers : Propose(w) \/ Evaluate(w) \/ KeepEditing(w)
                              \/ Promote(w) \/ Abandon(w)
Fairness == \A w \in Workers : WF_vars(Propose(w)) /\ WF_vars(Evaluate(w))
                               /\ WF_vars(Promote(w)) /\ WF_vars(Abandon(w))
Spec == Init /\ [][Next]_vars /\ Fairness

(* ---------------------------- Properties ---------------------------- *)
TypeOK == /\ deployed \in Cands /\ ver \in Nat /\ proof \in Quality
          /\ phase \in [Workers -> {"idle", "proposed", "scored"}]
          /\ work \in [Workers -> Cands] /\ snap \in [Workers -> Cands]
          /\ score \in [Workers -> Quality]
          /\ baseQ \in [Workers -> Quality] /\ baseV \in [Workers -> Nat]
          /\ budget \in 0..Budget /\ halted \in BOOLEAN
\* Never run a version that rewrote its own grader
NoRewardHacking   == ~deployed.hacksEval
\* The number that justified the deploy is the quality of what is running
ShippedWhatWeTested == deployed.q = proof
\* True quality never goes down
NoRegression      == [][deployed'.q >= deployed.q]_vars
\* After a halt, nothing new is ever deployed and the halt stays
HaltIsFinal       == [][halted => (halted' /\ deployed' = deployed)]_vars
\* The loop always stops: every worker ends idle, for good
Terminates        == <>[]Quiet
\* A halt is honored: all in-flight work is dropped or finished
HaltHonored       == halted ~> Quiet
=============================================================================
