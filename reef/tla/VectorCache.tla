---- MODULE VectorCache ----
EXTENDS Integers, Sequences, FiniteSets, TLC

CONSTANTS
    Places, Keys, Values, Readers, None,
    Budget, MaxRevision, MaxIdentity,
    WithTransactions, MayDecline, MayFail, Fault

VARIABLES db, cache, reader, tx

vars == <<db, cache, reader, tx>>

Faults == {
    "none", "floor ignored", "own writes trusted", "partial load kept",
    "identity kept", "log late", "older kept", "no eviction", "in use pushed out"}

ASSUME Fault \in Faults

Vectors == [Keys -> Values \cup {None}]

Empty == [k \in Keys |-> None]

Rows(vec) == {k \in Keys : vec[k] # None}

Size(vec) == Cardinality(Rows(vec))

Column(p, s, vec) == [place |-> p, identity |-> s.identity, revision |-> s.revision,
                      vec |-> vec, truth |-> s.vec, used |-> TRUE]

Follows(s, c) ==
    /\ c.identity = s.identity
    /\ c.revision <= s.revision
    /\ s.floor <= c.revision \/ Fault = "floor ignored"

Window(s, c) == {e \in s.log : e[1] > c.revision /\ e[1] <= s.revision}

Changed(s, c) == {e[2] : e \in Window(s, c)}

Merged(s, c) == [k \in Keys |-> IF k \in Changed(s, c) THEN s.vec[k] ELSE c.vec[k]]

Cached(p) == {i \in DOMAIN cache : cache[i].place = p}

Without(columns, p) == SelectSeq(columns, LAMBDA c : c.place # p)

Touched(p) ==
    IF Cached(p) = {} THEN cache
    ELSE Append(Without(cache, p), [cache[CHOOSE i \in Cached(p) : TRUE] EXCEPT !.used = TRUE])

RECURSIVE Used(_)
Used(columns) == IF columns = <<>> THEN 0 ELSE Size(Head(columns).vec) + Used(Tail(columns))

InUse(p) ==
    IF Fault = "in use pushed out" THEN 0
    ELSE Used(SelectSeq(cache, LAMBDA c : c.place # p /\ c.used))

RECURSIVE Trimmed(_)
Trimmed(columns) ==
    IF Used(columns) <= Budget \/ Fault = "no eviction" THEN columns ELSE Trimmed(Tail(columns))

Stored(c) ==
    IF \E i \in Cached(c.place) :
        /\ cache[i].identity = c.identity
        /\ cache[i].revision >= c.revision
        /\ Fault # "older kept"
    THEN cache
    ELSE IF Size(c.vec) > Budget THEN Without(cache, c.place)
    ELSE IF InUse(c.place) + Size(c.vec) > Budget THEN cache
    ELSE Trimmed(Append(Without(cache, c.place), c))

Holding == {"merging", "reserved", "reading", "holding"}

Busy == {r \in Readers : reader[r].pc \in Holding}

RECURSIVE Reserved(_)
Reserved(holders) ==
    IF holders = {} THEN 0
    ELSE LET r == CHOOSE r \in holders : TRUE
         IN Size(reader[r].snap.vec) + Reserved(holders \ {r})

Free(r) ==
    /\ \A other \in Busy : reader[other].place # reader[r].place
    /\ InUse(reader[r].place) + Reserved(Busy) + Size(reader[r].snap.vec) <= Budget

Differ(old, new) == {k \in Keys : old[k] # new[k]}

WriteStep(s, n) ==
    /\ n.identity = s.identity
    /\ n.revision > s.revision
    /\ n.floor = s.floor
    /\ s.log \subseteq n.log
    /\ \A e \in n.log \ s.log : e[1] > s.revision /\ e[1] <= n.revision
    /\ Differ(s.vec, n.vec) \subseteq {e[2] : e \in n.log \ s.log}

RebuildStep(s, n) ==
    /\ n.identity > s.identity
    /\ n.floor <= n.revision
    /\ \A e \in n.log : e[1] <= n.revision

FloorStep(s, n) ==
    /\ n = [s EXCEPT !.floor = n.floor]
    /\ n.floor > s.floor
    /\ n.floor <= s.revision

CutStep(s, n) ==
    /\ n = [s EXCEPT !.log = n.log]
    /\ n.log \subseteq s.log
    /\ \A e \in s.log \ n.log : e[1] <= s.floor

ReopenStep(s, n) == n = [s EXCEPT !.log = {}, !.floor = s.revision]

StoreStep(s, n) ==
    \/ WriteStep(s, n)
    \/ RebuildStep(s, n)
    \/ FloorStep(s, n)
    \/ CutStep(s, n)
    \/ ReopenStep(s, n)

Written(s, vec) ==
    [s EXCEPT
        !.revision = s.revision + 1,
        !.vec = vec,
        !.log = s.log \cup
            {<<IF Fault = "log late" THEN s.revision ELSE s.revision + 1, k>> : k \in Differ(s.vec, vec)}]

Rebuilt(s, vec) ==
    [identity |-> IF Fault = "identity kept" THEN s.identity ELSE s.identity + 1,
     revision |-> 1, floor |-> 0, vec |-> vec, log |-> {}]

Change(p, n) == db' = [db EXCEPT ![p] = n]

Write(p) ==
    /\ tx = None
    /\ db[p].revision < MaxRevision
    /\ \E vec \in Vectors : Change(p, Written(db[p], vec))
    /\ UNCHANGED <<cache, reader, tx>>

Rebuild(p) ==
    /\ tx = None
    /\ db[p].identity < MaxIdentity
    /\ \E vec \in Vectors : Change(p, Rebuilt(db[p], vec))
    /\ UNCHANGED <<cache, reader, tx>>

RaiseFloor(p) ==
    /\ tx = None
    /\ \E floor \in db[p].floor + 1 .. db[p].revision : Change(p, [db[p] EXCEPT !.floor = floor])
    /\ UNCHANGED <<cache, reader, tx>>

CutLog(p) ==
    /\ tx = None
    /\ \E e \in db[p].log :
        /\ e[1] <= db[p].floor
        /\ \A other \in db[p].log : e[1] <= other[1]
        /\ Change(p, [db[p] EXCEPT !.log = @ \ {e}])
    /\ UNCHANGED <<cache, reader, tx>>

Reopen ==
    /\ tx = None
    /\ db' = [p \in Places |-> [db[p] EXCEPT !.log = {}, !.floor = db[p].revision]]
    /\ db' # db
    /\ UNCHANGED <<cache, reader, tx>>

OpenTransaction(p) ==
    /\ WithTransactions
    /\ tx = None
    /\ db[p].revision < MaxRevision
    /\ \E vec \in Vectors : tx' = [db EXCEPT ![p] = Written(db[p], vec)]
    /\ UNCHANGED <<db, cache, reader>>

CommitTransaction ==
    /\ tx # None
    /\ db' = tx
    /\ tx' = None
    /\ UNCHANGED <<cache, reader>>

RollBack ==
    /\ tx # None
    /\ tx' = None
    /\ UNCHANGED <<db, cache, reader>>

Rested(n) == [i \in DOMAIN cache |-> IF i <= n THEN [cache[i] EXCEPT !.used = FALSE] ELSE cache[i]]

Rest ==
    /\ Cardinality(Places) > 1
    /\ \E i \in DOMAIN cache : cache[i].used /\ cache' = Rested(i)
    /\ UNCHANGED <<db, reader, tx>>

Kept(gone) == SelectSeq(cache, LAMBDA c : c.place \notin gone)

Forget(p) ==
    /\ \E i \in Cached(p) : MayDecline \/ cache[i].identity # db[p].identity
    /\ cache' = Kept({p})
    /\ UNCHANGED <<db, reader, tx>>

NoSnapshot == [identity |-> 0, revision |-> 0, floor |-> 0, vec |-> Empty, log |-> {}]

Idle == [pc |-> "idle", place |-> None, snap |-> NoSnapshot, dirty |-> FALSE,
         got |-> {}, answered |-> FALSE, answer |-> Empty]

Becomes(r, new) == reader' = [reader EXCEPT ![r] = new]

Goes(r, pc) == Becomes(r, [reader[r] EXCEPT !.pc = pc])

Answers(r, pc, vec) ==
    Becomes(r, [reader[r] EXCEPT !.pc = pc, !.answered = TRUE, !.answer = vec, !.got = {}])

Begin(r, p) ==
    /\ reader[r].pc = "idle"
    /\ Becomes(r, [Idle EXCEPT !.pc = "begun", !.place = p, !.snap = db[p]])
    /\ UNCHANGED <<db, cache, tx>>

BeginInside(r, p) ==
    /\ reader[r].pc = "idle"
    /\ tx # None
    /\ Becomes(r, [Idle EXCEPT !.pc = "begun", !.place = p, !.snap = tx[p], !.dirty = TRUE])
    /\ UNCHANGED <<db, cache, tx>>

MayUse(r) == ~reader[r].dirty \/ Fault = "own writes trusted"

Usable(r) == {i \in Cached(reader[r].place) : Follows(reader[r].snap, cache[i])}

Hit(r) ==
    /\ reader[r].pc = "begun"
    /\ MayUse(r)
    /\ \E i \in Usable(r) : Answers(r, "hit", Merged(reader[r].snap, cache[i]))
    /\ cache' = Touched(reader[r].place)
    /\ UNCHANGED <<db, tx>>

Miss(r) ==
    /\ reader[r].pc = "begun"
    /\ MayUse(r)
    /\ \A i \in Usable(r) : Changed(reader[r].snap, cache[i]) # {}
    /\ Goes(r, "missed")
    /\ cache' = Touched(reader[r].place)
    /\ UNCHANGED <<db, tx>>

PassBy(r) ==
    /\ reader[r].pc = "begun"
    /\ reader[r].dirty
    /\ ~MayUse(r)
    /\ Goes(r, "missed")
    /\ UNCHANGED <<db, cache, tx>>

Enough(r) ==
    /\ reader[r].pc = "hit"
    /\ Goes(r, "done")
    /\ UNCHANGED <<db, cache, tx>>

ReserveMerge(r) ==
    /\ reader[r].pc = "hit"
    /\ Goes(r, IF Free(r) THEN "merging" ELSE "done")
    /\ UNCHANGED <<db, cache, tx>>

PutMerged(r) ==
    /\ reader[r].pc = "merging"
    /\ cache' = Stored(Column(reader[r].place, reader[r].snap, reader[r].answer))
    /\ Goes(r, "holding")
    /\ UNCHANGED <<db, tx>>

MustRead(r) ==
    \/ ~MayUse(r)
    \/ Rows(reader[r].snap.vec) = {}
    \/ Size(reader[r].snap.vec) > Budget

ReadStore(r) ==
    /\ reader[r].pc = "missed"
    /\ MayDecline \/ MustRead(r)
    /\ Answers(r, "done", reader[r].snap.vec)
    /\ UNCHANGED <<db, cache, tx>>

Leave(r) ==
    /\ MayDecline
    /\ reader[r].pc = "missed"
    /\ Goes(r, "done")
    /\ UNCHANGED <<db, cache, tx>>

ReserveLoad(r) ==
    /\ reader[r].pc = "missed"
    /\ ~MustRead(r)
    /\ Goes(r, IF Free(r) THEN "reserved" ELSE "refused")
    /\ UNCHANGED <<db, cache, tx>>

PassOver(r) ==
    /\ reader[r].pc = "refused"
    /\ Answers(r, "done", reader[r].snap.vec)
    /\ cache' = Touched(reader[r].place)
    /\ UNCHANGED <<db, tx>>

ProbeInstead(r) ==
    /\ MayDecline
    /\ reader[r].pc = "refused"
    /\ Goes(r, "done")
    /\ cache' = Touched(reader[r].place)
    /\ UNCHANGED <<db, tx>>

LaterThere(r) ==
    \E i \in Cached(reader[r].place) :
        /\ cache[i].identity = reader[r].snap.identity
        /\ cache[i].revision > reader[r].snap.revision

StartLoad(r) ==
    /\ reader[r].pc = "reserved"
    /\ IF LaterThere(r) THEN Answers(r, "holding", reader[r].snap.vec) ELSE Goes(r, "reading")
    /\ cache' = Touched(reader[r].place)
    /\ UNCHANGED <<db, tx>>

ReadBatch(r) ==
    /\ reader[r].pc = "reading"
    /\ \E batch \in (SUBSET (Rows(reader[r].snap.vec) \ reader[r].got)) \ {{}} :
        Becomes(r, [reader[r] EXCEPT !.got = @ \cup batch])
    /\ UNCHANGED <<db, cache, tx>>

Collected(r) == [k \in Keys |-> IF k \in reader[r].got THEN reader[r].snap.vec[k] ELSE None]

Complete(r) == reader[r].got = Rows(reader[r].snap.vec)

PutLoaded(r) ==
    /\ reader[r].pc = "reading"
    /\ Complete(r)
    /\ cache' = Stored(Column(reader[r].place, reader[r].snap, Collected(r)))
    /\ Answers(r, "holding", Collected(r))
    /\ UNCHANGED <<db, tx>>

FailLoad(r) ==
    /\ MayFail
    /\ reader[r].pc = "reading"
    /\ ~Complete(r)
    /\ cache' = IF Fault = "partial load kept"
                THEN Stored(Column(reader[r].place, reader[r].snap, Collected(r)))
                ELSE cache
    /\ Becomes(r, [reader[r] EXCEPT !.pc = "holding", !.got = {}])
    /\ UNCHANGED <<db, tx>>

Release(r) ==
    /\ reader[r].pc = "holding"
    /\ Goes(r, "done")
    /\ UNCHANGED <<db, cache, tx>>

Again(r) ==
    /\ reader[r].pc = "done"
    /\ Becomes(r, [reader[r] EXCEPT !.pc = "begun", !.answered = FALSE, !.answer = Empty])
    /\ UNCHANGED <<db, cache, tx>>

End(r) ==
    /\ reader[r].pc = "done"
    /\ Becomes(r, Idle)
    /\ UNCHANGED <<db, cache, tx>>

First(vec) == [identity |-> 1, revision |-> 1, floor |-> 0, vec |-> vec, log |-> {}]

Init ==
    /\ db \in [Places -> {First(vec) : vec \in Vectors}]
    /\ cache = <<>>
    /\ reader = [r \in Readers |-> Idle]
    /\ tx = None

StoreChanges ==
    \/ \E p \in Places : Write(p) \/ Rebuild(p) \/ RaiseFloor(p) \/ CutLog(p) \/ OpenTransaction(p)
    \/ Reopen
    \/ CommitTransaction
    \/ RollBack

Finishes(r) ==
    \/ Hit(r) \/ Miss(r) \/ PassBy(r)
    \/ Enough(r) \/ ReserveMerge(r) \/ PutMerged(r)
    \/ ReadStore(r) \/ Leave(r) \/ ReserveLoad(r) \/ PassOver(r) \/ ProbeInstead(r) \/ StartLoad(r)
    \/ ReadBatch(r) \/ PutLoaded(r) \/ FailLoad(r) \/ Release(r)

ReaderSteps(r) ==
    \/ \E p \in Places : Begin(r, p) \/ BeginInside(r, p)
    \/ Finishes(r)
    \/ Again(r)
    \/ End(r)

CacheChanges == Rest \/ \E p \in Places : Forget(p)

Next == StoreChanges \/ CacheChanges \/ \E r \in Readers : ReaderSteps(r)

Spec == Init /\ [][Next]_vars

LiveSpec ==
    /\ Spec
    /\ \A r \in Readers :
        /\ WF_vars(Finishes(r))
        /\ WF_vars(End(r))
        /\ SF_vars(End(r))
        /\ \A p \in Places : SF_vars(Begin(r, p))

Clean == {r \in Readers : reader[r].pc # "idle" /\ ~reader[r].dirty}

CommittedStates(p) == {db[p]} \cup {reader[r].snap : r \in {r \in Clean : reader[r].place = p}}

AnswerIsSnapshot ==
    \A r \in Readers : reader[r].answered => reader[r].answer = reader[r].snap.vec

CachedColumnIsWhole == \A i \in DOMAIN cache : cache[i].vec = cache[i].truth

CacheLeadsToEverySnapshot ==
    \A i \in DOMAIN cache : \A s \in CommittedStates(cache[i].place) :
        Follows(s, cache[i]) => Merged(s, cache[i]) = s.vec

RevisionNamesOneState ==
    \A p \in Places : \A s, t \in CommittedStates(p) :
        s.identity = t.identity /\ s.revision = t.revision => s.vec = t.vec

CachedRevisionIsCommitted ==
    \A i \in DOMAIN cache :
        /\ cache[i].identity <= db[cache[i].place].identity
        /\ \A s \in CommittedStates(cache[i].place) :
            s.identity = cache[i].identity /\ s.revision = cache[i].revision => s.vec = cache[i].vec
        /\ cache[i].identity = db[cache[i].place].identity
            => cache[i].revision <= db[cache[i].place].revision

MemoryIsBounded == Used(cache) <= Budget /\ Reserved(Busy) <= Budget

LargerColumnsAreProbed ==
    /\ \A i \in DOMAIN cache : Size(cache[i].vec) <= Budget
    /\ \A r \in Busy : Size(reader[r].snap.vec) <= Budget

OneColumnPerPlace == \A i, j \in DOMAIN cache : cache[i].place = cache[j].place => i = j

OneProducerPerPlace == \A r, q \in Busy : reader[r].place = reader[q].place => r = q

StoreStepsAreAllowed == [][\A p \in Places : db'[p] = db[p] \/ StoreStep(db[p], db'[p])]_vars

NeverReplacedByOlder ==
    [][\A i \in DOMAIN cache, j \in DOMAIN cache' :
        /\ cache[i].place = cache'[j].place
        /\ cache[i].identity = cache'[j].identity
        => cache[i].revision <= cache'[j].revision]_vars

InUseStays ==
    [][\A i \in DOMAIN cache : cache[i].used =>
        \/ \E j \in DOMAIN cache' : cache'[j].place = cache[i].place
        \/ UNCHANGED reader /\ \E gone \in SUBSET Places : cache' = Kept(gone)]_vars

Current(p) == \E i \in Cached(p) : Follows(db[p], cache[i])

Converges ==
    \A p \in Places : <>[](Current(p) \/ Size(db[p].vec) = 0 \/ Size(db[p].vec) > Budget)

ReservationsEnd == \A r \in Readers : reader[r].pc \in Holding ~> reader[r].pc \notin Holding

Alike ==
    Permutations(Keys) \cup Permutations(Values) \cup Permutations(Readers) \cup Permutations(Places)

====
