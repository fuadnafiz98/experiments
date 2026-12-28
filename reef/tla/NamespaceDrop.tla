---- MODULE NamespaceDrop ----
EXTENDS Naturals, FiniteSets

CONSTANTS Keys, Limit, MaxLives, MaxCrashes, MaxFaults

VARIABLES live, life, dropped, rows, branch, payloads, disk, queued, running, creator, start, up,
          crashes, faults

stored == <<live, life, dropped, rows, branch, payloads>>
process == <<queued, running, creator, start>>
vars == <<stored, disk, process, up, crashes, faults>>

Synced == disk' = stored'
LeftToCopy == UNCHANGED disk

Init ==
    /\ live = FALSE
    /\ life = 0
    /\ dropped = FALSE
    /\ rows = {}
    /\ branch = {}
    /\ payloads = {}
    /\ disk = stored
    /\ queued = FALSE
    /\ running = FALSE
    /\ creator = "idle"
    /\ start = "done"
    /\ up = TRUE
    /\ crashes = 0
    /\ faults = 0

Parts(available) ==
    {part \in SUBSET available : Cardinality(part) <= Limit /\ (available # {} => part # {})}

Remove(part) ==
    /\ rows' = rows \ part
    /\ dropped' = (rows' # {})
    /\ payloads' = payloads \ (part \ branch)

Create(keys) ==
    /\ up /\ creator = "idle"
    /\ ~live /\ ~dropped /\ life < MaxLives
    /\ live' = TRUE
    /\ life' = life + 1
    /\ rows' = rows \cup {<<life', k>> : k \in keys}
    /\ payloads' = payloads \cup {<<life', k>> : k \in keys}
    /\ UNCHANGED <<dropped, branch, process, up, crashes, faults>>
    /\ Synced

Branch ==
    /\ up /\ live /\ branch = {}
    /\ branch' = rows
    /\ UNCHANGED <<live, life, dropped, rows, payloads, process, up, crashes, faults>>
    /\ Synced

DropBranch ==
    /\ up /\ branch # {}
    /\ branch' = {}
    /\ payloads' = payloads \ (branch \ rows)
    /\ UNCHANGED <<live, life, dropped, rows, process, up, crashes, faults>>
    /\ Synced

Drop(part) ==
    /\ up /\ live
    /\ live' = FALSE
    /\ Remove(part)
    /\ queued' = (queued \/ dropped')
    /\ UNCHANGED <<life, branch, running, creator, start, up, crashes, faults>>
    /\ Synced

FindsOldRows ==
    /\ up /\ creator = "idle"
    /\ ~live /\ dropped /\ life < MaxLives
    /\ creator' = "removing"
    /\ UNCHANGED <<stored, disk, queued, running, start, up, crashes, faults>>

CreatorStep(part) ==
    /\ up /\ creator = "removing"
    /\ IF dropped THEN part \in Parts(rows) /\ Remove(part) ELSE part = {} /\ UNCHANGED <<rows, dropped, payloads>>
    /\ creator' = IF dropped' THEN "removing" ELSE "idle"
    /\ LeftToCopy
    /\ UNCHANGED <<live, life, branch, queued, running, start, up, crashes, faults>>

CreatorGivesUp ==
    /\ up /\ creator = "removing"
    /\ creator' = "idle"
    /\ UNCHANGED <<stored, disk, queued, running, start, up, crashes, faults>>

Take ==
    /\ up /\ queued /\ ~running
    /\ queued' = FALSE
    /\ running' = TRUE
    /\ UNCHANGED <<stored, disk, creator, start, up, crashes, faults>>

WorkerStep(part, makesWay) ==
    /\ up /\ running
    /\ IF dropped THEN part \in Parts(rows) /\ Remove(part) ELSE part = {} /\ UNCHANGED <<rows, dropped, payloads>>
    /\ running' = (dropped' /\ ~makesWay)
    /\ queued' = (queued \/ (dropped' /\ makesWay))
    /\ LeftToCopy
    /\ UNCHANGED <<live, life, branch, creator, start, up, crashes, faults>>

WorkerFails ==
    /\ up /\ running
    /\ faults < MaxFaults
    /\ faults' = faults + 1
    /\ running' = FALSE
    /\ queued' = TRUE
    /\ UNCHANGED <<stored, disk, creator, start, up, crashes>>

Copy ==
    /\ up /\ disk # stored
    /\ UNCHANGED <<stored, process, up, crashes, faults>>
    /\ Synced

Stop ==
    /\ up
    /\ crashes < MaxCrashes
    /\ crashes' = crashes + 1
    /\ up' = FALSE
    /\ queued' = FALSE
    /\ running' = FALSE
    /\ creator' = "idle"
    /\ start' = "done"
    /\ UNCHANGED <<disk, faults>>

Crash ==
    /\ Stop
    /\ UNCHANGED stored

PowerFailure ==
    /\ disk # stored
    /\ Stop
    /\ live' = disk[1]
    /\ life' = disk[2]
    /\ dropped' = disk[3]
    /\ rows' = disk[4]
    /\ branch' = disk[5]
    /\ payloads' = disk[6]

Restart ==
    /\ ~up
    /\ up' = TRUE
    /\ start' = "listing"
    /\ UNCHANGED <<stored, disk, queued, running, creator, crashes, faults>>

Resume ==
    /\ up /\ start = "listing"
    /\ start' = "done"
    /\ queued' = (queued \/ dropped)
    /\ UNCHANGED <<stored, disk, running, creator, up, crashes, faults>>

StepOfWorker == \E part \in Parts(rows) \cup {{}}, makesWay \in BOOLEAN : WorkerStep(part, makesWay)

Next ==
    \/ \E keys \in SUBSET Keys : Create(keys)
    \/ Branch \/ DropBranch
    \/ \E part \in Parts(rows) : Drop(part)
    \/ FindsOldRows \/ CreatorGivesUp
    \/ \E part \in Parts(rows) \cup {{}} : CreatorStep(part)
    \/ Take \/ StepOfWorker \/ WorkerFails
    \/ Copy \/ Crash \/ PowerFailure \/ Restart \/ Resume

Spec == Init /\ [][Next]_vars
FairSpec == Spec /\ WF_vars(Take) /\ WF_vars(StepOfWorker) /\ WF_vars(Restart) /\ WF_vars(Resume)

Visible == IF live THEN rows ELSE {}

TypeOK ==
    /\ life \in 0..MaxLives
    /\ rows \subseteq ((1..MaxLives) \X Keys)
    /\ creator \in {"idle", "removing"}
    /\ start \in {"done", "listing"}

NoDeletedRowIsRead == \A row \in Visible : row[1] = life
NewNamespaceIsClean == live => ~dropped /\ \A row \in rows : row[1] = life
NothingLeaks == (rows # {} => live \/ dropped) /\ payloads = rows \cup branch
RemovalIsNeverForgotten == up /\ dropped => queued \/ running \/ start = "listing"
OnlyRemovalsAreLost ==
    /\ disk[1] = live /\ disk[2] = life
    /\ rows \subseteq disk[4] /\ (rows # disk[4] => disk[3])
StepsAreShort == [][Cardinality(rows \ rows') <= Limit]_vars
EveryRemovalEnds == dropped ~> ~dropped
====
