---- MODULE QueryAdmission ----
EXTENDS Naturals, Sequences, FiniteSets

CONSTANTS Queries, Weight, Namespace, Pinned, Limit, Executing, Places, Patience, MayLeave, MayExpire

ASSUME Patience \in {"none", "limited", "unlimited"}
ASSUME Limit > 0 /\ Executing > 0 /\ Places >= 0

VARIABLES phase, outcome, gone, expired, queue, active, running, tickets, asleep

vars == <<phase, outcome, gone, expired, queue, active, running, tickets, asleep>>

Names == {Namespace[q] : q \in Queries}

Phases == {"new", "ticketed", "queued", "gated", "lined", "admitted", "working",
           "exec", "gate", "ticket", "done"}

Outcomes == {"none", "answered", "failed", "refused", "cancelled", "expired"}

TypeOK ==
    /\ phase \in [Queries -> Phases]
    /\ outcome \in [Queries -> Outcomes]
    /\ gone \in [Queries -> BOOLEAN]
    /\ expired \in [Queries -> BOOLEAN]
    /\ queue \in [Names -> Seq(Queries)]
    /\ active \in [Names -> Nat]
    /\ running \in Nat
    /\ tickets \in Nat
    /\ asleep \subseteq Queries

Init ==
    /\ phase = [q \in Queries |-> "new"]
    /\ outcome = [q \in Queries |-> "none"]
    /\ gone = [q \in Queries |-> FALSE]
    /\ expired = [q \in Queries |-> FALSE]
    /\ queue = [n \in Names |-> <<>>]
    /\ active = [n \in Names |-> 0]
    /\ running = 0
    /\ tickets = 0
    /\ asleep = {}

Elements(s) == {s[i] : i \in DOMAIN s}

Without(s, q) == SelectSeq(s, LAMBDA p : p # q)

Fits(q) == active[Namespace[q]] + Weight[q] <= Limit

Turn(q) == queue[Namespace[q]] # <<>> /\ Head(queue[Namespace[q]]) = q /\ Fits(q)

AtGate == {q \in Queries : phase[q] = "queued"}

InLine == {q \in Queries : phase[q] = "lined"}

Move(q, to) == phase' = [phase EXCEPT ![q] = to]

End(q, to, how) == Move(q, to) /\ outcome' = [outcome EXCEPT ![q] = how]

AfterGate(q) == IF q \in Pinned THEN "ticket" ELSE "gate"

TakeTicket(q) ==
    /\ phase[q] = "new"
    /\ IF tickets < Executing + Places
       THEN Move(q, "ticketed") /\ tickets' = tickets + 1 /\ UNCHANGED outcome
       ELSE End(q, "done", "refused") /\ UNCHANGED tickets
    /\ UNCHANGED <<gone, expired, queue, active, running, asleep>>

Arrive(q) ==
    LET n == Namespace[q] IN
    /\ phase[q] = "ticketed"
    /\ IF Weight[q] \notin 1..Limit
       THEN End(q, "ticket", "failed") /\ UNCHANGED <<queue, active, asleep>>
       ELSE IF q \in Pinned
       THEN Move(q, "gated") /\ UNCHANGED <<outcome, queue, active, asleep>>
       ELSE IF queue[n] = <<>> /\ Fits(q)
       THEN /\ Move(q, "gated")
            /\ active' = [active EXCEPT ![n] = @ + Weight[q]]
            /\ UNCHANGED <<outcome, queue, asleep>>
       ELSE IF Patience = "none"
       THEN End(q, "ticket", "refused") /\ UNCHANGED <<queue, active, asleep>>
       ELSE /\ Move(q, "queued")
            /\ queue' = [queue EXCEPT ![n] = Append(@, q)]
            /\ asleep' = asleep \cup {q}
            /\ UNCHANGED <<outcome, active>>
    /\ UNCHANGED <<gone, expired, running, tickets>>

LeaveQueue(q) ==
    LET n == Namespace[q]
        rest == Without(queue[n], q)
    IN /\ queue' = [queue EXCEPT ![n] = rest]
       /\ asleep' = IF rest # <<>> THEN asleep \ AtGate ELSE asleep \ {q}

LookAtGate(q) ==
    /\ phase[q] = "queued"
    /\ q \notin asleep
    /\ IF Turn(q)
       THEN /\ Move(q, "gated")
            /\ active' = [active EXCEPT ![Namespace[q]] = @ + Weight[q]]
            /\ LeaveQueue(q)
       ELSE asleep' = asleep \cup {q} /\ UNCHANGED <<phase, active, queue>>
    /\ UNCHANGED <<outcome, gone, expired, running, tickets>>

GiveUpAtGate(q) ==
    /\ Patience = "limited"
    /\ phase[q] = "queued"
    /\ ~Turn(q)
    /\ End(q, "ticket", "refused")
    /\ LeaveQueue(q)
    /\ UNCHANGED <<gone, expired, active, running, tickets>>

LookAtLimit(q) ==
    /\ phase[q] = "gated" \/ (phase[q] = "lined" /\ q \notin asleep)
    /\ IF running < Executing
       THEN Move(q, "admitted") /\ running' = running + 1 /\ UNCHANGED asleep
       ELSE /\ Move(q, "lined")
            /\ asleep' = asleep \cup {q}
            /\ UNCHANGED running
    /\ UNCHANGED <<outcome, gone, expired, queue, active, tickets>>

GiveUpAtLimit(q) ==
    /\ Patience # "unlimited"
    /\ phase[q] = "lined"
    /\ running >= Executing
    /\ End(q, AfterGate(q), "refused")
    /\ asleep' = asleep \ {q}
    /\ UNCHANGED <<gone, expired, queue, active, running, tickets>>

Stopped(q) == IF gone[q] THEN "cancelled" ELSE "expired"

Begin(q) ==
    /\ phase[q] = "admitted"
    /\ IF gone[q] \/ expired[q]
       THEN End(q, "exec", Stopped(q))
       ELSE Move(q, "working") /\ UNCHANGED outcome
    /\ UNCHANGED <<gone, expired, queue, active, running, tickets, asleep>>

Finish(q) ==
    /\ phase[q] = "working"
    /\ \/ End(q, "exec", "failed")
       \/ End(q, "exec", IF gone[q] \/ expired[q] THEN Stopped(q) ELSE "answered")
    /\ UNCHANGED <<gone, expired, queue, active, running, tickets, asleep>>

FreeExecuting(q) ==
    /\ phase[q] = "exec"
    /\ Move(q, AfterGate(q))
    /\ running' = running - 1
    /\ asleep' = asleep \ InLine
    /\ UNCHANGED <<outcome, gone, expired, queue, active, tickets>>

FreeGate(q) ==
    /\ phase[q] = "gate"
    /\ Move(q, "ticket")
    /\ active' = [active EXCEPT ![Namespace[q]] = @ - Weight[q]]
    /\ asleep' = asleep \ AtGate
    /\ UNCHANGED <<outcome, gone, expired, queue, running, tickets>>

FreeTicket(q) ==
    /\ phase[q] = "ticket"
    /\ Move(q, "done")
    /\ tickets' = tickets - 1
    /\ UNCHANGED <<outcome, gone, expired, queue, active, running, asleep>>

ClientLeaves(q) ==
    /\ q \in MayLeave
    /\ phase[q] # "done"
    /\ ~gone[q]
    /\ gone' = [gone EXCEPT ![q] = TRUE]
    /\ UNCHANGED <<phase, outcome, expired, queue, active, running, tickets, asleep>>

TimeRunsOut(q) ==
    /\ q \in MayExpire
    /\ phase[q] # "done"
    /\ ~expired[q]
    /\ expired' = [expired EXCEPT ![q] = TRUE]
    /\ UNCHANGED <<phase, outcome, gone, queue, active, running, tickets, asleep>>

Own(q) ==
    \/ TakeTicket(q) \/ Arrive(q) \/ LookAtGate(q) \/ LookAtLimit(q) \/ Begin(q) \/ Finish(q)
    \/ FreeExecuting(q) \/ FreeGate(q) \/ FreeTicket(q)

GiveUp(q) == GiveUpAtGate(q) \/ GiveUpAtLimit(q)

Next == \E q \in Queries : Own(q) \/ GiveUp(q) \/ ClientLeaves(q) \/ TimeRunsOut(q)

Spec == Init /\ [][Next]_vars

FairSpec == Spec /\ \A q \in Queries : WF_vars(Own(q) \/ GiveUp(q))

RECURSIVE Sum(_)
Sum(some) == IF some = {} THEN 0 ELSE LET q == CHOOSE q \in some : TRUE IN Weight[q] + Sum(some \ {q})

HoldsTicket(q) == phase[q] \notin {"new", "done"}

HoldsGate(q) ==
    q \notin Pinned /\ phase[q] \in {"gated", "lined", "admitted", "working", "exec", "gate"}

HoldsExecuting(q) == phase[q] \in {"admitted", "working", "exec"}

WeightsWithinLimit == \A n \in Names : Sum({q \in Queries : HoldsGate(q) /\ Namespace[q] = n}) <= Limit

ExecutingWithinLimit == Cardinality({q \in Queries : HoldsExecuting(q)}) <= Executing

TicketsWithinLimit == Cardinality({q \in Queries : HoldsTicket(q)}) <= Executing + Places

EverySlotAccountedFor ==
    /\ \A n \in Names : active[n] = Sum({q \in Queries : HoldsGate(q) /\ Namespace[q] = n})
    /\ running = Cardinality({q \in Queries : HoldsExecuting(q)})
    /\ tickets = Cardinality({q \in Queries : HoldsTicket(q)})

NothingLeftBehind ==
    (\A q \in Queries : phase[q] \in {"new", "done"}) =>
        /\ \A n \in Names : active[n] = 0 /\ queue[n] = <<>>
        /\ running = 0 /\ tickets = 0 /\ asleep = {}

QueueIsWhoWaits ==
    \A n \in Names :
        /\ Elements(queue[n]) = {q \in AtGate : Namespace[q] = n}
        /\ Cardinality(Elements(queue[n])) = Len(queue[n])

NoLostWakeUp ==
    \A q \in asleep : \/ phase[q] = "queued" /\ ~Turn(q)
                      \/ phase[q] = "lined" /\ running >= Executing

OutcomeIffEnded == \A q \in Queries :
    (outcome[q] # "none") <=> (phase[q] \in {"exec", "gate", "ticket", "done"})

Ahead(q) ==
    LET line == queue[Namespace[q]] IN
    {p \in Elements(line) : p # q /\ (q \in Elements(line) =>
        \E i, j \in DOMAIN line : i < j /\ line[i] = p /\ line[j] = q)}

NoOvertaking == [][\A q \in Queries : ~HoldsGate(q) /\ HoldsGate(q)' => Ahead(q) = {}]_vars

NobodyJumpsAhead ==
    [][\A q \in Queries : phase[q] = "queued" /\ phase'[q] = "queued" => Ahead(q)' \subseteq Ahead(q)]_vars

StoppedNeverStarts ==
    [][\A q \in Queries : (gone[q] \/ expired[q]) /\ phase[q] # "working" => phase'[q] # "working"]_vars

StoppedNeverAnswers ==
    [][\A q \in Queries : (gone[q] \/ expired[q]) /\ outcome[q] = "none" => outcome'[q] # "answered"]_vars

RefusedOnlyWhenFull ==
    [][\A q \in Queries : outcome[q] = "none" /\ outcome'[q] = "refused" =>
        \/ phase[q] = "new" /\ tickets >= Executing + Places
        \/ phase[q] \in {"ticketed", "queued"} /\ (Ahead(q) # {} \/ ~Fits(q))
        \/ phase[q] = "lined" /\ running >= Executing]_vars

EveryQueryEnds == \A q \in Queries : (phase[q] # "new") ~> (phase[q] = "done")

EveryWaiterIsAdmitted ==
    \A q \in Queries : (phase[q] \in {"queued", "gated", "lined"}) ~> (phase[q] = "admitted")

FourWeights == [q \in Queries |-> CASE q = 1 -> 1 [] q = 2 -> 3 [] q = 3 -> 2 [] OTHER -> 1]
FourNames == [q \in Queries |-> "a"]
MixedWeights == [q \in Queries |-> CASE q = 1 -> 2 [] q = 2 -> 3 [] q = 3 -> 1 [] q = 4 -> 3 [] OTHER -> 4]
MixedNames == [q \in Queries |-> IF q <= 3 THEN "a" ELSE "b"]
====
