/- A namespace is a finite-support partial map from document IDs to versions.
   Separate maps represent parent and child. Every mutation here corresponds to
   a write in scripts/check_refinement.py. A batch has one commit boundary. -/
import Lean

namespace Reef
abbrev State := Nat → Option Nat

inductive Op where
  | put (key value : Nat)
  | newer (key version : Nat)
  | erase (key : Nat)
  | reject
  deriving Repr

def set (s : State) (k : Nat) (v : Option Nat) : State :=
  fun i => if i = k then v else s i

def advance (s : State) (k v : Nat) : State :=
  set s k (some (max ((s k).getD 0) v))

def step (s : State) : Op → Option State
  | .put k v => some (set s k (some v))
  | .newer k v => some (advance s k v)
  | .erase k => some (set s k none)
  | .reject => none

def run (s : State) : List Op → Option State
  | [] => some s
  | op :: ops => (step s op).bind (fun t => run t ops)

def commit (s : State) (ops : List Op) : State := (run s ops).getD s

theorem reject_aborts (s : State) (xs ys : List Op) :
    run s (xs ++ .reject :: ys) = none := by
  induction xs generalizing s with
  | nil => rfl
  | cons op rest ih =>
    simp only [List.cons_append, run]
    cases step s op with
    | none => rfl
    | some t => exact ih t

theorem rollback (s : State) (xs ys : List Op) :
    commit s (xs ++ .reject :: ys) = s := by
  simp [commit, reject_aborts]

theorem write_read (s : State) (k : Nat) (v : Option Nat) : set s k v k = v := by
  simp [set]

theorem other_key (s : State) (k i : Nat) (v : Option Nat) (h : i ≠ k) :
    set s k v i = s i := by
  simp [set, h]

theorem distinct_commute (s : State) (i j : Nat) (a b : Option Nat) (h : i ≠ j) :
    set (set s i a) j b = set (set s j b) i a := by
  funext k
  by_cases hk : k = i
  · subst k; simp [set, h]
  · simp [set, hk]

theorem newer_monotone (s : State) (k v : Nat) :
    (s k).getD 0 ≤ (advance s k v k).getD 0 := by
  simp [advance, set, Nat.le_max_left]

theorem newer_idempotent (s : State) (k v : Nat) :
    advance (advance s k v) k v = advance s k v := by
  funext i
  by_cases h : i = k
  · subst i; simp [advance, set, Nat.max_assoc]
  · simp [advance, set, h]

theorem newer_order_independent (s : State) (k a b : Nat) :
    advance (advance s k a) k b = advance (advance s k b) k a := by
  funext i
  by_cases h : i = k
  · subst i; simp [advance, set, Nat.max_assoc, Nat.max_comm a b]
  · simp [advance, set, h]

def touches (i : Nat) : Op → Prop
  | .put k _ | .newer k _ | .erase k => i = k
  | .reject => False

theorem frame (s t : State) (xs : List Op) (i : Nat)
    (untouched : ∀ op ∈ xs, ¬ touches i op) (success : run s xs = some t) : t i = s i := by
  induction xs generalizing s with
  | nil =>
    simp [run] at success
    rw [success]
  | cons op rest ih =>
    have head := untouched op (by simp)
    have tail : ∀ a ∈ rest, ¬ touches i a := by
      intro a ha
      exact untouched a (List.mem_cons_of_mem _ ha)
    cases op with
    | reject => simp [run, step] at success
    | put k v =>
      exact (ih (set s k (some v)) tail success).trans (other_key s k i _ head)
    | erase k =>
      exact (ih (set s k none) tail success).trans (other_key s k i _ head)
    | newer k v =>
      exact (ih (advance s k v) tail success).trans (other_key s k i _ head)

-- A reference-counted payload is live if a namespace still names it.
abbrev Owners := Nat → Option Nat
def live (refs : Owners) (p : Nat) := ∃ n, refs n = some p

theorem shared_payload_survives (refs : Owners) (writer reader p : Nat)
    (different : reader ≠ writer) (owns : refs reader = some p) (replacement : Option Nat) :
    live (set refs writer replacement) p := by
  exact ⟨reader, (other_key refs writer reader replacement different).trans owns⟩

-- Candidates use a deterministic total order (distance, ID). Count all hits
-- that precede the target, and then only the ones from its own partition.
def preceding {α : Type} (before : α → Bool) : List α → Nat
  | [] => 0
  | a :: xs => (if before a then 1 else 0) + preceding before xs

theorem shard_rank_bound {α : Type} (before sameShard : α → Bool) (xs : List α) :
    preceding (fun x => before x && sameShard x) xs ≤ preceding before xs := by
  induction xs with
  | nil => exact Nat.le_refl 0
  | cons x xs ih =>
    simp only [preceding]
    apply Nat.add_le_add _ ih
    by_cases h : before x = true <;> by_cases g : sameShard x = true <;> simp [h, g]

theorem global_hit_survives_local_cut {α : Type} (before sameShard : α → Bool)
    (xs : List α) (k : Nat) (hit : preceding before xs < k) :
    preceding (fun x => before x && sameShard x) xs < k :=
  Nat.lt_of_le_of_lt (shard_rank_bound before sameShard xs) hit

-- Executable bounded bridge. Order is part of the interchange format.
def alphabet : List Op := [.put 0 1, .put 1 2, .newer 0 2, .newer 0 1, .erase 0, .erase 1, .reject]
def traces : Nat → List (List Op)
  | 0 => [[]]
  | n+1 => alphabet.bind (fun op => (traces n).map (fun xs => op :: xs))

def render : Option Nat → String
  | none => "-"
  | some n => toString n
end Reef

open Reef

def main : IO Unit := do
  for initial in [none, some 0, some 2] do
    let s : State := fun k => if k == 0 then initial else some 1
    for ops in traces 4 do
      let out := commit s ops
      IO.println s!"{(run s ops).isSome} {render (out 0)} {render (out 1)}"
