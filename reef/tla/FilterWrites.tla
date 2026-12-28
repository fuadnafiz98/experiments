---- MODULE FilterWrites ----
EXTENDS Naturals, Sequences, FiniteSets, TLC

CONSTANTS Writers, Ids, Numbers, Limit, Mode, Requests, InitialDocs, None

ASSUME Mode \in {"snapshot", "locked"}

VARIABLES docs, rev, first, log, pc, req, snap, queue, holder, refusal

vars == <<docs, rev, first, log, pc, req, snap, queue, holder, refusal>>

Attributes == {"n", "m"}

Cell(d, i, a) == IF d[i] = None THEN None ELSE d[i][a]

Merge(row, patch) == [a \in Attributes |-> IF a \in DOMAIN patch THEN patch[a] ELSE row[a]]

Matched(d, wanted, among) == {i \in among : d[i] # None /\ d[i].n \in wanted}

Candidates(d, wanted) == {seen \in SUBSET Ids : Matched(d, wanted, Ids) \subseteq seen}

Pick(found, partial) ==
    IF Cardinality(found) <= Limit THEN {found}
    ELSE IF partial THEN {some \in SUBSET found : Cardinality(some) = Limit}
    ELSE {}

PatchMatches(d, r, del) == Matched(d, r.patchIf, Ids \ del)

SeenOverlaps(d, r, del) ==
    LET overlap == Matched(d, r.patchIf, del) IN
    IF Cardinality(PatchMatches(d, r, del)) > Limit THEN SUBSET overlap ELSE {overlap}

Selections(d, r) ==
    LET deletable == Matched(d, r.deleteIf, Ids) IN
    UNION {{[del |-> del, pat |-> pat, both |-> both,
             remaining |-> \/ Cardinality(deletable) > Limit
                           \/ Cardinality(PatchMatches(d, r, del)) > Limit]
            : pat \in Pick(PatchMatches(d, r, del), r.partial), both \in SeenOverlaps(d, r, del)}
           : del \in Pick(deletable, r.partial)}

Refuses(d, r) == Selections(d, r) = {}

Rechecks(d, r, s) ==
    LET del == Matched(d, r.deleteIf, s.del)
        patchable == Matched(d, r.patchIf, (s.pat \cup s.both) \ del)
    IN {[del |-> del, pat |-> pat, remaining |-> s.remaining \/ Cardinality(patchable) > Limit]
        : pat \in Pick(patchable, r.partial)}

AfterFilters(d, r, s) ==
    [i \in Ids |-> IF i \in s.del THEN None
                   ELSE IF i \in s.pat THEN Merge(d[i], r.patchTo) ELSE d[i]]

NewNumber(row, patch) == IF "n" \in DOMAIN patch THEN patch.n ELSE row.n

UpsertAllowed(row, r, i) == row = None \/ <<row.n, r.upserts[i].n>> \in r.upsertIf

RowPatchAllowed(row, r, i) == row # None /\ <<row.n, NewNumber(row, r.patches[i])>> \in r.rowPatchIf

DeleteAllowed(row, r) == row # None /\ row.n \in r.idDeleteIf

Outcome(d, r, s) ==
    LET mid == AfterFilters(d, r, s)
        up == {i \in DOMAIN r.upserts : UpsertAllowed(mid[i], r, i)}
        row == {i \in DOMAIN r.patches \ s.del : RowPatchAllowed(mid[i], r, i)}
        id == {i \in r.deletes : DeleteAllowed(mid[i], r)}
    IN [del |-> s.del, pat |-> s.pat, remaining |-> s.remaining, up |-> up, row |-> row, id |-> id,
        write |-> [i \in s.del \cup s.pat \cup up \cup row \cup id |->
            IF i \in id THEN None
            ELSE IF i \in up THEN r.upserts[i]
            ELSE IF i \in row THEN Merge(mid[i], r.patches[i])
            ELSE mid[i]]]

Reply(o) == [upserted |-> o.up, patched |-> o.pat \cup o.row, deleted |-> o.del \cup o.id,
             remaining |-> o.remaining]

Store(d, o) == [i \in Ids |-> IF i \in DOMAIN o.write THEN o.write[i] ELSE d[i]]

StartsFrom(d) ==
    /\ docs = d
    /\ first = d
    /\ rev = 0
    /\ log = <<>>
    /\ pc = [w \in Writers |-> "idle"]
    /\ req = [w \in Writers |-> None]
    /\ snap = [w \in Writers |-> None]
    /\ queue = <<>>
    /\ holder = None
    /\ refusal = [w \in Writers |-> None]

Init == \E d \in InitialDocs : StartsFrom(d)

StartWith(w, r) ==
    /\ pc[w] = "idle"
    /\ pc' = [pc EXCEPT ![w] = "started"]
    /\ req' = [req EXCEPT ![w] = r]
    /\ UNCHANGED <<docs, rev, first, log, snap, queue, holder, refusal>>

TwoPhases(w) == Mode = "snapshot" /\ req[w].filtered

ReadWith(w, s) ==
    /\ pc[w] = "started"
    /\ TwoPhases(w)
    /\ s \in Selections(docs, req[w])
    /\ pc' = [pc EXCEPT ![w] = "selected"]
    /\ snap' = [snap EXCEPT ![w] =
           [rev |-> rev, at |-> Len(log), found |-> s, plan |-> Outcome(docs, req[w], s)]]
    /\ UNCHANGED <<docs, rev, first, log, req, queue, holder, refusal>>

Reject(w, why) ==
    /\ pc' = [pc EXCEPT ![w] = "rejected"]
    /\ snap' = [snap EXCEPT ![w] = None]
    /\ refusal' = [refusal EXCEPT ![w] = why]
    /\ UNCHANGED <<docs, rev, first, log, req>>

RefuseSnapshot(w) ==
    /\ pc[w] = "started"
    /\ TwoPhases(w)
    /\ Refuses(docs, req[w])
    /\ Reject(w, "limit")
    /\ UNCHANGED <<queue, holder>>

Enqueue(w) ==
    /\ \/ pc[w] = "selected"
       \/ pc[w] = "started" /\ ~TwoPhases(w)
    /\ pc' = [pc EXCEPT ![w] = "queued"]
    /\ queue' = Append(queue, w)
    /\ UNCHANGED <<docs, rev, first, log, req, snap, holder, refusal>>

Acquire(w) ==
    /\ holder = None
    /\ queue # <<>>
    /\ Head(queue) = w
    /\ holder' = w
    /\ queue' = Tail(queue)
    /\ pc' = [pc EXCEPT ![w] = "holding"]
    /\ UNCHANGED <<docs, rev, first, log, req, snap, refusal>>

GiveUp(w) ==
    /\ pc[w] = "queued"
    /\ queue' = SelectSeq(queue, LAMBDA other : other # w)
    /\ Reject(w, "busy")
    /\ UNCHANGED holder

Commit(w, o, via, at) ==
    /\ docs' = Store(docs, o)
    /\ rev' = IF DOMAIN o.write = {} THEN rev ELSE rev + 1
    /\ log' = Append(log, [w |-> w, req |-> req[w], before |-> docs, via |-> via, at |-> at, o |-> o])
    /\ pc' = [pc EXCEPT ![w] = "committed"]
    /\ snap' = [snap EXCEPT ![w] = None]
    /\ holder' = None
    /\ UNCHANGED <<first, req, queue, refusal>>

CommitPlan(w) ==
    /\ pc[w] = "holding"
    /\ snap[w] # None
    /\ snap[w].rev = rev
    /\ Commit(w, snap[w].plan, "plan", snap[w].at)

CommitAgain(w) ==
    /\ pc[w] = "holding"
    /\ snap[w] # None
    /\ \E s \in Rechecks(docs, req[w], snap[w].found) :
           Commit(w, Outcome(docs, req[w], s), "again", snap[w].at)

RefuseAgain(w) ==
    /\ pc[w] = "holding"
    /\ snap[w] # None
    /\ Rechecks(docs, req[w], snap[w].found) = {}
    /\ Reject(w, "limit")
    /\ holder' = None
    /\ UNCHANGED queue

CommitLocked(w, s) ==
    /\ pc[w] = "holding"
    /\ snap[w] = None
    /\ s \in Selections(docs, req[w])
    /\ Commit(w, Outcome(docs, req[w], s), "locked", Len(log))

RefuseLocked(w) ==
    /\ pc[w] = "holding"
    /\ snap[w] = None
    /\ Refuses(docs, req[w])
    /\ Reject(w, "limit")
    /\ holder' = None
    /\ UNCHANGED queue

Abort(w) ==
    /\ pc[w] = "holding"
    /\ Reject(w, "failed")
    /\ holder' = None
    /\ UNCHANGED queue

Acknowledge(w) ==
    /\ pc[w] = "committed"
    /\ pc' = [pc EXCEPT ![w] = "done"]
    /\ UNCHANGED <<docs, rev, first, log, req, snap, queue, holder, refusal>>

Start(w) == \E r \in Requests : StartWith(w, r)

Read(w) == RefuseSnapshot(w) \/ \E s \in Selections(docs, req[w]) : ReadWith(w, s)

Finish(w) ==
    \/ CommitPlan(w)
    \/ CommitAgain(w)
    \/ RefuseAgain(w)
    \/ RefuseLocked(w)
    \/ \E s \in Selections(docs, req[w]) : CommitLocked(w, s)

Finished == {"done", "rejected"}

Next ==
    \/ \E w \in Writers :
        \/ Start(w)
        \/ pc[w] = "started" /\ Read(w)
        \/ Enqueue(w)
        \/ Acquire(w)
        \/ GiveUp(w)
        \/ pc[w] = "holding" /\ Finish(w)
        \/ Abort(w)
        \/ Acknowledge(w)
    \/ (\A w \in Writers : pc[w] \in Finished) /\ UNCHANGED vars

Fairness ==
    \A w \in Writers :
        /\ WF_vars(pc[w] = "started" /\ Read(w))
        /\ WF_vars(Enqueue(w))
        /\ WF_vars(Acquire(w))
        /\ WF_vars(pc[w] = "holding" /\ Finish(w))
        /\ WF_vars(Acknowledge(w))

Spec == Init /\ [][Next]_vars /\ Fairness

StateAt(k) == IF k = Len(log) THEN docs ELSE log[k + 1].before

Entries == {log[k] : k \in DOMAIN log}

Changed(e) == {i \in Ids : e.before[i] # Store(e.before, e.o)[i]}

FilterHeldAtCommit ==
    \A e \in Entries :
        /\ \A i \in e.o.del : Cell(e.before, i, "n") \in e.req.deleteIf
        /\ \A i \in e.o.pat : Cell(e.before, i, "n") \in e.req.patchIf
        /\ Changed(e) \subseteq e.o.del \cup e.o.pat \cup DOMAIN e.req.upserts
                                \cup DOMAIN e.req.patches \cup e.req.deletes

FilterHeldAtSnapshot ==
    \A e \in Entries :
        /\ \A i \in e.o.del : Cell(StateAt(e.at), i, "n") \in e.req.deleteIf
        /\ \A i \in e.o.pat : Cell(StateAt(e.at), i, "n") \in e.req.patchIf

ConditionHeldAtCommit ==
    \A e \in Entries :
        LET seen == AfterFilters(e.before, e.req, e.o) IN
        /\ \A i \in DOMAIN e.req.upserts : i \in e.o.up <=> UpsertAllowed(seen[i], e.req, i)
        /\ \A i \in DOMAIN e.req.patches :
               i \in e.o.row <=> i \notin e.o.del /\ RowPatchAllowed(seen[i], e.req, i)
        /\ \A i \in e.req.deletes : i \in e.o.id <=> DeleteAllowed(seen[i], e.req)

Assigned(e, i, a) ==
    IF i \in e.o.id \/ i \in e.o.del \ e.o.up THEN {None}
    ELSE IF i \in e.o.up THEN {e.req.upserts[i][a]}
    ELSE IF i \in e.o.row /\ a \in DOMAIN e.req.patches[i] THEN {e.req.patches[i][a]}
    ELSE IF i \in e.o.pat /\ a \in DOMAIN e.req.patchTo THEN {e.req.patchTo[a]}
    ELSE {}

NoLostWrite ==
    \A i \in Ids, a \in Attributes :
        LET setters == {k \in DOMAIN log : Assigned(log[k], i, a) # {}} IN
        IF setters = {} THEN Cell(docs, i, a) = Cell(first, i, a)
        ELSE LET last == CHOOSE k \in setters : \A other \in setters : other <= k
             IN Assigned(log[last], i, a) = {Cell(docs, i, a)}

AnswerIsTrue ==
    \A w \in Writers :
        Cardinality({k \in DOMAIN log : log[k].w = w})
            = IF pc[w] \in {"committed", "done"} THEN 1 ELSE 0

PlanOnlyIfUnchanged == \A e \in Entries : e.via = "plan" => StateAt(e.at) = e.before

SteadyMatchIsChanged ==
    \A k \in DOMAIN log :
        LET e == log[k]
            meanwhile == {StateAt(j) : j \in e.at .. k - 1}
            always(i, wanted) == \A d \in meanwhile : Cell(d, i, "n") \in wanted
        IN e.req.filtered /\ ~e.o.remaining =>
            /\ \A i \in Ids : always(i, e.req.deleteIf) => i \in e.o.del
            /\ \A i \in Ids : always(i, e.req.patchIf \ e.req.deleteIf) => i \in e.o.pat

CandidatesSuffice ==
    \A w \in Writers : pc[w] = "started" /\ TwoPhases(w) =>
        \A wanted \in {req[w].deleteIf, req[w].patchIf} : \A seen \in Candidates(docs, wanted) :
            Matched(docs, wanted, seen) = Matched(docs, wanted, Ids)

OneHolder ==
    /\ \A w \in Writers : pc[w] = "holding" <=> holder = w
    /\ \A w \in Writers : pc[w] = "queued" <=> \E k \in DOMAIN queue : queue[k] = w
    /\ \A j, k \in DOMAIN queue : queue[j] = queue[k] => j = k

OutcomeOf(w) == (CHOOSE e \in Entries : e.w = w).o

RECURSIVE Serial(_, _)
Serial(d, left) ==
    IF left = {} THEN d = docs
    ELSE \E w \in left :
        IF pc[w] = "rejected" THEN Refuses(d, req[w]) /\ Serial(d, left \ {w})
        ELSE \E s \in Selections(d, req[w]) :
            LET o == Outcome(d, req[w], s) IN
            /\ Reply(o) = Reply(OutcomeOf(w))
            /\ Serial(Store(d, o), left \ {w})

Serialisable ==
    Serial(first, {w \in Writers : pc[w] \in {"committed", "done"} \/ refusal[w] = "limit"})

SerialInCommitOrder ==
    \A e \in Entries : \E s \in Selections(e.before, e.req) : Outcome(e.before, e.req, s) = e.o

EveryWriteFinishes == \A w \in Writers : pc[w] = "started" ~> pc[w] \in Finished

OverlapIsPatched ==
    \A k \in DOMAIN log :
        LET e == log[k] IN
        e.req.filtered /\ ~e.o.remaining =>
            \A i \in Ids :
                (\A j \in e.at .. k - 1 : Cell(StateAt(j), i, "n") \in e.req.patchIf)
                    => i \in e.o.pat \cup e.o.del

Row(n, m) == [n |-> n, m |-> m]

Always == Numbers \X Numbers

Rising == {pair \in Always : pair[1] < pair[2]}

Nothing ==
    [filtered |-> FALSE, partial |-> FALSE, deleteIf |-> {}, patchIf |-> {}, patchTo |-> <<>>,
     upserts |-> <<>>, upsertIf |-> Always, patches |-> <<>>, rowPatchIf |-> Always,
     deletes |-> {}, idDeleteIf |-> Numbers]

DeleteZeros == [Nothing EXCEPT !.filtered = TRUE, !.deleteIf = {0}]

RaiseZeros == [Nothing EXCEPT !.filtered = TRUE, !.patchIf = {0}, !.patchTo = [n |-> 1]]

LowerSomeOnes ==
    [Nothing EXCEPT !.filtered = TRUE, !.partial = TRUE, !.patchIf = {1}, !.patchTo = [n |-> 0]]

DeleteOnesMarkRest ==
    [Nothing EXCEPT !.filtered = TRUE, !.deleteIf = {1}, !.patchIf = {0, 1}, !.patchTo = [m |-> 1]]

RaiseZerosAndUpsert ==
    [Nothing EXCEPT !.filtered = TRUE, !.patchIf = {0}, !.patchTo = [n |-> 1],
                    !.upserts = 2 :> Row(1, 2), !.upsertIf = Rising]

Upsert == [Nothing EXCEPT !.upserts = 1 :> Row(0, 1)]

UpsertRising == [Nothing EXCEPT !.upserts = 1 :> Row(1, 2) @@ 3 :> Row(1, 2), !.upsertIf = Rising]

PatchZero == [Nothing EXCEPT !.patches = 2 :> [n |-> 1, m |-> 2], !.rowPatchIf = {0} \X Numbers]

DeleteOne == [Nothing EXCEPT !.deletes = {1}, !.idDeleteIf = {1}]

AllRequests ==
    {DeleteZeros, RaiseZeros, LowerSomeOnes, DeleteOnesMarkRest, RaiseZerosAndUpsert, Upsert,
     UpsertRising, PatchZero, DeleteOne}

FewRequests == {DeleteZeros, RaiseZeros, LowerSomeOnes, PatchZero}

ThreeDocuments == {[i \in Ids |-> Row(IF i = 2 THEN 1 ELSE 0, 0)], [i \in Ids |-> Row(0, 0)]}

MixedDocuments == {[i \in Ids |-> Row(IF i = 2 THEN 1 ELSE 0, 0)]}

AnyWriter == Permutations(Writers)

====
