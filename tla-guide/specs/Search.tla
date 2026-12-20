----------------------------- MODULE Search -----------------------------
(* Search-as-you-type box. Each keystroke sends a request. The network  *)
(* may answer requests in any order.                                    *)
EXTENDS Naturals
CONSTANTS MaxKeys, IgnoreStale

VARIABLES latest,   \* id of the newest query the user typed
          inflight, \* ids of requests still waiting for a response
          shown     \* id of the query whose results are on screen
vars == <<latest, inflight, shown>>

Init == latest = 0 /\ inflight = {} /\ shown = 0

Type == /\ latest < MaxKeys
        /\ latest'   = latest + 1
        /\ inflight' = inflight \cup {latest + 1}
        /\ UNCHANGED shown

\* Buggy:  fetch(q).then(r => setResults(r))
\* Fixed:  fetch(q).then(r => { if (id === latestId.current) setResults(r) })
Respond(r) == /\ r \in inflight
              /\ inflight' = inflight \ {r}
              /\ shown' = IF IgnoreStale /\ r # latest THEN shown ELSE r
              /\ UNCHANGED latest

Idle == latest = MaxKeys /\ inflight = {} /\ UNCHANGED vars

Next == Type \/ (\E r \in 1..MaxKeys : Respond(r)) \/ Idle
Spec == Init /\ [][Next]_vars /\ WF_vars(\E r \in 1..MaxKeys : Respond(r))

\* Safety: once everything has settled, the screen matches what was typed
SettledIsFresh == inflight = {} => shown = latest
\* Safety (action property): results never move backwards in time
NeverGoesBack  == [][shown' >= shown]_vars
\* Liveness: eventually the screen shows the newest query, and stays that way
EventuallyFresh == <>[](shown = latest)
=============================================================================
