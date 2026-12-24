/- The background worker reads rows and computes their entries without the write lock, and applies
   them in a later transaction (reef/ivf.py, _drain). One writer commits any number of changes at
   any point between, before and after. `entry` is what a full rebuild stores for a document. -/
import Lean

namespace WorkerStep
variable {D E : Type}

structure State (D E : Type) where
  doc : Nat → Option D
  /-- Goes up with every write of the key, also with one that restores an earlier value. -/
  version : Nat → Nat
  index : Nat → Option E
  /-- Whether the entry of the key is one that the worker still has to replace. -/
  older : Nat → Bool
  /-- What the worker has read and not applied: the version and the document of each key. -/
  read : Nat → Option (Nat × Option D)

inductive Event (D : Type) where
  /-- The writer stores or deletes a document and maintains its entry in the same transaction. -/
  | write (key : Nat) (value : Option D)
  /-- The worker reads those of the keys that still have an older entry. -/
  | read (keys : List Nat)
  /-- The worker takes the write lock and stores the entries of the rows that have not changed. -/
  | apply

def step (entry : D → E) (s : State D E) : Event D → State D E
  | .write k v =>
    { s with
      doc := fun i => if i = k then v else s.doc i
      version := fun i => if i = k then s.version k + 1 else s.version i
      index := fun i => if i = k then v.map entry else s.index i
      older := fun i => if i = k then false else s.older i }
  | .read keys =>
    { s with read := fun i =>
        if keys.contains i && s.older i then some (s.version i, s.doc i) else none }
  | .apply =>
    { s with
      index := fun i => match s.read i with
        | some (v, d) => if v = s.version i then d.map entry else s.index i
        | none => s.index i
      older := fun i => match s.read i with
        | some (v, _) => if v = s.version i then false else s.older i
        | none => s.older i
      read := fun _ => none }

def run (entry : D → E) (s : State D E) (events : List (Event D)) : State D E :=
  events.foldl (step entry) s

/-- Every entry that is not older is that of the present document, and what the worker holds is
    the present document unless the version tells otherwise. -/
structure Good (entry : D → E) (s : State D E) : Prop where
  placed : ∀ k, s.older k = false → s.index k = (s.doc k).map entry
  past : ∀ k v d, s.read k = some (v, d) → v ≤ s.version k
  same : ∀ k v d, s.read k = some (v, d) → v = s.version k → d = s.doc k ∧ s.older k = true
  moved : ∀ k v d, s.read k = some (v, d) → v ≠ s.version k → s.older k = false

theorem step_good (entry : D → E) (s : State D E) (event : Event D) (good : Good entry s) :
    Good entry (step entry s event) := by
  cases event with
  | write k v =>
    constructor
    · intro i h
      by_cases e : i = k
      · simp [step, e]
      · simp only [step, e, if_false] at h ⊢
        exact good.placed i h
    · intro i w d h
      have p := good.past i w d h
      by_cases e : i = k
      · subst e; simp only [step, if_true]; omega
      · simpa [step, e] using p
    · intro i w d h now
      have p := good.past i w d h
      by_cases e : i = k
      · subst e; simp only [step, if_true] at now; omega
      · simp only [step, e, if_false] at now ⊢
        exact good.same i w d h now
    · intro i w d h now
      by_cases e : i = k
      · simp [step, e]
      · simp only [step, e, if_false] at now ⊢
        exact good.moved i w d h now
  | read keys =>
    have held : ∀ i w d, (step entry s (.read keys)).read i = some (w, d) →
        w = s.version i ∧ d = s.doc i ∧ s.older i = true := by
      intro i w d h
      simp only [step] at h
      split at h
      · rename_i c
        simp only [Bool.and_eq_true] at c
        injection h with h
        injection h with a b
        exact ⟨a.symm, b.symm, c.2⟩
      · contradiction
    constructor
    · exact good.placed
    · intro i w d h
      exact Nat.le_of_eq (held i w d h).1
    · intro i w d h _
      exact (held i w d h).2
    · intro i w d h changed
      exact absurd (held i w d h).1 changed
  | apply =>
    constructor
    · intro i h
      simp only [step] at h ⊢
      split
      · rename_i w d r
        rw [r] at h
        split
        · rename_i now
          rw [(good.same i w d r now).1]
        · rename_i changed
          exact good.placed i (good.moved i w d r changed)
      · rename_i r
        rw [r] at h
        exact good.placed i h
    all_goals
      intro i w d h
      simp [step] at h

theorem run_good (entry : D → E) (s : State D E) (events : List (Event D)) (good : Good entry s) :
    Good entry (run entry s events) := by
  induction events generalizing s with
  | nil => exact good
  | cons event _ ih => exact ih _ (step_good entry s event good)

/-- Whatever the interleaving, an index without older entries is that of a full rebuild. -/
theorem drained_is_rebuilt (entry : D → E) (s : State D E) (events : List (Event D))
    (good : Good entry s) (drained : ∀ k, (run entry s events).older k = false) :
    (run entry s events).index = fun k => ((run entry s events).doc k).map entry := by
  funext k
  exact (run_good entry s events good).placed k (drained k)

def writes (changes : List (Nat × Option D)) : List (Event D) :=
  changes.map fun (k, v) => .write k v

theorem older_stays (entry : D → E) (s : State D E) (event : Event D) (k : Nat)
    (placed : s.older k = false) : (step entry s event).older k = false := by
  cases event with
  | write i v =>
    simp only [step]
    split
    · rfl
    · exact placed
  | read keys => exact placed
  | apply =>
    simp only [step]
    split
    · split
      · rfl
      · exact placed
    · exact placed

theorem writes_keep_read (entry : D → E) (s : State D E) (changes : List (Nat × Option D)) :
    (run entry s (writes changes)).read = s.read := by
  induction changes generalizing s with
  | nil => rfl
  | cons change _ ih => exact ih (step entry s (.write change.1 change.2))

/-- One round leaves no older entry among its keys, so rounds over all keys drain the index. -/
theorem round_places (entry : D → E) (s : State D E) (keys : List Nat)
    (changes : List (Nat × Option D)) (good : Good entry s) (k : Nat)
    (covered : s.older k = true → keys.contains k = true) :
    (step entry (run entry (step entry s (.read keys)) (writes changes)) .apply).older k = false := by
  have after := run_good entry _ (writes changes) (step_good entry s (.read keys) good)
  have kept := writes_keep_read entry (step entry s (.read keys)) changes
  cases o : s.older k with
  | false =>
    apply older_stays
    have start : (step entry s (.read keys)).older k = false := o
    clear after kept
    generalize step entry s (.read keys) = t at start
    induction changes generalizing t with
    | nil => exact start
    | cons change _ ih => exact ih _ (older_stays entry t _ k start)
  | true =>
    have held : (run entry (step entry s (.read keys)) (writes changes)).read k
        = some (s.version k, s.doc k) := by
      rw [kept]
      simp only [step, covered o, o, Bool.and_self, if_true]
    generalize run entry (step entry s (.read keys)) (writes changes) = t at after held
    simp only [step, held]
    split
    · rfl
    · rename_i changed
      exact after.moved k _ _ held changed

/-- Read, any writes, apply: the index is that of a full rebuild of the final documents. -/
theorem two_phase_rebuild (entry : D → E) (s : State D E) (keys : List Nat)
    (changes : List (Nat × Option D)) (good : Good entry s)
    (covered : ∀ k, s.older k = true → keys.contains k = true) :
    let final := step entry (run entry (step entry s (.read keys)) (writes changes)) .apply
    final.index = fun k => (final.doc k).map entry := by
  intro final
  funext k
  have good' : Good entry final :=
    step_good entry _ _ (run_good entry _ _ (step_good entry s _ good))
  exact good'.placed k (round_places entry s keys changes good k (covered k))

/-- _migrate has no versions. It tests whether the row still has an older entry. -/
theorem older_tells_version (entry : D → E) (s : State D E) (events : List (Event D))
    (good : Good entry s) (k v : Nat) (d : Option D)
    (held : (run entry s events).read k = some (v, d)) :
    v = (run entry s events).version k ↔ (run entry s events).older k = true := by
  have g := run_good entry s events good
  constructor
  · exact fun now => (g.same k v d held now).2
  · intro older
    cases Nat.decEq v ((run entry s events).version k) with
    | isTrue now => exact now
    | isFalse changed => rw [g.moved k v d held changed] at older; contradiction

/-- An index in which every entry is older, or in which none is and all are right, may start. -/
theorem fresh_good (entry : D → E) (doc : Nat → Option D) (index : Nat → Option E) :
    Good entry { doc, index, version := fun _ => 0, older := fun _ => true, read := fun _ => none } :=
  ⟨by simp, by simp, by simp, by simp⟩

def unchecked (entry : D → E) (s : State D E) : State D E :=
  { s with index := fun i => match s.read i with
      | some (_, d) => d.map entry
      | none => s.index i }

/-- The test is needed: a step that applies every row it read can bring back a deleted document. -/
theorem unchecked_step_is_wrong : ∃ (s : State Nat Nat) (changes : List (Nat × Option Nat)),
    Good id s ∧
    let final := unchecked id (run id (step id s (.read [0])) (writes changes))
    final.index 0 ≠ (final.doc 0).map id :=
  ⟨_, [(0, none)], fresh_good id (fun _ => some 1) (fun _ => none), by decide⟩

end WorkerStep

def main : IO Unit := pure ()
