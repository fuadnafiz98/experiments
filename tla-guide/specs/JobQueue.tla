---------------------------- MODULE JobQueue ----------------------------
(* Background workers take "charge the customer" jobs from a queue with *)
(* a lease (visibility timeout). A slow worker can lose its lease while *)
(* it is still running.                                                 *)
EXTENDS Naturals
CONSTANTS Workers, Jobs,
          Fencing,      \* commit only if our lease token is still current
          IdemKey,      \* send job id as idempotency key to payment API
          MaxTimeouts, MaxCrashes
None == "none"

VARIABLES status,  \* job -> "queued" | "leased" | "done"
          token,   \* job -> lease number, bumped on every lease
          wpc,     \* worker -> "idle" | "charge" | "commit"
          wjob, wtok,
          charges, \* job -> how many times the card was actually charged
          shipped, \* job -> how many shipment rows were inserted
          timeouts, crashes
vars == <<status, token, wpc, wjob, wtok, charges, shipped, timeouts, crashes>>

Init == /\ status = [j \in Jobs |-> "queued"] /\ token = [j \in Jobs |-> 0]
        /\ wpc = [w \in Workers |-> "idle"] /\ wjob = [w \in Workers |-> None]
        /\ wtok = [w \in Workers |-> 0]     /\ charges = [j \in Jobs |-> 0]
        /\ shipped = [j \in Jobs |-> 0]
        /\ timeouts = 0 /\ crashes = 0

Lease(w, j) == /\ wpc[w] = "idle" /\ status[j] = "queued"
               /\ status' = [status EXCEPT ![j] = "leased"]
               /\ token'  = [token  EXCEPT ![j] = @ + 1]
               /\ wpc'  = [wpc  EXCEPT ![w] = "charge"]
               /\ wjob' = [wjob EXCEPT ![w] = j]
               /\ wtok' = [wtok EXCEPT ![w] = token[j] + 1]
               /\ UNCHANGED <<charges, timeouts, crashes, shipped>>

\* await stripe.charges.create({...}, { idempotencyKey: IdemKey ? job.id : undefined })
Charge(w) == LET j == wjob[w] IN
             /\ wpc[w] = "charge"
             /\ charges' = [charges EXCEPT ![j] = IF IdemKey THEN 1 ELSE @ + 1]
             /\ wpc' = [wpc EXCEPT ![w] = "commit"]
             /\ UNCHANGED <<status, token, wjob, wtok, timeouts, crashes, shipped>>

\* BEGIN; UPDATE jobs SET status='done' WHERE id=$j [AND lease_token=$tok AND status='leased'];
\*        if 1 row updated: INSERT INTO shipments ...; COMMIT
Commit(w) == LET j == wjob[w] IN
             /\ wpc[w] = "commit"
             /\ IF ~Fencing \/ (status[j] = "leased" /\ token[j] = wtok[w])
                  THEN /\ status'  = [status EXCEPT ![j] = "done"]
                       /\ shipped' = [shipped EXCEPT ![j] = @ + 1]
                  ELSE UNCHANGED <<status, shipped>>  \* 0 rows updated: give up
             /\ wpc' = [wpc EXCEPT ![w] = "idle"] /\ wjob' = [wjob EXCEPT ![w] = None]
             /\ UNCHANGED <<token, wtok, charges, timeouts, crashes>>

\* A worker process dies (deploy, OOM). Its lease is left behind.
Crash(w) == /\ wpc[w] # "idle" /\ crashes < MaxCrashes
            /\ crashes' = crashes + 1
            /\ wpc' = [wpc EXCEPT ![w] = "idle"] /\ wjob' = [wjob EXCEPT ![w] = None]
            /\ UNCHANGED <<status, token, wtok, charges, timeouts, shipped>>

Holder(j) == {w \in Workers : wjob[w] = j /\ wtok[w] = token[j]}
\* Lease timer fires. Either the holder is gone (orphaned), or it is just slow (GC pause).
ExpireOrphan(j) == /\ status[j] = "leased" /\ Holder(j) = {}
                   /\ status' = [status EXCEPT ![j] = "queued"]
                   /\ UNCHANGED <<token, wpc, wjob, wtok, charges, timeouts, crashes, shipped>>
ExpireSlow(j)   == /\ status[j] = "leased" /\ Holder(j) # {} /\ timeouts < MaxTimeouts
                   /\ timeouts' = timeouts + 1
                   /\ status' = [status EXCEPT ![j] = "queued"]
                   /\ UNCHANGED <<token, wpc, wjob, wtok, charges, crashes, shipped>>

AllDone == (\A j \in Jobs : status[j] = "done") /\ (\A w \in Workers : wpc[w] = "idle")
Next == \/ \E w \in Workers : \/ Charge(w) \/ Commit(w) \/ Crash(w)
                              \/ \E j \in Jobs : Lease(w, j)
        \/ \E j \in Jobs : ExpireOrphan(j) \/ ExpireSlow(j)
        \/ (AllDone /\ UNCHANGED vars)

Fairness == /\ \A w \in Workers : WF_vars(Charge(w)) /\ WF_vars(Commit(w))
                                  /\ WF_vars(\E j \in Jobs : Lease(w, j))
            /\ \A j \in Jobs : WF_vars(ExpireOrphan(j))
Spec == Init /\ [][Next]_vars /\ Fairness

ChargedAtMostOnce == \A j \in Jobs : charges[j] <= 1
ShippedAtMostOnce == \A j \in Jobs : shipped[j] <= 1
DoneMeansCharged  == \A j \in Jobs : status[j] = "done" => charges[j] >= 1
EveryJobFinishes  == <>(\A j \in Jobs : status[j] = "done")
=============================================================================
