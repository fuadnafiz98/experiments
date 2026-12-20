------------------------ MODULE SelfImproveProof ------------------------
(* Machine-checked proof (TLAPS) that the guarded self-improvement loop  *)
(* is safe for ANY number of workers, ANY budget and ANY quality scale.  *)
EXTENDS SelfImprove, TLAPS

ASSUME Assm == /\ ProtectEvaluator = TRUE /\ PinArtifact = TRUE
               /\ CompareAndSwap = TRUE   /\ HaltAtCommit = TRUE
               /\ MaxQ \in Nat /\ Budget \in Nat

\* Inductive invariant: true initially, and preserved by every step.
Inv == /\ TypeOK
       /\ ~deployed.hacksEval                       \* NoRewardHacking
       /\ deployed.q = proof                        \* ShippedWhatWeTested
       /\ \A w \in Workers :
            /\ phase[w] = "scored" => (~snap[w].hacksEval /\ score[w] = snap[w].q)
            /\ baseV[w] <= ver
            /\ (phase[w] # "idle" /\ baseV[w] = ver) => baseQ[w] = deployed.q

LEMMA InitInv == Init => Inv
  BY Assm DEF Init, Inv, TypeOK, Start, Cands, Quality

LEMMA NextInv == Inv /\ [Next]_vars => Inv'
<1> SUFFICES ASSUME Inv, [Next]_vars PROVE Inv' OBVIOUS
<1> USE Assm DEF Inv, TypeOK, Cands, Quality
<1>1 CASE Halt         BY <1>1 DEF Halt
<1>2 CASE Done         BY <1>2 DEF Done, vars
<1>3 CASE UNCHANGED vars BY <1>3 DEF vars
<1>4 ASSUME NEW w \in Workers, Propose(w) PROVE Inv'
     <2>1 PICK c \in Cands : work' = [work EXCEPT ![w] = c]
          BY <1>4 DEF Propose
     <2>a work' \in [Workers -> Cands]
          BY <2>1
     <2>b budget' \in 0..Budget
          BY <1>4 DEF Propose
     <2>c baseQ' \in [Workers -> Quality] /\ baseV' \in [Workers -> Nat]
          BY <1>4 DEF Propose
     <2>2 TypeOK'
          BY <1>4, <2>a, <2>b, <2>c DEF Propose
     <2>3 \A v \in Workers : (phase'[v] # "idle" /\ baseV'[v] = ver') => baseQ'[v] = deployed'.q
          BY <1>4 DEF Propose
     <2> QED BY <1>4, <2>2, <2>3 DEF Propose
<1>5 ASSUME NEW w \in Workers, Evaluate(w) PROVE Inv'
     BY <1>5 DEF Evaluate, Measure
<1>6 ASSUME NEW w \in Workers, KeepEditing(w) PROVE Inv'
     BY <1>6 DEF KeepEditing
<1>7 ASSUME NEW w \in Workers, Promote(w) PROVE Inv'
     <2>1 CASE Gate(w)
          BY <1>7, <2>1 DEF Promote, Gate, Shipped
     <2>2 CASE ~Gate(w)
          BY <1>7, <2>2 DEF Promote
     <2> QED BY <2>1, <2>2
<1>8 ASSUME NEW w \in Workers, Abandon(w) PROVE Inv'
     BY <1>8 DEF Abandon
<1> QED BY <1>1, <1>2, <1>3, <1>4, <1>5, <1>6, <1>7, <1>8 DEF Next

THEOREM Invariant == Spec => []Inv
  BY InitInv, NextInv, PTL DEF Spec

\* Each step either leaves the agent alone or makes it strictly better.
LEMMA StepMonotone == Inv /\ [Next]_vars => [deployed'.q >= deployed.q]_vars
<1> SUFFICES ASSUME Inv, [Next]_vars PROVE [deployed'.q >= deployed.q]_vars OBVIOUS
<1> USE Assm DEF Inv, TypeOK, Cands, Quality, vars
<1>1 ASSUME NEW w \in Workers, Promote(w) PROVE deployed'.q >= deployed.q
     BY <1>1 DEF Promote, Gate, Shipped
<1> QED BY <1>1 DEF Next, Halt, Done, Propose, Evaluate, KeepEditing, Abandon

THEOREM NoRegressionThm == Spec => NoRegression
  BY Invariant, StepMonotone, PTL DEF Spec, NoRegression

LEMMA StepHalt == Inv /\ [Next]_vars => [halted => (halted' /\ deployed' = deployed)]_vars
  BY Assm DEF Inv, vars, Next, Halt, Done, Propose, Evaluate, KeepEditing, Promote, Abandon

THEOREM HaltIsFinalThm == Spec => HaltIsFinal
  BY Invariant, StepHalt, PTL DEF Spec, HaltIsFinal

THEOREM SafetyInvariants == Spec => [](NoRewardHacking /\ ShippedWhatWeTested)
  BY Invariant, PTL DEF Inv, NoRewardHacking, ShippedWhatWeTested
=============================================================================
