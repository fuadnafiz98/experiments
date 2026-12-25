/- The queue of reef/admission.py, QueryGate, for one namespace: a request that has to wait is
   admitted when it is first and fits. Admission.lean has the decision of a request that does not
   wait. A schedule is any order of arrivals, finished requests and waiters that give up. -/
import Lean

namespace ArrivalOrder

def limit : Nat := 16

/-- Requests are numbered in the order in which they were accepted, and carry their slots. -/
structure State where
  next : Nat
  running : List (Nat × Nat)
  waiting : List (Nat × Nat)
  /-- The requests that were given slots, and how many of those have finished. -/
  served : List Nat
  finished : Nat
  /-- The requests that stopped waiting by themselves. -/
  left : List Nat

inductive Event where
  | arrive (weight : Nat)
  | finish (position : Nat)
  | leave (position : Nat)

def total : List (Nat × Nat) → Nat
  | [] => 0
  | (_, weight) :: rest => weight + total rest

def drop : List (Nat × Nat) → Nat → List (Nat × Nat)
  | [], _ => []
  | _ :: rest, 0 => rest
  | request :: rest, n+1 => request :: drop rest n

/-- Admit from the front as long as the first request fits. -/
def pump (s : State) : List (Nat × Nat) → State
  | [] => { s with waiting := [] }
  | (i, w) :: rest =>
    if total s.running + w ≤ limit then
      pump { s with running := (i, w) :: s.running, served := i :: s.served } rest
    else { s with waiting := (i, w) :: rest }

/-- `bound` is the most requests that may wait; one more is refused. -/
def step (bound : Nat) (s : State) : Event → State
  | .arrive w =>
    if w = 0 ∨ limit < w ∨ bound ≤ s.waiting.length then s
    else pump { s with next := s.next + 1 } (s.waiting ++ [(s.next, w)])
  | .finish n =>
    if n < s.running.length then
      pump { s with running := drop s.running n, finished := s.finished + 1 } s.waiting
    else s
  | .leave n =>
    match s.waiting.get? n with
    | some (i, _) => pump { s with left := i :: s.left } (drop s.waiting n)
    | none => s

/-- Waiting requests are in the order of arrival, from number `low` on, and each could fit. -/
def Queued (next : Nat) : Nat → List (Nat × Nat) → Prop
  | low, [] => low ≤ next
  | low, (i, w) :: rest => low ≤ i ∧ 1 ≤ w ∧ w ≤ limit ∧ Queued next (i + 1) rest

def Waits (n : Nat) (waiting : List (Nat × Nat)) : Prop := ∃ w, (n, w) ∈ waiting

structure Good (s : State) : Prop where
  queued : Queued s.next s.served.length s.waiting
  busy : s.waiting ≠ [] → s.running ≠ []
  slots : total s.running ≤ limit
  holding : ∀ request ∈ s.running, 1 ≤ request.2
  counted : s.served.length = s.finished + s.running.length
  accounted : ∀ n, n < s.next → n ∈ s.served ∨ Waits n s.waiting ∨ n ∈ s.left

theorem mem_append (x : Nat × Nat) (xs ys : List (Nat × Nat)) :
    x ∈ xs ++ ys ↔ x ∈ xs ∨ x ∈ ys := by
  induction xs with
  | nil => simp
  | cons y xs ih => simp only [List.cons_append, List.mem_cons, ih, or_assoc]

theorem queued_weaken (next low lower : Nat) (xs : List (Nat × Nat)) (h : Queued next low xs)
    (le : lower ≤ low) : Queued next lower xs := by
  cases xs with
  | nil => exact Nat.le_trans le h
  | cons x xs => exact ⟨Nat.le_trans le h.1, h.2⟩

theorem queued_append (next low w : Nat) (xs : List (Nat × Nat)) (h : Queued next low xs)
    (some_slots : 1 ≤ w) (fits : w ≤ limit) : Queued (next + 1) low (xs ++ [(next, w)]) := by
  induction xs generalizing low with
  | nil => exact ⟨h, some_slots, fits, Nat.le_refl _⟩
  | cons x xs ih => exact ⟨h.1, h.2.1, h.2.2.1, ih _ h.2.2.2⟩

theorem queued_drop (next low n : Nat) (xs : List (Nat × Nat)) (h : Queued next low xs) :
    Queued next low (drop xs n) := by
  induction xs generalizing low n with
  | nil => exact h
  | cons x xs ih =>
    cases n with
    | zero => exact queued_weaken _ _ _ _ h.2.2.2 (by have := h.1; omega)
    | succ n => exact ⟨h.1, h.2.1, h.2.2.1, ih _ n h.2.2.2⟩

theorem mem_drop (x : Nat × Nat) (xs : List (Nat × Nat)) (n : Nat) (h : x ∈ drop xs n) : x ∈ xs := by
  induction xs generalizing n with
  | nil => exact h
  | cons y ys ih =>
    cases n with
    | zero => exact List.mem_cons_of_mem _ h
    | succ n =>
      cases List.mem_cons.mp h with
      | inl e => simp [e]
      | inr m => exact List.mem_cons_of_mem _ (ih n m)

theorem total_drop (xs : List (Nat × Nat)) (n : Nat) : total (drop xs n) ≤ total xs := by
  induction xs generalizing n with
  | nil => exact Nat.le_refl _
  | cons x xs ih =>
    cases n with
    | zero => simp [drop, total]; omega
    | succ n => have := ih n; simp [drop, total]; omega

theorem length_drop (xs : List (Nat × Nat)) (n : Nat) (h : n < xs.length) :
    (drop xs n).length + 1 = xs.length := by
  induction xs generalizing n with
  | nil => exact absurd h (Nat.not_lt_zero _)
  | cons x xs ih =>
    cases n with
    | zero => rfl
    | succ n => exact congrArg (· + 1) (ih n (Nat.lt_of_succ_lt_succ h))

theorem drop_beyond (xs : List (Nat × Nat)) (n : Nat) : (drop xs n).length ≤ xs.length := by
  cases Nat.lt_or_ge n xs.length with
  | inl h => have := length_drop xs n h; omega
  | inr h =>
    induction xs generalizing n with
    | nil => exact Nat.le_refl _
    | cons x xs ih =>
      cases n with
      | zero => exact Nat.le_succ _
      | succ n => exact Nat.succ_le_succ (ih n (Nat.le_of_succ_le_succ h))

/-- What `pump` needs of the state apart from the queue. -/
theorem pump_good (s : State) (xs : List (Nat × Nat))
    (queued : Queued s.next s.served.length xs) (slots : total s.running ≤ limit)
    (holding : ∀ request ∈ s.running, 1 ≤ request.2)
    (counted : s.served.length = s.finished + s.running.length)
    (accounted : ∀ n, n < s.next → n ∈ s.served ∨ Waits n xs ∨ n ∈ s.left) :
    Good (pump s xs) := by
  induction xs generalizing s with
  | nil => exact ⟨queued, by simp [pump], slots, holding, counted, accounted⟩
  | cons x xs ih =>
    cases x with
    | mk i w =>
      unfold pump
      split
      · rename_i fits
        apply ih
        · exact queued_weaken _ _ _ _ queued.2.2.2 (by
            have := queued.1; simp only [List.length_cons]; omega)
        · simp only [total]; omega
        · intro x m
          cases List.mem_cons.mp m with
          | inl e => rw [e]; exact queued.2.1
          | inr m => exact holding x m
        · simp only [List.length_cons]; omega
        · intro n h
          rcases accounted n h with a | ⟨v, a⟩ | a
          · exact Or.inl (List.mem_cons_of_mem _ a)
          · cases List.mem_cons.mp a with
            | inl e => injection e with e _; exact Or.inl (by simp [e])
            | inr m => exact Or.inr (Or.inl ⟨v, m⟩)
          · exact Or.inr (Or.inr a)
      · rename_i full
        refine ⟨queued, ?_, slots, holding, counted, accounted⟩
        intro _ idle
        have idle : s.running = [] := idle
        have := queued.2.2.1
        rw [idle] at full
        simp only [total] at full
        omega

theorem waits_drop (xs : List (Nat × Nat)) (n i w m : Nat) (at_n : xs.get? n = some (i, w))
    (h : Waits m xs) : Waits m (drop xs n) ∨ m = i := by
  induction xs generalizing n with
  | nil => simp at at_n
  | cons x xs ih =>
    cases h with
    | intro v h =>
      cases n with
      | zero =>
        simp at at_n
        cases List.mem_cons.mp h with
        | inl e => rw [at_n] at e; injection e with e _; exact Or.inr e
        | inr r => exact Or.inl ⟨v, r⟩
      | succ n =>
        simp at at_n
        cases List.mem_cons.mp h with
        | inl e => exact Or.inl ⟨v, by simp [drop, e]⟩
        | inr r =>
          rcases ih n at_n ⟨v, r⟩ with ⟨u, d⟩ | e
          · exact Or.inl ⟨u, by simp [drop, d]⟩
          · exact Or.inr e

theorem step_good (bound : Nat) (s : State) (event : Event) (good : Good s) :
    Good (step bound s event) := by
  cases event with
  | arrive w =>
    simp only [step]
    split
    · exact good
    · rename_i valid
      apply pump_good
      · exact queued_append _ _ w _ good.queued (by omega) (by omega)
      · exact good.slots
      · exact good.holding
      · exact good.counted
      · intro n h
        cases Nat.lt_or_eq_of_le (Nat.le_of_lt_succ h) with
        | inl old =>
          rcases good.accounted n old with a | ⟨v, a⟩ | a
          · exact Or.inl a
          · exact Or.inr (Or.inl ⟨v, (mem_append _ _ _).mpr (Or.inl a)⟩)
          · exact Or.inr (Or.inr a)
        | inr e => exact Or.inr (Or.inl ⟨w, (mem_append _ _ _).mpr (Or.inr (by simp [e]))⟩)
  | finish n =>
    simp only [step]
    split
    · rename_i runs
      have gone := length_drop s.running n runs
      apply pump_good
      · exact good.queued
      · exact Nat.le_trans (total_drop _ _) good.slots
      · exact fun x m => good.holding x (mem_drop x _ n m)
      · have := good.counted; simp only; omega
      · exact good.accounted
    · exact good
  | leave n =>
    simp only [step]
    split
    · rename_i i w at_n
      apply pump_good
      · exact queued_drop _ _ n _ good.queued
      · exact good.slots
      · exact good.holding
      · exact good.counted
      · intro m h
        rcases good.accounted m h with a | a | a
        · exact Or.inl a
        · rcases waits_drop _ n i w m at_n a with d | e
          · exact Or.inr (Or.inl d)
          · exact Or.inr (Or.inr (by simp [e]))
        · exact Or.inr (Or.inr (List.mem_cons_of_mem _ a))
    · exact good

def empty : State := ⟨0, [], [], [], 0, []⟩

theorem empty_good : Good empty :=
  ⟨Nat.le_refl 0, fun h => absurd rfl h, Nat.zero_le _, by simp [empty], rfl,
    fun _ h => absurd h (Nat.not_lt_zero _)⟩

def run (bound : Nat) (s : State) (events : List Event) : State := events.foldl (step bound) s

theorem run_good (bound : Nat) (s : State) (events : List Event) (good : Good s) :
    Good (run bound s events) := by
  induction events generalizing s with
  | nil => exact good
  | cons event _ ih => exact ih _ (step_good bound s event good)

/-- No deadlock: while a request waits, another runs, and its end is a step forward. -/
theorem waiting_progresses (s : State) (good : Good s) (waits : s.waiting ≠ []) :
    0 < s.running.length := by
  cases h : s.running with
  | nil => exact absurd h (good.busy waits)
  | cons x xs => exact Nat.zero_lt_succ _

/- How long a request can wait, counted in requests that finish. -/

def ahead (n : Nat) : List (Nat × Nat) → Nat
  | [] => 0
  | (i, _) :: rest => (if i < n then 1 else 0) + ahead n rest

/-- The requests that have finished, run, or wait before request `n`. -/
def measure (n : Nat) (s : State) : Nat := s.finished + s.running.length + ahead n s.waiting

theorem ahead_length (n : Nat) (xs : List (Nat × Nat)) : ahead n xs ≤ xs.length := by
  induction xs with
  | nil => exact Nat.le_refl _
  | cons x xs ih => simp only [ahead, List.length_cons]; split <;> omega

theorem ahead_drop (n k : Nat) (xs : List (Nat × Nat)) : ahead n (drop xs k) ≤ ahead n xs := by
  induction xs generalizing k with
  | nil => exact Nat.le_refl _
  | cons x xs ih =>
    cases k with
    | zero => simp only [drop, ahead]; omega
    | succ k => have := ih k; simp only [drop, ahead]; omega

theorem ahead_append (n i w : Nat) (xs : List (Nat × Nat)) (later : n ≤ i) :
    ahead n (xs ++ [(i, w)]) = ahead n xs := by
  induction xs with
  | nil => simp only [List.nil_append, ahead]; split <;> omega
  | cons x xs ih => rw [List.cons_append]; simp only [ahead, ih]

theorem queued_least (next low n : Nat) (xs : List (Nat × Nat)) (h : Queued next low xs)
    (waits : Waits n xs) : low ≤ n := by
  induction xs generalizing low with
  | nil => cases waits with | intro _ m => exact absurd m (List.not_mem_nil _)
  | cons x xs ih =>
    cases waits with
    | intro w m =>
      cases List.mem_cons.mp m with
      | inl e => have := h.1; rw [← e] at this; exact this
      | inr m => have := ih _ h.2.2.2 ⟨w, m⟩; have := h.1; omega

theorem pump_measure (n next low : Nat) (s : State) (xs : List (Nat × Nat))
    (queued : Queued next low xs) (waits : Waits n (pump s xs).waiting) :
    Waits n xs ∧ measure n (pump s xs) = s.finished + s.running.length + ahead n xs := by
  induction xs generalizing s low with
  | nil => exact ⟨waits, rfl⟩
  | cons x xs ih =>
    unfold pump at waits ⊢
    split
    · rename_i fits
      simp only [fits, if_true] at waits
      have h := ih _ _ queued.2.2.2 waits
      have behind := queued_least _ _ n xs queued.2.2.2 h.1
      constructor
      · cases h.1 with | intro w m => exact ⟨w, List.mem_cons_of_mem _ m⟩
      · rw [h.2]
        have first : x.1 < n := behind
        simp only [ahead, first, if_true, List.length_cons]
        omega
    · rename_i full
      simp only [full, if_false] at waits
      exact ⟨waits, rfl⟩

theorem step_measure (bound n : Nat) (s : State) (event : Event) (good : Good s) (old : n < s.next)
    (waits : Waits n (step bound s event).waiting) :
    Waits n s.waiting ∧ measure n (step bound s event) ≤ measure n s := by
  cases event with
  | arrive w =>
    simp only [step] at waits ⊢
    split
    · rename_i refused
      simp only [refused, if_true] at waits
      exact ⟨waits, Nat.le_refl _⟩
    · rename_i valid
      simp only [valid, if_false] at waits
      have h := pump_measure n _ _ _ _
        (queued_append _ _ w _ good.queued (by omega) (by omega)) waits
      constructor
      · cases h.1 with
        | intro v m =>
          cases (mem_append _ _ _).mp m with
          | inl m => exact ⟨v, m⟩
          | inr m => simp at m; omega
      · rw [h.2, ahead_append _ _ _ _ (Nat.le_of_lt old)]
        exact Nat.le_refl _
  | finish k =>
    simp only [step] at waits ⊢
    split
    · rename_i runs
      simp only [runs, if_true] at waits
      have h := pump_measure n _ _ _ _ good.queued waits
      have gone := length_drop s.running k runs
      refine ⟨h.1, ?_⟩
      rw [h.2]
      simp only [measure]
      omega
    · rename_i idle
      simp only [idle, if_false] at waits
      exact ⟨waits, Nat.le_refl _⟩
  | leave k =>
    simp only [step] at waits ⊢
    cases at_k : s.waiting.get? k with
    | none =>
      simp only [at_k] at waits
      exact ⟨waits, Nat.le_refl _⟩
    | some x =>
      simp only [at_k] at waits
      have h := pump_measure n _ _ _ _ (queued_drop _ _ k _ good.queued) waits
      constructor
      · cases h.1 with | intro v m => exact ⟨v, mem_drop _ _ _ m⟩
      · have := ahead_drop n k s.waiting
        simp only
        rw [h.2]
        simp only [measure]
        omega

theorem pump_next (s : State) (xs : List (Nat × Nat)) :
    (pump s xs).next = s.next ∧ (pump s xs).finished = s.finished := by
  induction xs generalizing s with
  | nil => exact ⟨rfl, rfl⟩
  | cons x xs ih =>
    unfold pump
    split
    · exact ih _
    · exact ⟨rfl, rfl⟩

theorem next_grows (bound : Nat) (s : State) (event : Event) : s.next ≤ (step bound s event).next := by
  cases event <;> simp only [step] <;> split <;> simp [(pump_next _ _).1, Nat.le_succ]

theorem run_measure (bound n : Nat) (s : State) (events : List Event) (good : Good s)
    (old : n < s.next) (waits : Waits n (run bound s events).waiting) :
    Waits n s.waiting ∧ measure n (run bound s events) ≤ measure n s := by
  induction events generalizing s with
  | nil => exact ⟨waits, Nat.le_refl _⟩
  | cons event _ ih =>
    have later := ih (step bound s event) (step_good bound s event good)
      (Nat.lt_of_lt_of_le old (next_grows bound s event)) waits
    have now := step_measure bound n s event good old later.1
    exact ⟨now.1, Nat.le_trans later.2 now.2⟩

theorem length_total (xs : List (Nat × Nat)) (h : ∀ x ∈ xs, 1 ≤ x.2) : xs.length ≤ total xs := by
  induction xs with
  | nil => exact Nat.le_refl _
  | cons x xs ih =>
    have := h x (List.mem_cons_self _ _)
    have := ih (fun y m => h y (List.mem_cons_of_mem _ m))
    simp only [List.length_cons, total]
    omega

theorem run_accepts (bound : Nat) (s : State) (events : List Event) :
    s.next ≤ (run bound s events).next := by
  induction events generalizing s with
  | nil => exact Nat.le_refl _
  | cons event _ ih => exact Nat.le_trans (next_grows bound s event) (ih _)

/-- After as many finished requests as there are slots and places in the queue, an accepted request
    has its slots or has given up by itself, whatever arrived later and however little it needs. -/
theorem served_within (bound n : Nat) (s : State) (events : List Event) (good : Good s)
    (room : s.waiting.length ≤ bound) (accepted : n < s.next)
    (service : s.finished + limit + bound ≤ (run bound s events).finished) :
    n ∈ (run bound s events).served ∨ n ∈ (run bound s events).left := by
  have after := run_good bound s events good
  rcases after.accounted n (Nat.lt_of_lt_of_le accepted (run_accepts bound s events)) with a | w | a
  · exact Or.inl a
  · exfalso
    have m := (run_measure bound n s events good accepted w).2
    have running := waiting_progresses _ after (by
      intro e; rw [e] at w; cases w with | intro _ h => exact absurd h (List.not_mem_nil _))
    have := ahead_length n s.waiting
    have := length_total _ good.holding
    have := good.slots
    simp only [measure] at m
    omega
  · exact Or.inr a

theorem pump_length (s : State) (xs : List (Nat × Nat)) : (pump s xs).waiting.length ≤ xs.length := by
  induction xs generalizing s with
  | nil => exact Nat.le_refl _
  | cons x xs ih =>
    unfold pump
    split
    · exact Nat.le_succ_of_le (ih _)
    · exact Nat.le_refl _

theorem queue_bounded (bound : Nat) (s : State) (event : Event) (room : s.waiting.length ≤ bound) :
    (step bound s event).waiting.length ≤ bound := by
  cases event with
  | arrive w =>
    simp only [step]
    split
    · exact room
    · refine Nat.le_trans (pump_length _ _) ?_
      simp only [List.length_append, List.length_cons, List.length_nil]
      omega
  | finish n =>
    simp only [step]
    split
    · exact Nat.le_trans (pump_length _ _) room
    · exact room
  | leave n =>
    simp only [step]
    split
    · refine Nat.le_trans (pump_length _ _) (Nat.le_trans ?_ room)
      exact drop_beyond _ _
    · exact room

/- The same for schedules without an end. -/

def after (bound : Nat) (schedule : Nat → Event) : Nat → State
  | 0 => empty
  | t+1 => step bound (after bound schedule t) (schedule t)

/-- Service is finite: whenever requests run, one of them finishes at some later time. -/
def FiniteService (bound : Nat) (schedule : Nat → Event) : Prop :=
  ∀ t, (after bound schedule t).running ≠ [] →
    ∃ u, t ≤ u ∧ (after bound schedule t).finished < (after bound schedule u).finished

theorem after_good (bound : Nat) (schedule : Nat → Event) (t : Nat) :
    Good (after bound schedule t) := by
  induction t with
  | zero => exact empty_good
  | succ t ih => exact step_good bound _ _ ih

theorem after_accepts (bound : Nat) (schedule : Nat → Event) (t d : Nat) :
    (after bound schedule t).next ≤ (after bound schedule (t + d)).next := by
  induction d with
  | zero => exact Nat.le_refl _
  | succ d ih => exact Nat.le_trans ih (next_grows bound _ _)

theorem never_starves (bound : Nat) (schedule : Nat → Event) (finite : FiniteService bound schedule)
    (t n : Nat) (accepted : n < (after bound schedule t).next) :
    ∃ u, t ≤ u ∧ (n ∈ (after bound schedule u).served ∨ n ∈ (after bound schedule u).left) := by
  have reach : ∀ m, ∃ u, t ≤ u ∧
      (m ≤ (after bound schedule u).finished ∨ ¬ Waits n (after bound schedule u).waiting) := by
    intro m
    induction m with
    | zero => exact ⟨t, Nat.le_refl _, Or.inl (Nat.zero_le _)⟩
    | succ m ih =>
      rcases ih with ⟨u, le, h | h⟩
      · cases Classical.em (Waits n (after bound schedule u).waiting) with
        | inr h => exact ⟨u, le, Or.inr h⟩
        | inl w =>
          have busy := (after_good bound schedule u).busy (by
            intro e; rw [e] at w; cases w with | intro _ h => exact absurd h (List.not_mem_nil _))
          rcases finite u busy with ⟨v, lv, more⟩
          exact ⟨v, Nat.le_trans le lv, Or.inl (by omega)⟩
      · exact ⟨u, le, Or.inr h⟩
  rcases reach n with ⟨u, le, h⟩
  have good := after_good bound schedule u
  refine ⟨u, le, ?_⟩
  have still : n < (after bound schedule u).next := by
    have := after_accepts bound schedule t (u - t)
    rw [Nat.add_sub_cancel' le] at this
    omega
  rcases good.accounted n still with a | w | a
  · exact Or.inl a
  · exfalso
    cases h with
    | inr h => exact h w
    | inl h =>
      have := queued_least _ _ n _ good.queued w
      have := waiting_progresses _ good (by
        intro e; rw [e] at w; cases w with | intro _ h => exact absurd h (List.not_mem_nil _))
      have := good.counted
      omega
  · exact Or.inr a

end ArrivalOrder

def main : IO Unit := pure ()
