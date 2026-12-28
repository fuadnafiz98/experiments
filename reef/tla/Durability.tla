---- MODULE Durability ----
EXTENDS Naturals, Sequences, FiniteSets

CONSTANTS Names, Keys, What, MaxCrashes, MaxFaults, Retries, Together

VARIABLES disk, tx, client, run, recovery, up, crashes, faults, history

vars == <<disk, tx, client, run, recovery, up, crashes, faults, history>>

Requests == DOMAIN What
Writes == {r \in Requests : What[r].kind \in {"put", "clear", "bad", "drop"}}
Copies == {r \in Requests : What[r].kind = "copy"}
Recalls == {r \in Requests : What[r].kind = "recall"}
Tokens == Copies \cup Recalls
Workers == {"task", "recovery", "retry"}
Active == {"start", "begun", "seen", "failing"}

NoRows == [k \in Keys |-> 0]
Waiting == [code |-> 0, rows |-> NoRows]
Success(rows) == [code |-> 200, rows |-> rows]
Failure(code) == [code |-> code, rows |-> NoRows]

NoOp == [state |-> "none", pending |-> FALSE, lives |-> <<0, 0>>, result |-> Waiting]
Gone == [NoOp EXCEPT !.state = "gone"]
Resting == [phase |-> "idle", tries |-> 0, seen |-> Waiting]
At(phase, tries, seen) == [phase |-> phase, tries |-> tries, seen |-> seen]

NoTx == [role |-> "none", of |-> 0, goal |-> "none", db |-> 0, left |-> {}, before |-> 0, group |-> <<>>]
Begun(role, r, goal, db, left) ==
    [role |-> role, of |-> r, goal |-> goal, db |-> db, left |-> left, before |-> 0, group |-> <<>>]
Free == up /\ tx = NoTx

Source(t) == IF t \in Copies THEN What[t].source ELSE What[t].name
Lives(db, t) == <<db.life[What[t].name], db.life[Source(t)]>>

Create(db, n) ==
    IF db.live[n] THEN db ELSE [db EXCEPT !.live[n] = TRUE, !.life[n] = @ + 1]
Drop(db, n) ==
    IF db.live[n]
    THEN [db EXCEPT !.live[n] = FALSE, !.life[n] = @ + 1, !.rows[n] = NoRows]
    ELSE db
Forget(db, n) ==
    [db EXCEPT !.ops = [t \in Requests |->
        IF What[t].name = n /\ db.ops[t].state # "none" THEN Gone ELSE db.ops[t]]]
Finished(db, t, result) ==
    [db EXCEPT !.ops[t].state = "finished", !.ops[t].pending = FALSE, !.ops[t].result = result]

Init ==
    /\ disk = [live |-> [n \in Names |-> FALSE],
               life |-> [n \in Names |-> 0],
               rows |-> [n \in Names |-> NoRows],
               ops |-> [t \in Requests |-> NoOp]]
    /\ tx = NoTx
    /\ client = [r \in Requests |-> "new"]
    /\ run = [w \in Workers |-> [t \in Requests |-> Resting]]
    /\ recovery = "listing"
    /\ up = TRUE
    /\ crashes = 0
    /\ faults = 0
    /\ history = <<>>

Shared == {r \in Requests : What[r].kind \in {"put", "clear", "bad"}}
Member(r, before, group) ==
    [Begun("client", r, "write", Create(before, What[r].name), What[r].keys)
        EXCEPT !.before = before, !.group = group]
Between(before, group) == [Begun("group", 0, "write", before, {}) EXCEPT !.group = group]

RequestTx(r) ==
    LET n == What[r].name IN
    CASE r \in Shared -> Member(r, disk, <<>>)
      [] What[r].kind = "drop" ->
            Begun("client", r, "write", Forget(Drop(disk, n), n), {})
      [] OTHER ->
            Begun("client", r, "enqueue",
                  [disk EXCEPT !.ops[r] = [state |-> "queued", pending |-> TRUE,
                                           lives |-> Lives(disk, r), result |-> Waiting]], {})

OpenRequest(r) ==
    /\ Free
    /\ client[r] = "new"
    /\ client' = [client EXCEPT ![r] = "open"]
    /\ tx' = RequestTx(r)
    /\ UNCHANGED <<disk, run, recovery, up, crashes, faults, history>>

StoreRow(k) ==
    /\ up
    /\ k \in tx.left
    /\ LET n == What[tx.of].name
           value == CASE tx.goal = "copy" -> disk.rows[Source(tx.of)][k]
                      [] What[tx.of].kind = "clear" -> 0
                      [] OTHER -> tx.of
       IN tx' = [tx EXCEPT !.db.rows[n][k] = value, !.left = @ \ {k}]
    /\ UNCHANGED <<disk, client, run, recovery, up, crashes, faults, history>>

Invalid(r) ==
    \/ What[r].kind = "bad"
    \/ /\ What[r].kind \in {"recall", "clear", "drop"}
       /\ ~(IF r \in Shared THEN tx.before ELSE disk).live[What[r].name]

Done ==
    \/ tx.role = "group"
    \/ /\ tx.role = "client"
       /\ tx.left = {}
       /\ ~Invalid(tx.of)
Members == IF tx.role = "client" THEN Append(tx.group, tx.of) ELSE tx.group
In(group) == {group[i] : i \in DOMAIN group}

Join(r) ==
    /\ up
    /\ Done
    /\ tx.goal = "write"
    /\ In(Members) \subseteq Shared
    /\ Len(Members) < Together
    /\ r \in Shared
    /\ client[r] = "new"
    /\ client' = [client EXCEPT ![r] = "open"]
    /\ tx' = Member(r, tx.db, Members)
    /\ UNCHANGED <<disk, run, recovery, up, crashes, faults, history>>

CommitRequest ==
    /\ up
    /\ Done
    /\ disk' = tx.db
    /\ tx' = NoTx
    /\ client' = [r \in Requests |-> IF r \in In(Members) THEN "committed" ELSE client[r]]
    /\ history' = history \o SelectSeq(Members, LAMBDA r : r \in Writes)
    /\ UNCHANGED <<run, recovery, up, crashes, faults>>

TakenBack == IF tx.group = <<>> THEN NoTx ELSE Between(tx.before, tx.group)

RefuseRequest ==
    /\ up
    /\ tx.role = "client"
    /\ Invalid(tx.of)
    /\ tx' = TakenBack
    /\ client' = [client EXCEPT ![tx.of] = "refused"]
    /\ UNCHANGED <<disk, run, recovery, up, crashes, faults, history>>

Respond(r) ==
    /\ up
    /\ client[r] = "committed"
    /\ client' = [client EXCEPT ![r] = "acked"]
    /\ run' = IF r \in Tokens
              THEN [run EXCEPT !["task"][r] = At("start", 0, Waiting)]
              ELSE run
    /\ UNCHANGED <<disk, tx, recovery, up, crashes, faults, history>>

ListPending ==
    /\ up
    /\ recovery = "listing"
    /\ recovery' = "working"
    /\ run' = [run EXCEPT !["recovery"] = [t \in Requests |->
                IF disk.ops[t].pending THEN At("listed", 0, Waiting) ELSE Resting]]
    /\ UNCHANGED <<disk, tx, client, up, crashes, faults, history>>

MayStart(w, t) ==
    \/ run[w][t].phase = "start"
    \/ /\ w = "recovery"
       /\ run[w][t].phase = "listed"
       /\ \A other \in Tokens : run[w][other].phase \notin Active

CopyFailure(t) ==
    LET op == disk.ops[t] IN
    CASE Lives(disk, t) # op.lives -> 409
      [] ~disk.live[Source(t)] -> 404
      [] Source(t) = What[t].name \/ disk.rows[What[t].name] # NoRows -> 400
      [] OTHER -> 0

CopyTx(w, t) ==
    LET n == What[t].name
        rows == disk.rows[Source(t)]
        code == CopyFailure(t)
    IN IF code # 0
       THEN Begun(w, t, "copy", Finished(disk, t, Failure(code)), {})
       ELSE Begun(w, t, "copy", Finished(Create(Drop(disk, n), n), t, Success(rows)),
                  {k \in Keys : rows[k] # 0})

FinishTx(w, t) ==
    LET result == IF Lives(disk, t) # disk.ops[t].lives THEN Failure(409) ELSE run[w][t].seen
    IN Begun(w, t, "finish", Finished(disk, t, result), {})

RunTx(w, t) ==
    CASE run[w][t].phase \in {"start", "listed"} ->
            Begun(w, t, "begin", [disk EXCEPT !.ops[t].state = "working"], {})
      [] run[w][t].phase = "begun" -> CopyTx(w, t)
      [] run[w][t].phase = "seen" -> FinishTx(w, t)
      [] OTHER -> Begun(w, t, "mark", Finished(disk, t, run[w][t].seen), {})

OpenRun(w, t) ==
    /\ Free
    /\ \/ MayStart(w, t)
       \/ run[w][t].phase \in {"seen", "failing"}
       \/ run[w][t].phase = "begun" /\ t \in Copies
    /\ IF disk.ops[t].pending
       THEN /\ tx' = RunTx(w, t)
            /\ run' = [run EXCEPT ![w][t].phase = IF @ = "listed" THEN "start" ELSE @]
       ELSE /\ tx' = tx
            /\ run' = [run EXCEPT ![w][t] = Resting]
    /\ UNCHANGED <<disk, client, recovery, up, crashes, faults, history>>

Evaluate(w, t) ==
    /\ up
    /\ t \in Recalls
    /\ run[w][t].phase = "begun"
    /\ LET n == What[t].name
           seen == CASE disk.ops[t].state \in {"gone", "finished"} -> run[w][t].seen
                     [] Lives(disk, t) # disk.ops[t].lives -> Failure(409)
                     [] ~disk.live[n] -> Failure(404)
                     [] OTHER -> Success(disk.rows[n])
       IN run' = [run EXCEPT ![w][t].phase = "seen", ![w][t].seen = seen]
    /\ UNCHANGED <<disk, tx, client, recovery, up, crashes, faults, history>>

CommitRun ==
    /\ up
    /\ tx.role \in Workers
    /\ tx.left = {}
    /\ disk' = tx.db
    /\ tx' = NoTx
    /\ run' = [run EXCEPT ![tx.role][tx.of] =
                IF tx.goal = "begin" THEN [@ EXCEPT !.phase = "begun"] ELSE Resting]
    /\ history' = IF tx.goal = "copy" /\ tx.db.ops[tx.of].result.code = 200
                  THEN Append(history, tx.of) ELSE history
    /\ UNCHANGED <<client, recovery, up, crashes, faults>>

HandOver(w, t) ==
    [run EXCEPT ![w][t] = Resting,
                !["retry"][t] = IF @.phase = "idle" THEN At("start", 0, Waiting) ELSE @]

AfterFault(w, t, storage) ==
    LET tries == run[w][t].tries IN
    CASE ~storage -> [run EXCEPT ![w][t] = At("failing", tries, Failure(500))]
      [] w = "retry" -> [run EXCEPT ![w][t] = At("start", 0, Waiting)]
      [] w = "task" /\ tries < Retries -> [run EXCEPT ![w][t] = At("start", tries + 1, Waiting)]
      [] OTHER -> HandOver(w, t)

Fault(storage) ==
    /\ up
    /\ faults < MaxFaults
    /\ faults' = faults + 1
    /\ \/ /\ tx.role = "client"
          /\ client' = [client EXCEPT ![tx.of] = "refused"]
          /\ tx' = TakenBack
          /\ run' = run
       \/ /\ tx.role \in {"client", "group"}
          /\ tx.group # <<>>
          /\ client' = [r \in Requests |->
                IF r = tx.of \/ r \in In(tx.group) THEN "refused" ELSE client[r]]
          /\ tx' = NoTx
          /\ run' = run
       \/ /\ tx.role \in Workers
          /\ storage \/ tx.goal # "mark"
          /\ tx' = NoTx
          /\ run' = AfterFault(tx.role, tx.of, storage)
          /\ client' = client
       \/ \E w \in Workers, t \in Tokens :
          /\ MayStart(w, t) \/ run[w][t].phase \in {"begun", "seen", "failing"}
          /\ storage \/ run[w][t].phase # "failing"
          /\ ~(tx.role = w /\ tx.of = t)
          /\ run' = AfterFault(w, t, storage)
          /\ UNCHANGED <<tx, client>>
    /\ UNCHANGED <<disk, recovery, up, crashes, history>>

Expire(t) ==
    /\ Free
    /\ disk.ops[t].state = "finished"
    /\ disk' = [disk EXCEPT !.ops[t] = Gone]
    /\ UNCHANGED <<tx, client, run, recovery, up, crashes, faults, history>>

Crash ==
    /\ up
    /\ crashes < MaxCrashes
    /\ up' = FALSE
    /\ crashes' = crashes + 1
    /\ tx' = NoTx
    /\ client' = [r \in Requests |-> IF client[r] \in {"open", "committed"} THEN "lost" ELSE client[r]]
    /\ run' = [w \in Workers |-> [t \in Requests |-> Resting]]
    /\ recovery' = "off"
    /\ UNCHANGED <<disk, faults, history>>

Restart ==
    /\ ~up
    /\ up' = TRUE
    /\ recovery' = "listing"
    /\ UNCHANGED <<disk, tx, client, run, crashes, faults, history>>

Next ==
    \/ \E r \in Requests : OpenRequest(r) \/ Join(r) \/ Respond(r)
    \/ \E k \in Keys : StoreRow(k)
    \/ CommitRequest \/ RefuseRequest
    \/ ListPending
    \/ \E w \in Workers, t \in Tokens : OpenRun(w, t) \/ Evaluate(w, t)
    \/ CommitRun
    \/ Fault(TRUE) \/ Fault(FALSE)
    \/ \E t \in Tokens : Expire(t)
    \/ Crash \/ Restart

Spec == Init /\ [][Next]_vars

Fairness ==
    /\ WF_vars(Restart) /\ WF_vars(ListPending)
    /\ WF_vars(\E k \in Keys : StoreRow(k))
    /\ WF_vars(CommitRequest) /\ WF_vars(RefuseRequest) /\ WF_vars(CommitRun)
    /\ \A r \in Requests : WF_vars(Respond(r))
    /\ \A w \in Workers, t \in Tokens : WF_vars(OpenRun(w, t)) /\ WF_vars(Evaluate(w, t))

FairSpec == Spec /\ Fairness

InHistory(r) == \E i \in DOMAIN history : history[i] = r

Nothing == [n \in Names |-> [live |-> FALSE, rows |-> NoRows]]

Whole(data, r) ==
    LET n == What[r].name IN
    CASE What[r].kind \in {"put", "clear"} ->
            LET value == IF What[r].kind = "put" THEN r ELSE 0
            IN [data EXCEPT ![n] = [live |-> TRUE,
                rows |-> [k \in Keys |-> IF k \in What[r].keys THEN value ELSE data[n].rows[k]]]]
      [] What[r].kind = "copy" -> [data EXCEPT ![n] = data[Source(r)]]
      [] OTHER -> [data EXCEPT ![n] = Nothing[n]]

RECURSIVE Replay(_)
Replay(log) ==
    IF log = <<>> THEN Nothing ELSE Whole(Replay(SubSeq(log, 1, Len(log) - 1)), log[Len(log)])

Stored == [n \in Names |-> [live |-> disk.live[n], rows |-> disk.rows[n]]]

TypeOK ==
    /\ disk.live \in [Names -> BOOLEAN]
    /\ disk.life \in [Names -> 0..2 * Cardinality(Requests)]
    /\ disk.rows \in [Names -> [Keys -> 0..Cardinality(Requests)]]
    /\ \A t \in Requests :
        /\ disk.ops[t].state \in {"none", "queued", "working", "finished", "gone"}
        /\ disk.ops[t].result.code \in {0, 200, 400, 404, 409, 500}
    /\ client \in [Requests -> {"new", "open", "committed", "acked", "refused", "lost"}]
    /\ \A w \in Workers, t \in Requests :
        run[w][t].phase \in Active \cup {"idle", "listed"}
    /\ recovery \in {"off", "listing", "working"}
    /\ tx.role \in {"none", "client", "group"} \cup Workers
    /\ Len(tx.group) <= Together

NothingIsAnsweredBeforeTheCommit ==
    \A r \in In(tx.group) \cup (IF tx.role = "client" THEN {tx.of} ELSE {}) : client[r] = "open"

OnlyWholeWritesAreStored == Stored = Replay(history)

AcknowledgedIsStored ==
    \A r \in Requests : client[r] = "acked" =>
        IF r \in Tokens THEN disk.ops[r].state # "none" ELSE InHistory(r)

RefusedLeavesNothing ==
    \A r \in Requests : client[r] = "refused" => ~InHistory(r) /\ disk.ops[r].state = "none"

NoEffectTwice ==
    \A i, j \in DOMAIN history : history[i] = history[j] => i = j

PendingUntilFinished ==
    \A t \in Tokens : disk.ops[t].pending <=> disk.ops[t].state \in {"queued", "working"}

ResultOnlyWhenComplete ==
    \A t \in Tokens : LET op == disk.ops[t] IN
        /\ op.result.code # 0 <=> op.state = "finished"
        /\ t \in Copies /\ op.state = "finished" => (op.result.code = 200 <=> InHistory(t))
        /\ op.pending => ~InHistory(t)

RecallSawOneCommittedState ==
    \A t \in Recalls : disk.ops[t].result.code = 200 =>
        \E i \in 0..Len(history) :
            LET data == Replay(SubSeq(history, 1, i))[What[t].name]
            IN data.live /\ data.rows = disk.ops[t].result.rows

SomebodyOwnsEveryPendingOperation ==
    \A t \in Tokens : disk.ops[t].pending =>
        \/ ~up \/ recovery = "listing" \/ client[t] = "committed"
        \/ \E w \in Workers : run[w][t].phase \in Active \cup {"listed"}

HistoryOnlyGrows ==
    [][Len(history') >= Len(history) /\ SubSeq(history', 1, Len(history)) = history]_vars

FinishedIsFinal ==
    [][\A t \in Tokens : disk.ops[t].state \in {"finished", "gone"} =>
        disk'.ops[t] \in {disk.ops[t], Gone}]_vars

EveryOperationCompletes == \A t \in Tokens : disk.ops[t].pending ~> ~disk.ops[t].pending

EveryRequestIsAnswered ==
    \A r \in Requests : client[r] \in {"open", "committed"} ~> client[r] \in {"acked", "refused", "lost"}

Put(n, keys) == [kind |-> "put", name |-> n, keys |-> keys, source |-> n]
Clear(n, keys) == [kind |-> "clear", name |-> n, keys |-> keys, source |-> n]
Bad(n, keys) == [kind |-> "bad", name |-> n, keys |-> keys, source |-> n]
Remove(n) == [kind |-> "drop", name |-> n, keys |-> {}, source |-> n]
Copy(n, source) == [kind |-> "copy", name |-> n, keys |-> {}, source |-> source]
Recall(n) == [kind |-> "recall", name |-> n, keys |-> {}, source |-> n]

Mixed == <<Put("a", {1, 2}), Remove("a"), Copy("b", "a"), Recall("a")>>
Rivals == <<Put("a", {1, 2}), Copy("b", "a"), Copy("b", "a"), Bad("b", {1, 2})>>
Emptied == <<Put("a", {1, 2}), Clear("a", {1, 2}), Recall("a"), Copy("a", "b"), Put("b", {1})>>
Grouped == <<Put("a", {1, 2}), Clear("a", {1}), Bad("a", {2}), Put("b", {1}), Remove("a")>>
Joined == <<Put("a", {1, 2}), Clear("a", {1}), Bad("a", {2}), Put("b", {1})>>
Short == <<Put("a", {1, 2}), Copy("b", "a"), Recall("a")>>
Pair == <<Put("a", {1}), Copy("b", "a")>>
====
