---------------------------- MODULE Withdraw ----------------------------
(* Two API requests withdraw from the same account at the same time.    *)
EXTENDS Integers
CONSTANTS Clients, Amount, Initial, Atomic

VARIABLES balance, pc, withdrawn
vars == <<balance, pc, withdrawn>>

Init == /\ balance   = Initial
        /\ pc        = [c \in Clients |-> "check"]
        /\ withdrawn = 0

\* Buggy code:  if (acct.balance >= amt) { ... UPDATE SET balance = balance - amt }
Check(c) == /\ ~Atomic /\ pc[c] = "check"
            /\ pc' = [pc EXCEPT ![c] = IF balance >= Amount THEN "debit" ELSE "done"]
            /\ UNCHANGED <<balance, withdrawn>>
Debit(c) == /\ pc[c] = "debit"
            /\ balance'   = balance - Amount
            /\ withdrawn' = withdrawn + Amount
            /\ pc' = [pc EXCEPT ![c] = "done"]

\* Fixed code: UPDATE ... SET balance = balance - amt WHERE balance >= amt   (one step)
AtomicDebit(c) == /\ Atomic /\ pc[c] = "check"
                  /\ IF balance >= Amount
                       THEN balance' = balance - Amount /\ withdrawn' = withdrawn + Amount
                       ELSE UNCHANGED <<balance, withdrawn>>
                  /\ pc' = [pc EXCEPT ![c] = "done"]

Finished == (\A c \in Clients : pc[c] = "done") /\ UNCHANGED vars   \* all requests returned

Next == (\E c \in Clients : Check(c) \/ Debit(c) \/ AtomicDebit(c)) \/ Finished
Spec == Init /\ [][Next]_vars

\* Properties
NoOverdraft   == balance >= 0
MoneyConserved == balance + withdrawn = Initial
=============================================================================
