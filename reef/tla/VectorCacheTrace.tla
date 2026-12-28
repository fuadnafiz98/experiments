---- MODULE VectorCacheTrace ----
EXTENDS VectorCacheTraceData

VARIABLES trace, step

Event == Traces[trace].events[step]

Shown(columns) ==
    [i \in DOMAIN columns |->
        <<columns[i].place, columns[i].identity, columns[i].revision, columns[i].vec, columns[i].used>>]

ShownBusy == {<<reader[r].place, Size(reader[r].snap.vec)>> : r \in Busy}

StoreMoves(new) ==
    /\ tx = None
    /\ db' = new
    /\ \A p \in Places : new[p] = db[p] \/ StoreStep(db[p], new[p])
    /\ UNCHANGED <<cache, reader, tx>>

StoreOpens(new) ==
    /\ tx = None
    /\ tx' = new
    /\ \A p \in Places : new[p] = db[p] \/ StoreStep(db[p], new[p])
    /\ UNCHANGED <<db, cache, reader>>

ForgetIsRight(e) ==
    /\ cache' = Kept(Places \ {e.cache[i][1] : i \in DOMAIN e.cache})
    /\ Shown(cache') = e.cache
    /\ UNCHANGED <<db, reader, tx>>

RestIsRight(e) ==
    /\ cache' = Rested(Len(cache))
    /\ Shown(cache') = e.cache
    /\ UNCHANGED <<db, reader, tx>>

BeginIsRight(e) ==
    /\ IF e.inside THEN BeginInside(e.r, e.p) ELSE Begin(e.r, e.p)
    /\ reader'[e.r].snap = e.snap

ReserveIsRight(e) ==
    /\ reader[e.r].pc = IF e.merge THEN "hit" ELSE "missed"
    /\ IF e.merge THEN ReserveMerge(e.r) ELSE ReserveLoad(e.r)
    /\ e.free = Free(e.r)

BatchIsRight(e) ==
    /\ reader[e.r].pc = "reading"
    /\ e.batch \in SUBSET (Rows(reader[e.r].snap.vec) \ reader[e.r].got)
    /\ \A k \in e.batch : reader[e.r].snap.vec[k] = e.vec[k]
    /\ Becomes(e.r, [reader[e.r] EXCEPT !.got = @ \cup e.batch])
    /\ UNCHANGED <<db, cache, tx>>

AnswerIsRight(e) ==
    /\ reader[e.r].pc = "done"
    /\ reader[e.r].answered
    /\ reader[e.r].answer = e.vec
    /\ UNCHANGED vars

EventHappens(e) ==
    CASE e.kind = "store" -> StoreMoves(e.db)
      [] e.kind = "open" -> StoreOpens(e.db)
      [] e.kind = "commit" -> CommitTransaction /\ db' = e.db
      [] e.kind = "roll back" -> RollBack /\ db' = e.db
      [] e.kind = "begin" -> BeginIsRight(e)
      [] e.kind = "hit" -> Hit(e.r) /\ reader'[e.r].answer = e.vec /\ Shown(cache') = e.cache
      [] e.kind = "miss" -> Miss(e.r) /\ Shown(cache') = e.cache
      [] e.kind = "pass" -> PassBy(e.r)
      [] e.kind = "enough" -> Enough(e.r)
      [] e.kind = "read store" -> MustRead(e.r) /\ ReadStore(e.r)
      [] e.kind = "leave" -> Leave(e.r)
      [] e.kind = "reserve" -> ReserveIsRight(e) /\ ShownBusy' = e.busy
      [] e.kind = "start" -> StartLoad(e.r) /\ Shown(cache') = e.cache
      [] e.kind = "pass over" -> PassOver(e.r) /\ Shown(cache') = e.cache
      [] e.kind = "batch" -> BatchIsRight(e)
      [] e.kind = "put" -> (PutMerged(e.r) \/ PutLoaded(e.r)) /\ Shown(cache') = e.cache
      [] e.kind = "fail" -> FailLoad(e.r)
      [] e.kind = "release" -> Release(e.r) /\ ShownBusy' = e.busy
      [] e.kind = "again" -> Again(e.r)
      [] e.kind = "answer" -> AnswerIsRight(e)
      [] e.kind = "end" -> End(e.r)
      [] e.kind = "rest" -> RestIsRight(e)
      [] e.kind = "forget" -> ForgetIsRight(e)

TraceInit ==
    /\ trace \in DOMAIN Traces
    /\ step = 1
    /\ db = Traces[trace].db
    /\ cache = Traces[trace].cache
    /\ reader = [r \in Readers |-> Idle]
    /\ tx = None

TraceNext ==
    \/ /\ step <= Len(Traces[trace].events)
       /\ EventHappens(Event)
       /\ step' = step + 1
       /\ trace' = trace
    \/ /\ step > Len(Traces[trace].events)
       /\ UNCHANGED <<vars, trace, step>>

TraceSpec == TraceInit /\ [][TraceNext]_<<vars, trace, step>>

====
