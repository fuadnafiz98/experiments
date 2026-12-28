---------------------------- MODULE WorkerBuilder ----------------------------
EXTENDS Naturals, FiniteSets, TLC

CONSTANTS MaxKey, Values, Blank, MaxOption, MaxSlot, Few, Kind, Events, Attempts, Faults

ASSUME /\ Kind \in {"text", "filters"}
       /\ Kind = "filters" => MaxOption = 1 /\ MaxSlot = 0
       /\ Events \subseteq {"foreign", "disabled", "restart", "quiet"}
       /\ Attempts \in Nat \ {0} /\ Faults \in Nat

VARIABLES db, up, waiting, running, failures, owed, old, backfill, quiet

vars == <<db, up, waiting, running, failures, owed, old, backfill, quiet>>
queue == <<waiting, running, failures, owed, old, backfill>>

Keys == 1..MaxKey
Slots == 0..MaxSlot
Options == 0..MaxOption
Documents == [Keys -> Values \cup {0}]

Entry(c, v) == IF 0 \in {c, v} \/ v = Blank THEN 0 ELSE 10 * c + v
Index(d, c) == [k \in Keys |-> Entry(c, d[k])]
Empty == [k \in Keys |-> 0]
Junk == [k \in Keys |-> 99]
Spoiled(r) == IF r = Empty THEN Empty ELSE Junk
Free == [state |-> "free", config |-> 0, cursor |-> 0]
NoSets == [s \in Slots |-> Free]
Set(state, config) == [state |-> state, config |-> config, cursor |-> 0]
Only(d, c) == [s \in Slots |-> IF s = 0 THEN Index(d, c) ELSE Empty]

In(state, sets) == {s \in Slots : sets[s].state = state}
Unfinished(b) == In("building", b.sets) \cup In("leaving", b.sets) # {}
Valid(b) == b.meta = "ok" /\ ~b.stale
Small(d) == Cardinality({k \in Keys : d[k] # 0}) <= Few

Dead(one) == one.state = "leaving" \/ (one.state = "building" /\ one.cursor = 0)
Settle(rows, sets) ==
    [s \in Slots |-> IF Dead(sets[s]) THEN Spoiled(rows[s]) ELSE rows[s]]

View(b) ==
    IF b.want = 0 THEN [kind |-> "off", slot |-> 0, config |-> 0]
    ELSE IF ~Valid(b) THEN [kind |-> "scan", slot |-> 0, config |-> 0]
    ELSE IF In("serving", b.sets) # {} THEN
        LET s == CHOOSE s \in In("serving", b.sets) : TRUE
        IN [kind |-> "index", slot |-> s, config |-> b.sets[s].config]
    ELSE IF In("building", b.sets) # {} THEN [kind |-> "scan", slot |-> 0, config |-> 0]
    ELSE [kind |-> "index", slot |-> 0, config |-> b.want]

Lowest(S) == CHOOSE s \in S : \A t \in S : s <= t

TextSets(b, o) ==
    LET building == In("building", b.sets)
        named == In("serving", b.sets)
        implicit == named = {} /\ building = {} /\ b.want # 0
        serving == IF implicit THEN {0} ELSE named
        config(s) == IF implicit THEN b.want ELSE b.sets[s].config
        left == [s \in Slots |-> IF s \in building THEN Set("leaving", 0) ELSE b.sets[s]]
        used == {s \in Slots : b.sets[s].state # "free"} \cup serving
        free == Slots \ used
    IN IF o = 0 THEN {[s \in Slots |-> IF s \in serving THEN Set("leaving", 0) ELSE left[s]]}
       ELSE IF \E s \in serving : config(s) = o
         THEN {[s \in Slots |-> IF s = 0 /\ s \in serving THEN Free ELSE left[s]]}
       ELSE IF free = {} THEN {}
       ELSE {[s \in Slots |-> IF s = Lowest(free) THEN Set("building", o)
                              ELSE IF s \in serving THEN Set("serving", config(s))
                              ELSE left[s]]}

FilterSets(o) == {[s \in Slots |-> IF o = 0 THEN Set("leaving", 0) ELSE Set("building", o)]}
ChangedSets(b, o) == IF Kind = "text" THEN TextSets(b, o) ELSE FilterSets(o)

Followed(b, d) ==
    [s \in Slots |-> [k \in Keys |->
        LET one == b.sets[s]
            view == View(b)
            serves == view.kind = "index" /\ view.slot = s
            reached == one.state = "building" /\ k <= one.cursor
        IN IF d[k] = b.docs[k] THEN b.rows[s][k]
           ELSE IF serves THEN Entry(view.config, d[k])
           ELSE IF reached THEN Entry(one.config, d[k])
           ELSE b.rows[s][k]]]

Rebuilt(b) ==
    [b EXCEPT !.meta = "ok", !.stale = FALSE, !.cursor = 0, !.sets = NoSets,
              !.rows = Only(b.docs, b.want)]

Restarted(b) ==
    [b EXCEPT !.meta = "building", !.stale = FALSE, !.cursor = 0, !.sets = NoSets,
              !.rows = [s \in Slots |-> Spoiled(b.rows[s])]]

Written(b, d, o) ==
    LET n == [b EXCEPT !.docs = d, !.want = o]
        followed == [n EXCEPT !.rows = Followed(b, d)]
    IN IF b.meta = "none" THEN {n}
       ELSE IF b.meta = "building" THEN
         IF b.stale \/ o # b.want THEN {Restarted(n)}
         ELSE {[n EXCEPT !.rows[0] = [k \in Keys |->
                  IF d[k] # b.docs[k] /\ k <= b.cursor THEN Entry(o, d[k]) ELSE @[k]]]}
       ELSE IF b.stale THEN {Rebuilt(n)}
       ELSE IF o # b.want /\ Small(d) THEN {Rebuilt(n)}
       ELSE LET next == IF o = b.want THEN {followed}
                        ELSE {[followed EXCEPT !.sets = sets, !.rows = Settle(@, sets)] :
                                 sets \in ChangedSets(b, o)}
                emptied(m, gone) == [m EXCEPT !.rows =
                    [s \in Slots |-> IF s \in gone THEN Empty ELSE @[s]]]
                junk(m) == {s \in Slots : m.rows[s] = Junk}
            IN UNION {{emptied(m, gone) : gone \in SUBSET junk(m)} : m \in next}

Rest(b, cursor) == {k \in Keys : b.docs[k] # 0 /\ k > cursor}
Extended(row, b, config, cursor, last) ==
    [k \in Keys |->
        LET added == Entry(config, b.docs[k])
        IN IF k <= cursor \/ k > last \/ added = 0 THEN row[k]
           ELSE IF row[k] = 0 THEN added ELSE 99]

LeavingStep(b) ==
    LET leaving == In("leaving", b.sets)
    IN IF leaving = {} THEN {b}
       ELSE UNION {IF b.rows[s] = Empty THEN {[b EXCEPT !.sets[s] = Free]}
                   ELSE {b, [b EXCEPT !.rows[s] = Empty]} : s \in leaving}

Served(b, s) ==
    LET sets == [t \in Slots |->
            IF t = s THEN IF s = 0 THEN Free ELSE Set("serving", b.sets[s].config)
            ELSE IF b.sets[t].state = "serving" THEN Set("leaving", 0) ELSE b.sets[t]]
    IN [b EXCEPT !.sets = sets, !.rows = Settle(@, sets)]

BuildingStep(b, s) ==
    LET one == b.sets[s]
        rest == Rest(b, one.cursor)
        reached(last) == [b EXCEPT !.rows[s] = Extended(@, b, one.config, one.cursor, last)]
    IN IF one.cursor = 0 /\ b.rows[s] # Empty THEN {b, [b EXCEPT !.rows[s] = Empty]}
       ELSE {Served(reached(MaxKey), s)}
            \cup {[reached(k) EXCEPT !.sets[s].cursor = k] : k \in rest}

SetsSteps(b) ==
    LET building == In("building", b.sets)
    IN IF building = {} THEN LeavingStep(b)
       ELSE UNION {BuildingStep(m, CHOOSE s \in building : TRUE) : m \in LeavingStep(b)}

BuildSteps(b) ==
    LET n == IF b.stale \/ b.meta # "building" THEN Restarted(b) ELSE b
        dirty == {s \in Slots : n.rows[s] # Empty}
        reached(last) == [n EXCEPT !.rows[0] = Extended(@, n, n.want, n.cursor, last)]
    IN IF n.cursor = 0 /\ dirty # {}
         THEN {[n EXCEPT !.rows = [s \in Slots |-> IF s \in gone THEN Empty ELSE @[s]]] :
                  gone \in SUBSET dirty}
       ELSE {[reached(MaxKey) EXCEPT !.meta = "ok", !.cursor = 0]}
            \cup {[reached(k) EXCEPT !.cursor = k] : k \in Rest(n, n.cursor)}
            \cup (IF n.cursor = 0 THEN {n} ELSE {})

Init ==
    /\ \E d \in Documents, o \in Options :
        db = [docs |-> d, want |-> o, meta |-> "ok", stale |-> FALSE, cursor |-> 0,
              sets |-> NoSets, rows |-> Only(d, o)]
    /\ up = TRUE /\ waiting = FALSE /\ running = FALSE /\ failures = 0 /\ owed = FALSE
    /\ old = {} /\ backfill = "off" /\ quiet = FALSE

Write ==
    /\ up /\ ~quiet
    /\ \E d \in Documents, o \in Options : \E n \in Written(db, d, o) :
        /\ db' = n
        /\ owed' = (owed \/ (Valid(n) /\ Unfinished(n)))
    /\ UNCHANGED <<up, waiting, running, old, backfill, quiet, failures>>

Submit ==
    /\ up /\ owed
    /\ owed' = FALSE /\ waiting' = TRUE
    /\ UNCHANGED <<db, up, running, old, backfill, quiet, failures>>

Take ==
    /\ up /\ waiting /\ ~running
    /\ waiting' = FALSE /\ running' = TRUE
    /\ UNCHANGED <<db, up, owed, old, backfill, quiet, failures>>

JobStep ==
    /\ up /\ running /\ Valid(db) /\ Unfinished(db)
    /\ db' \in SetsSteps(db)
    /\ \/ UNCHANGED <<running, waiting, failures>>
       \/ running' = FALSE /\ waiting' = TRUE /\ failures' = 0
    /\ UNCHANGED <<up, owed, old, backfill, quiet>>

JobDone ==
    /\ up /\ running /\ ~(Valid(db) /\ Unfinished(db))
    /\ running' = FALSE /\ failures' = 0
    /\ UNCHANGED <<db, up, waiting, owed, old, backfill, quiet>>

Busy ==
    /\ up /\ running
    /\ running' = FALSE /\ waiting' = TRUE
    /\ UNCHANGED <<db, up, owed, old, backfill, quiet, failures>>

Failed ==
    /\ failures < Faults
    /\ IF failures + 1 < Attempts THEN failures' = failures + 1 /\ waiting' = TRUE
       ELSE failures' = 0 /\ UNCHANGED waiting

Fail ==
    /\ up /\ running /\ Failed
    /\ running' = FALSE
    /\ UNCHANGED <<db, up, owed, old, backfill, quiet>>

BackfillCheck ==
    /\ up /\ backfill = "check"
    /\ IF Valid(db) THEN /\ backfill' = "off" /\ db' = db
                         /\ owed' = (owed \/ Unfinished(db))
       ELSE /\ UNCHANGED owed
            /\ IF Small(db.docs) THEN db' = Rebuilt(db) /\ backfill' = "off"
               ELSE db' = db /\ backfill' = "build"
    /\ UNCHANGED <<up, waiting, running, old, quiet, failures>>

BackfillStep ==
    /\ up /\ backfill = "build"
    /\ IF Valid(db) THEN db' = db ELSE db' \in BuildSteps(db)
    /\ backfill' = IF db'.meta = "ok" THEN "off" ELSE "build"
    /\ UNCHANGED <<up, waiting, running, owed, old, quiet, failures>>

OldJob ==
    /\ up /\ "job" \in old
    /\ \/ /\ \/ db' = db
             \/ Valid(db) /\ Unfinished(db) /\ db' \in SetsSteps(db)
          /\ waiting' = TRUE /\ failures' = 0
       \/ db' = db /\ Failed
    /\ old' = old \ {"job"}
    /\ UNCHANGED <<up, running, owed, backfill, quiet>>

OldBuild ==
    /\ up /\ "build" \in old
    /\ \/ db' = db
       \/ ~Valid(db) /\ db' \in BuildSteps(db)
    /\ old' = old \ {"build"}
    /\ UNCHANGED <<up, running, owed, waiting, backfill, quiet, failures>>

OldCheck ==
    /\ up /\ "check" \in old
    /\ \/ UNCHANGED <<db, owed>>
       \/ Valid(db) /\ Unfinished(db) /\ owed' = TRUE /\ UNCHANGED db
       \/ ~Valid(db) /\ Small(db.docs) /\ db' = Rebuilt(db) /\ UNCHANGED owed
    /\ old' = old \ {"check"}
    /\ UNCHANGED <<up, waiting, running, backfill, quiet, failures>>

Restart ==
    /\ "restart" \in Events /\ up /\ ~quiet
    /\ \E left \in SUBSET ((IF running THEN {"job"} ELSE {})
                           \cup ({backfill} \ {"off"})) :
        old' = old \cup left
    /\ running' = FALSE /\ backfill' = "check"
    /\ UNCHANGED <<db, up, waiting, owed, quiet, failures>>

Crash ==
    /\ up /\ ~quiet
    /\ up' = FALSE /\ waiting' = FALSE /\ running' = FALSE /\ failures' = 0 /\ owed' = FALSE
    /\ old' = {} /\ backfill' = "off"
    /\ UNCHANGED <<db, quiet>>

Foreign ==
    /\ "foreign" \in Events /\ ~up /\ ~quiet /\ db.meta # "none"
    /\ \E d \in Documents \ {db.docs} :
        db' = [db EXCEPT !.docs = d, !.stale = TRUE, !.cursor = 0,
                         !.rows = [s \in Slots |-> Spoiled(@[s])]]
    /\ UNCHANGED <<up, waiting, running, owed, old, backfill, quiet, failures>>

Disabled ==
    /\ "disabled" \in Events /\ ~up /\ ~quiet
    /\ \E d \in Documents, o \in Options :
        db' = [docs |-> d, want |-> o, meta |-> "none", stale |-> FALSE, cursor |-> 0,
               sets |-> NoSets, rows |-> [s \in Slots |-> Empty]]
    /\ UNCHANGED <<up, waiting, running, owed, old, backfill, quiet, failures>>

Start ==
    /\ ~up
    /\ up' = TRUE /\ backfill' = "check"
    /\ UNCHANGED <<db, waiting, running, owed, old, quiet, failures>>

Quiet == "quiet" \in Events /\ ~quiet /\ quiet' = TRUE /\ UNCHANGED <<db, up, waiting, running, failures, owed, old, backfill>>

Next ==
    \/ Write \/ Submit \/ Take \/ JobStep \/ JobDone \/ Busy \/ Fail
    \/ BackfillCheck \/ BackfillStep \/ OldJob \/ OldCheck \/ OldBuild
    \/ Restart \/ Crash \/ Foreign \/ Disabled \/ Start \/ Quiet

Progress(A) == A /\ db' # db

Fairness ==
    /\ WF_vars(Submit) /\ WF_vars(Take) /\ WF_vars(JobDone)
    /\ WF_vars(BackfillCheck) /\ WF_vars(BackfillStep)
    /\ WF_vars(OldJob) /\ WF_vars(OldCheck) /\ WF_vars(OldBuild) /\ WF_vars(Start)
    /\ SF_vars(Progress(JobStep))

Safe == Init /\ [][Next]_vars
Spec == Safe /\ Fairness

TypeOK ==
    /\ db.docs \in Documents /\ db.want \in Options
    /\ db.meta \in {"ok", "building", "none"} /\ db.stale \in BOOLEAN
    /\ db.cursor \in 0..MaxKey
    /\ \A s \in Slots :
        /\ db.sets[s].state \in {"free", "serving", "building", "leaving"}
        /\ db.sets[s].config \in Options /\ db.sets[s].cursor \in 0..MaxKey
        /\ DOMAIN db.rows[s] = Keys
    /\ up \in BOOLEAN /\ waiting \in BOOLEAN /\ running \in BOOLEAN
    /\ failures \in 0..(Attempts - 1) /\ owed \in BOOLEAN
    /\ old \subseteq {"job", "check", "build"} /\ backfill \in {"off", "check", "build"}

ReaderSeesACompleteIndex ==
    LET view == View(db)
    IN view.kind = "index" => db.rows[view.slot] = Index(db.docs, view.config)

FinishedPartIsExact ==
    LET prefix(config, cursor) ==
            [k \in Keys |-> IF k <= cursor THEN Entry(config, db.docs[k]) ELSE 0]
    IN /\ Valid(db) => \A s \in In("building", db.sets) : db.sets[s].cursor > 0 =>
            db.rows[s] = prefix(db.sets[s].config, db.sets[s].cursor)
       /\ (db.meta = "building" /\ ~db.stale /\ db.cursor > 0) =>
            /\ db.rows[0] = prefix(db.want, db.cursor)
            /\ \A s \in Slots \ {0} : db.rows[s] = Empty

OneBuildAtATime ==
    /\ Cardinality(In("building", db.sets)) <= 1
    /\ Cardinality(In("serving", db.sets)) <= 1
    /\ db.meta = "building" => db.sets = NoSets
    /\ \A s \in In("building", db.sets) : db.sets[s].config = db.want

NothingLeaks ==
    /\ db.meta = "none" => \A s \in Slots : db.rows[s] = Empty
    /\ Valid(db) => \A s \in Slots :
        (db.sets[s].state = "free" /\ View(db) # [kind |-> "index", slot |-> 0, config |-> db.want])
            => db.rows[s] = Empty
    /\ Valid(db) => \A s \in Slots \ {0} : db.sets[s].state = "free" => db.rows[s] = Empty

NoBuildIsForgotten ==
    up => /\ (Valid(db) /\ Unfinished(db)) => (owed \/ waiting \/ running \/ "job" \in old
                                                \/ backfill # "off")
          /\ ~Valid(db) => backfill # "off"

OnlyTheWantedIndexIsPublished ==
    [][LET before == View(db) after == View(db')
       IN (after.kind = "index" /\ after # before)
            => (after.config = db'.want \/ (before.kind = "index" /\ before.config = after.config))]_vars

TheOldIndexServesUntilTheSwitch ==
    [][(View(db).kind = "index" /\ View(db').kind # "index") => (db'.want = 0 \/ ~up)]_vars

CompletedWorkSurvivesACrash == [][Crash \/ Start => db' = db]_vars

Published ==
    /\ Valid(db) /\ db.sets[0].state \in {"free", "leaving"}
    /\ ~Unfinished(db)
    /\ View(db).config = db.want
    /\ db.want # 0 => (ReaderSeesACompleteIndex /\ View(db).kind = "index")

EveryBuildIsPublished == quiet ~> [](Published)
=============================================================================
