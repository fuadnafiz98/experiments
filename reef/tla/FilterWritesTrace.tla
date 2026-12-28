---- MODULE FilterWritesTrace ----
EXTENDS FilterWritesTraceData

VARIABLES trace, step

Event == Traces[trace].events[step]

Found(e) == [del |-> e.del, pat |-> e.pat, both |-> e.both, remaining |-> e.remaining]

Selected(e) == [del |-> e.del, pat |-> e.pat, remaining |-> e.remaining]

ReadIsRight(e) == Len(log) = e.at /\ ReadWith(e.w, Found(e))

CommitIsRight(e) ==
    /\ Len(log) = e.at
    /\ \/ e.via = "plan" /\ CommitPlan(e.w)
       \/ e.via = "again" /\ CommitAgain(e.w)
       \/ e.via = "locked" /\ CommitLocked(e.w, Found(e))
    /\ docs' = e.docs
    /\ LET o == log'[Len(log')].o IN Selected(o) = Selected(e) /\ Reply(o) = e.reply

AcknowledgeIsRight(e) == Acknowledge(e.w) /\ Reply(OutcomeOf(e.w)) = e.reply

EventHappens(e) ==
    CASE e.kind = "start" -> StartWith(e.w, e.r)
      [] e.kind = "read" -> ReadIsRight(e)
      [] e.kind = "refuse read" -> Len(log) = e.at /\ RefuseSnapshot(e.w)
      [] e.kind = "enqueue" -> Enqueue(e.w)
      [] e.kind = "acquire" -> Acquire(e.w)
      [] e.kind = "commit" -> CommitIsRight(e)
      [] e.kind = "refuse" -> Len(log) = e.at /\ (RefuseLocked(e.w) \/ RefuseAgain(e.w))
      [] e.kind = "abort" -> Len(log) = e.at /\ Abort(e.w)
      [] e.kind = "give up" -> GiveUp(e.w)
      [] e.kind = "acknowledge" -> AcknowledgeIsRight(e)
      [] e.kind = "end" ->
            /\ docs = e.docs
            /\ \A w \in Writers : pc[w] \in Finished \cup {"idle"}
            /\ UNCHANGED vars

TraceInit ==
    /\ trace \in DOMAIN Traces
    /\ step = 1
    /\ StartsFrom(Traces[trace].docs)

TraceNext ==
    \/ /\ step <= Len(Traces[trace].events)
       /\ EventHappens(Event)
       /\ step' = step + 1
       /\ trace' = trace
    \/ /\ step > Len(Traces[trace].events)
       /\ UNCHANGED <<vars, trace, step>>

TraceSpec == TraceInit /\ [][TraceNext]_<<vars, trace, step>>

====
