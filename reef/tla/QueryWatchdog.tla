---- MODULE QueryWatchdog ----
EXTENDS Integers, FiniteSets

CONSTANTS Queries, Seconds, Longest, Interval, MayLeave

Forever == Longest + 1

ASSUME Interval \in 1..Longest /\ Seconds \subseteq (-1..Forever) /\ Seconds # {}

VARIABLES place, left, gone, waking, interrupted, hit, dog, wakeIn

vars == <<place, left, gone, waking, interrupted, hit, dog, wakeIn>>

TypeOK ==
    /\ place \in [Queries -> {"idle", "between", "statement", "done"}]
    /\ left \in [Queries -> -1..Forever]
    /\ gone \in [Queries -> BOOLEAN]
    /\ waking \subseteq Queries
    /\ interrupted \subseteq Queries
    /\ hit \subseteq Queries
    /\ dog \in {"none", "awake", "asleep"}
    /\ wakeIn \in 0..Forever

Init ==
    /\ place = [q \in Queries |-> "idle"]
    /\ left = [q \in Queries |-> Forever]
    /\ gone = [q \in Queries |-> FALSE]
    /\ waking = {}
    /\ interrupted = {}
    /\ hit = {}
    /\ dog = "none"
    /\ wakeIn = Forever

Watched == {q \in Queries : place[q] \in {"between", "statement"}}

Due(q) == gone[q] \/ left[q] < 0

Notified == IF dog = "asleep" THEN "awake" ELSE dog

Watch(q) ==
    /\ place[q] = "idle"
    /\ place' = [place EXCEPT ![q] = "between"]
    /\ \E seconds \in Seconds :
        /\ left' = [left EXCEPT ![q] = seconds]
        /\ dog' \in IF dog = "none" THEN {"awake"}
                   ELSE IF gone[q] \/ (seconds < wakeIn /\ wakeIn > 0) THEN {Notified}
                   ELSE IF seconds < 0 THEN {dog, Notified}
                   ELSE {dog}
    /\ UNCHANGED <<gone, waking, interrupted, hit, wakeIn>>

StatementStarts(q) ==
    /\ place[q] = "between"
    /\ place' = [place EXCEPT ![q] = "statement"]
    /\ UNCHANGED <<left, gone, waking, interrupted, hit, dog, wakeIn>>

StatementEnds(q) ==
    /\ place[q] = "statement"
    /\ q \notin hit
    /\ place' = [place EXCEPT ![q] = "between"]
    /\ UNCHANGED <<left, gone, waking, interrupted, hit, dog, wakeIn>>

Remove(q) ==
    /\ place[q] = "between" \/ q \in hit
    /\ place' = [place EXCEPT ![q] = "done"]
    /\ left' = [left EXCEPT ![q] = Forever]
    /\ interrupted' = interrupted \ {q}
    /\ hit' = hit \ {q}
    /\ UNCHANGED <<gone, waking, dog, wakeIn>>

ClientLeaves(q) ==
    /\ q \in MayLeave
    /\ ~gone[q]
    /\ gone' = [gone EXCEPT ![q] = TRUE]
    /\ waking' = waking \cup {q}
    /\ UNCHANGED <<place, left, interrupted, hit, dog, wakeIn>>

Wake(q) ==
    /\ q \in waking
    /\ waking' = waking \ {q}
    /\ dog' = IF Watched # {} THEN Notified ELSE dog
    /\ UNCHANGED <<place, left, gone, interrupted, hit, wakeIn>>

Least(numbers) == CHOOSE n \in numbers : \A m \in numbers : n <= m

Scan ==
    /\ dog = "awake" \/ (dog = "asleep" /\ wakeIn = 0)
    /\ interrupted' = interrupted \cup {q \in Watched : Due(q)}
    /\ hit' = hit \cup {q \in Watched : Due(q) /\ place[q] = "statement"}
    /\ wakeIn' = Least({Forever} \cup {IF Due(q) THEN Interval ELSE left[q] : q \in Watched})
    /\ dog' = "asleep"
    /\ UNCHANGED <<place, left, gone, waking>>

Later(n, least) == IF n = Forever \/ n = least THEN n ELSE n - 1

Tick ==
    /\ left' = [q \in Queries |-> Later(left[q], -1)]
    /\ wakeIn' = Later(wakeIn, 0)
    /\ UNCHANGED <<place, gone, waking, interrupted, hit, dog>>

Query(q) == Watch(q) \/ StatementStarts(q) \/ StatementEnds(q) \/ Remove(q)

Next == (\E q \in Queries : Query(q) \/ ClientLeaves(q) \/ Wake(q)) \/ Scan \/ Tick

Spec == Init /\ [][Next]_vars

FairSpec ==
    /\ Spec
    /\ WF_vars(Scan)
    /\ WF_vars(Tick)
    /\ \A q \in Queries :
        /\ WF_vars(Wake(q))
        /\ SF_vars(Remove(q))

NeverSleepsPastAStop ==
    dog = "asleep" => \A q \in Watched :
        /\ left[q] >= 0 => wakeIn <= left[q] \/ (gone[q] /\ wakeIn <= Interval)
        /\ left[q] < 0 => wakeIn <= Interval
        /\ gone[q] => wakeIn <= Interval \/ q \in waking

OnlyDueQueriesAreInterrupted == \A q \in interrupted \cup hit : q \in Watched /\ Due(q)

SomeoneWatches == Watched # {} => dog # "none"

DueQueriesEnd == \A q \in Queries : (q \in Watched /\ Due(q)) ~> (place[q] = "done")

PassedNearAndNone == {-1, 2, Forever}
====
