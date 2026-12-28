---- MODULE QueryAdmission ----
EXTENDS Naturals, Sequences, FiniteSets

CONSTANTS Queries, Weight, Namespace, Owner, Pinned, Limit, Executing, Places, Patience, MayLeave, MayExpire

ASSUME Patience \in {"none", "limited", "unlimited"}
ASSUME Limit > 0 /\ Executing > 0 /\ Places >= 0

VARIABLES phase, outcome, gone, expired, queue, active, running, tickets, asleep, line, owners, takenBy, lately

vars == <<phase, outcome, gone, expired, queue, active, running, tickets, asleep, line, owners, takenBy, lately>>

shares == <<line, owners, takenBy, lately>>

Names == {Namespace[q] : q \in Queries}

Owners == {Owner[q] : q \in Queries}

Phases == {"new", "warning", "ticketed", "queued", "gated", "lined", "admitted", "working",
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
    /\ line \in [Owners -> Seq(Queries)]
    /\ owners \in Seq(Owners)
    /\ takenBy \in [Queries -> Queries \cup {0}]
    /\ lately \subseteq Owners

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
    /\ line = [o \in Owners |-> <<>>]
    /\ owners = <<>>
    /\ takenBy = [q \in Queries |-> 0]
    /\ lately = {}

Elements(s) == {s[i] : i \in DOMAIN s}

Without(s, q) == SelectSeq(s, LAMBDA p : p # q)

Fits(q) == active[Namespace[q]] + Weight[q] <= Limit

Turn(q) == queue[Namespace[q]] # <<>> /\ Head(queue[Namespace[q]]) = q /\ Fits(q)

AtGate == {q \in Queries : phase[q] = "queued"}

InLine == {q \in Queries : phase[q] = "lined"}

Move(q, to) == phase' = [phase EXCEPT ![q] = to]

End(q, to, how) == Move(q, to) /\ outcome' = [outcome EXCEPT ![q] = how]

AfterGate(q) == IF q \in Pinned THEN "ticket" ELSE "gate"

Lost(q) == takenBy[q] # 0

HoldsTicket(q) == phase[q] \notin {"new", "done"}

HoldsPlace(q) == HoldsTicket(q) /\ ~Lost(q)

HoldsExecuting(q) == phase[q] \in {"admitted", "working", "exec"}

Waits(q) == HoldsPlace(q) /\ ~HoldsExecuting(q) /\ phase[q] \notin {"gate", "ticket"}

Held(o) == Cardinality({q \in Queries : Owner[q] = o /\ HoldsPlace(q)})

Running == [o \in Owners |-> Cardinality({q \in Queries : Owner[q] = o /\ HoldsExecuting(q)})]

NotRunning(q) == HoldsPlace(q) /\ ~HoldsExecuting(q)

HeldByLoudest == {Held(Owner[p]) : p \in {p \in Queries : NotRunning(p)}}

Losers(q) == {p \in Queries :
    /\ NotRunning(p)
    /\ \A held \in HeldByLoudest : Held(Owner[p]) >= held
    /\ Held(Owner[p]) > Held(Owner[q]) + 1}

Share == IF Executing < 4 THEN 1 ELSE Executing \div 4

MostFor(o, order) == IF Len(order) = 1 /\ lately \subseteq {o} THEN Executing ELSE Share

NextOf(waiting, order, runs, sum) ==
    LET ready == {i \in DOMAIN order :
                    waiting[order[i]] # <<>> /\ runs[order[i]] < MostFor(order[i], order)}
        best == {i \in ready : \A j \in ready :
                    runs[order[i]] < runs[order[j]] \/ (runs[order[i]] = runs[order[j]] /\ i <= j)}
    IN IF sum >= Executing THEN {} ELSE {Head(waiting[order[i]]) : i \in best}

NextInLine == NextOf(line, owners, Running, running)

TakeTicket(q) ==
    /\ phase[q] = "new"
    /\ \/ /\ tickets < Executing + Places
          /\ Move(q, "ticketed")
          /\ tickets' = tickets + 1
          /\ UNCHANGED <<outcome, line, takenBy, asleep>>
          /\ owners' = IF Owner[q] \in Elements(owners) THEN owners ELSE Append(owners, Owner[q])
       \/ /\ tickets >= Executing + Places
          /\ Losers(q) = {}
          /\ End(q, "done", "refused")
          /\ UNCHANGED <<tickets, line, owners, takenBy, asleep>>
       \/ /\ tickets >= Executing + Places
          /\ \E p \in Losers(q) :
                /\ takenBy' = [takenBy EXCEPT ![p] = q]
                /\ line' = [line EXCEPT ![Owner[p]] = Without(@, p)]
          /\ Move(q, "warning")
          /\ asleep' = asleep \ InLine
          /\ owners' = IF Owner[q] \in Elements(owners) THEN owners ELSE Append(owners, Owner[q])
          /\ UNCHANGED <<outcome, tickets>>
    /\ UNCHANGED <<gone, expired, queue, active, running, lately>>

Warn(q) ==
    /\ phase[q] = "warning"
    /\ Move(q, "ticketed")
    /\ \/ asleep' = asleep \ AtGate
       \/ (\A p \in AtGate : takenBy[p] # q) /\ UNCHANGED asleep
    /\ UNCHANGED <<outcome, gone, expired, queue, active, running, tickets, shares>>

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
       ELSE IF Patience = "none" \/ Lost(q)
       THEN End(q, "ticket", "refused") /\ UNCHANGED <<queue, active, asleep>>
       ELSE /\ Move(q, "queued")
            /\ queue' = [queue EXCEPT ![n] = Append(@, q)]
            /\ asleep' = asleep \cup {q}
            /\ UNCHANGED <<outcome, active>>
    /\ UNCHANGED <<gone, expired, running, tickets, shares>>

LeaveQueue(q) ==
    LET n == Namespace[q]
        rest == Without(queue[n], q)
    IN /\ queue' = [queue EXCEPT ![n] = rest]
       /\ asleep' = IF rest # <<>> THEN asleep \ AtGate ELSE asleep \ {q}

LookAtGate(q) ==
    /\ phase[q] = "queued"
    /\ q \notin asleep
    /\ IF Lost(q)
       THEN End(q, "ticket", "refused") /\ LeaveQueue(q) /\ UNCHANGED active
       ELSE IF Turn(q)
       THEN /\ Move(q, "gated")
            /\ active' = [active EXCEPT ![Namespace[q]] = @ + Weight[q]]
            /\ LeaveQueue(q)
            /\ UNCHANGED outcome
       ELSE asleep' = asleep \cup {q} /\ UNCHANGED <<phase, outcome, active, queue>>
    /\ UNCHANGED <<gone, expired, running, tickets, shares>>

GiveUpAtGate(q) ==
    /\ Patience = "limited"
    /\ phase[q] = "queued"
    /\ ~Turn(q) \/ Lost(q)
    /\ End(q, "ticket", "refused")
    /\ LeaveQueue(q)
    /\ UNCHANGED <<gone, expired, active, running, tickets, shares>>

Joined(q) == IF phase[q] = "gated" THEN [line EXCEPT ![Owner[q]] = Append(@, q)] ELSE line

NextWith(q) == NextOf(Joined(q), owners, Running, running)

Admit(q) ==
    LET o == Owner[q]
        rest == [Joined(q) EXCEPT ![o] = Without(@, q)]
        moved == Append(Without(owners, o), o)
    IN
    /\ Move(q, "admitted")
    /\ running' = running + 1
    /\ line' = rest
    /\ owners' = moved
    /\ asleep' = IF NextOf(rest, moved, [Running EXCEPT ![o] = @ + 1], running + 1) # {}
                 THEN asleep \ InLine ELSE asleep \ {q}
    /\ UNCHANGED outcome

LookAtLimit(q) ==
    /\ \/ phase[q] = "gated"
       \/ /\ phase[q] = "lined"
          /\ \/ q \notin asleep
             \/ NextInLine = {q} /\ (Patience # "unlimited" \/ Running[Owner[q]] >= Share)
    /\ IF Lost(q)
       THEN End(q, AfterGate(q), "refused") /\ UNCHANGED <<running, line, owners, asleep>>
       ELSE IF NextWith(q) = {q}
       THEN Admit(q)
       ELSE /\ Move(q, "lined")
            /\ line' = Joined(q)
            /\ asleep' = asleep \cup {q}
            /\ UNCHANGED <<running, owners, outcome>>
    /\ UNCHANGED <<gone, expired, queue, active, tickets, takenBy, lately>>

Spare(q) == running + Cardinality(NextWith(q)) < Executing

OutOfTime(q) ==
    /\ Patience # "unlimited"
    /\ phase[q] \in {"gated", "lined"}
    /\ ~Lost(q)
    /\ NextWith(q) # {q}

StartLate(q) ==
    /\ OutOfTime(q)
    /\ Spare(q)
    /\ Admit(q)
    /\ UNCHANGED <<gone, expired, queue, active, tickets, takenBy, lately>>

GiveUpAtLimit(q) ==
    /\ OutOfTime(q)
    /\ ~Spare(q)
    /\ End(q, AfterGate(q), "refused")
    /\ asleep' = asleep \ {q}
    /\ line' = [line EXCEPT ![Owner[q]] = Without(@, q)]
    /\ UNCHANGED <<gone, expired, queue, active, running, tickets, owners, takenBy, lately>>

Stopped(q) == IF gone[q] THEN "cancelled" ELSE "expired"

Begin(q) ==
    /\ phase[q] = "admitted"
    /\ IF gone[q] \/ expired[q]
       THEN End(q, "exec", Stopped(q))
       ELSE Move(q, "working") /\ UNCHANGED outcome
    /\ UNCHANGED <<gone, expired, queue, active, running, tickets, asleep, shares>>

Finish(q) ==
    /\ phase[q] = "working"
    /\ \/ End(q, "exec", "failed")
       \/ End(q, "exec", IF gone[q] \/ expired[q] THEN Stopped(q) ELSE "answered")
    /\ UNCHANGED <<gone, expired, queue, active, running, tickets, asleep, shares>>

FreeExecuting(q) ==
    /\ phase[q] = "exec"
    /\ Move(q, AfterGate(q))
    /\ running' = running - 1
    /\ asleep' = asleep \ InLine
    /\ UNCHANGED <<outcome, gone, expired, queue, active, tickets, shares>>

FreeGate(q) ==
    /\ phase[q] = "gate"
    /\ Move(q, "ticket")
    /\ active' = [active EXCEPT ![Namespace[q]] = @ - Weight[q]]
    /\ asleep' = asleep \ AtGate
    /\ UNCHANGED <<outcome, gone, expired, queue, running, tickets, shares>>

FreeTicket(q) ==
    /\ phase[q] = "ticket"
    /\ Move(q, "done")
    /\ IF Lost(q)
       THEN UNCHANGED <<tickets, owners, lately>>
       ELSE /\ tickets' = tickets - 1
            /\ IF Held(Owner[q]) = 1
               THEN owners' = Without(owners, Owner[q]) /\ lately' = lately \cup {Owner[q]}
               ELSE UNCHANGED <<owners, lately>>
    /\ UNCHANGED <<outcome, gone, expired, queue, active, running, asleep, line, takenBy>>

Forget(o) ==
    /\ o \in lately
    /\ lately' = lately \ {o}
    /\ UNCHANGED <<phase, outcome, gone, expired, queue, active, running, tickets, asleep, line, owners,
                  takenBy>>

ClientLeaves(q) ==
    /\ q \in MayLeave
    /\ phase[q] # "done"
    /\ ~gone[q]
    /\ gone' = [gone EXCEPT ![q] = TRUE]
    /\ UNCHANGED <<phase, outcome, expired, queue, active, running, tickets, asleep, shares>>

TimeRunsOut(q) ==
    /\ q \in MayExpire
    /\ phase[q] # "done"
    /\ ~expired[q]
    /\ expired' = [expired EXCEPT ![q] = TRUE]
    /\ UNCHANGED <<phase, outcome, gone, queue, active, running, tickets, asleep, shares>>

Own(q) ==
    \/ TakeTicket(q) \/ Warn(q) \/ Arrive(q) \/ LookAtGate(q) \/ LookAtLimit(q) \/ Begin(q) \/ Finish(q)
    \/ FreeExecuting(q) \/ FreeGate(q) \/ FreeTicket(q)

GiveUp(q) == GiveUpAtGate(q) \/ StartLate(q) \/ GiveUpAtLimit(q)

Next == \/ \E q \in Queries : Own(q) \/ GiveUp(q) \/ ClientLeaves(q) \/ TimeRunsOut(q)
        \/ \E o \in Owners : Forget(o)

Spec == Init /\ [][Next]_vars

FairSpec == Spec /\ \A q \in Queries : WF_vars(Own(q) \/ GiveUp(q))

RECURSIVE Sum(_)
Sum(some) == IF some = {} THEN 0 ELSE LET q == CHOOSE q \in some : TRUE IN Weight[q] + Sum(some \ {q})

HoldsGate(q) ==
    q \notin Pinned /\ phase[q] \in {"gated", "lined", "admitted", "working", "exec", "gate"}

WeightsWithinLimit == \A n \in Names : Sum({q \in Queries : HoldsGate(q) /\ Namespace[q] = n}) <= Limit

ExecutingWithinLimit == Cardinality({q \in Queries : HoldsExecuting(q)}) <= Executing

TicketsWithinLimit == Cardinality({q \in Queries : HoldsPlace(q)}) <= Executing + Places

EverySlotAccountedFor ==
    /\ \A n \in Names : active[n] = Sum({q \in Queries : HoldsGate(q) /\ Namespace[q] = n})
    /\ running = Cardinality({q \in Queries : HoldsExecuting(q)})
    /\ tickets = Cardinality({q \in Queries : HoldsPlace(q)})

NothingLeftBehind ==
    (\A q \in Queries : phase[q] \in {"new", "done"}) =>
        /\ \A n \in Names : active[n] = 0 /\ queue[n] = <<>>
        /\ running = 0 /\ tickets = 0 /\ asleep = {}
        /\ owners = <<>> /\ \A o \in Owners : line[o] = <<>>

QueueIsWhoWaits ==
    \A n \in Names :
        /\ Elements(queue[n]) = {q \in AtGate : Namespace[q] = n}
        /\ Cardinality(Elements(queue[n])) = Len(queue[n])

LinesAreWhoWaits ==
    \A o \in Owners :
        /\ Elements(line[o]) = {q \in InLine : Owner[q] = o /\ ~Lost(q)}
        /\ Cardinality(Elements(line[o])) = Len(line[o])
        /\ (o \in Elements(owners)) = (Held(o) > 0)

NoLostWakeUp ==
    \A q \in asleep : \/ /\ phase[q] = "queued"
                         /\ IF Lost(q) THEN phase[takenBy[q]] = "warning" ELSE ~Turn(q)
                      \/ /\ phase[q] = "lined"
                         /\ ~Lost(q)
                         /\ NextInLine # {q} \/ Running[Owner[q]] >= Share

OutcomeIffEnded == \A q \in Queries :
    (outcome[q] # "none") <=> (phase[q] \in {"exec", "gate", "ticket", "done"})

Ahead(q) ==
    LET waiting == queue[Namespace[q]] IN
    {p \in Elements(waiting) : p # q /\ (q \in Elements(waiting) =>
        \E i, j \in DOMAIN waiting : i < j /\ waiting[i] = p /\ waiting[j] = q)}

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
        \/ phase[q] \in {"ticketed", "queued"} /\ (Lost(q) \/ Ahead(q) # {} \/ ~Fits(q))
        \/ phase[q] \in {"gated", "lined"} /\ (Lost(q) \/ ~Spare(q))]_vars

Starts(q) == phase[q] # "admitted" /\ phase'[q] = "admitted"

StartsInTurn(q) == Starts(q) /\ NextWith(q) = {q}

LateOnlyInASparePlace ==
    [][\A q \in Queries : Starts(q) /\ ~StartsInTurn(q) => Patience # "unlimited" /\ Spare(q)]_vars

NotRefusedBesideAHog ==
    [][\A q \in Queries : phase[q] = "new" /\ outcome'[q] = "refused" =>
        ~\E p \in Queries :
            Owner[p] # Owner[q] /\ Waits(p) /\ 2 * Held(Owner[p]) > Executing + Places + 1]_vars

TakenFromTheLoudest ==
    [][\A p \in Queries : ~Lost(p) /\ Lost(p)' =>
        /\ ~HoldsExecuting(p)
        /\ Held(Owner[p]) > Held(Owner[takenBy'[p]]) + 1]_vars

ShareBesideOthers ==
    [][\A q \in Queries :
        StartsInTurn(q) /\ (\E o \in Owners \ {Owner[q]} : Held(o) > 0 \/ o \in lately) =>
            Running[Owner[q]] < Share]_vars

FewestGetsTheNextPlace ==
    [][\A q \in Queries : StartsInTurn(q) => \A p \in InLine :
        ~Lost(p) /\ Running[Owner[p]] < Running[Owner[q]] => Running[Owner[p]] >= Share]_vars

StartsInOrder ==
    [][\A q \in Queries : StartsInTurn(q) => \A p \in Elements(line[Owner[q]]) :
        p = q \/ (phase[q] = "lined" /\ \E i, j \in DOMAIN line[Owner[q]] :
            i < j /\ line[Owner[q]][i] = q /\ line[Owner[q]][j] = p)]_vars

EveryQueryEnds == \A q \in Queries : (phase[q] # "new") ~> (phase[q] = "done")

EveryWaiterIsAdmitted ==
    \A q \in Queries : (phase[q] \in {"queued", "gated", "lined"}) ~> (phase[q] = "admitted" \/ Lost(q))

FourWeights == [q \in Queries |-> CASE q = 1 -> 1 [] q = 2 -> 3 [] q = 3 -> 2 [] OTHER -> 1]
FourNames == [q \in Queries |-> "a"]
OneOwner == [q \in Queries |-> "all"]
TwoOwners == [q \in Queries |-> IF q <= 2 THEN "x" ELSE "y"]
LoudOwner == [q \in Queries |-> IF q <= 3 THEN "x" ELSE "y"]
MixedWeights == [q \in Queries |-> CASE q = 1 -> 2 [] q = 2 -> 3 [] q = 3 -> 1 [] q = 4 -> 3 [] OTHER -> 4]
MixedNames == [q \in Queries |-> IF q <= 3 THEN "a" ELSE "b"]
====
