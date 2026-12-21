import Lean

namespace Admission

def limit : Nat := 16
abbrev State := Nat → List Nat

def set (s : State) (name : Nat) (leases : List Nat) : State :=
  fun other => if other = name then leases else s other

@[simp] def total : List Nat → Nat
  | [] => 0
  | weight :: rest => total rest + weight

@[simp] def dropAt : List Nat → Nat → List Nat
  | [], _ => []
  | _ :: rest, 0 => rest
  | weight :: rest, n+1 => weight :: dropAt rest n

def active (s : State) (name : Nat) : Nat := total (s name)
def bounded (s : State) : Prop := ∀ name, active s name ≤ limit

inductive Decision where
  | admitted | busy | invalid
  deriving DecidableEq

def admit (s : State) (name weight : Nat) (pinned : Bool) : Decision × State :=
  if weight = 0 ∨ limit < weight then (.invalid, s)
  else if pinned then (.admitted, set s name (0 :: s name))
  else if active s name + weight ≤ limit then (.admitted, set s name (weight :: s name))
  else (.busy, s)

def release (s : State) (name position : Nat) : State := set s name (dropAt (s name) position)

theorem set_bound (s : State) (name : Nat) (leases : List Nat) (h : bounded s)
    (within : total leases ≤ limit) : bounded (set s name leases) := by
  intro other
  by_cases same : other = name
  · simp [active, set, same, within]
  · simpa [active, set, same] using h other

theorem admission_bound (s : State) (name weight : Nat) (pinned : Bool) (h : bounded s) :
    bounded (admit s name weight pinned).2 := by
  unfold admit
  split
  · exact h
  · split
    · apply set_bound _ _ _ h
      simpa [active] using h name
    · split
      · rename_i within
        apply set_bound _ _ _ h
        simpa [active, Nat.add_comm] using within
      · exact h

theorem dropAt_bound (leases : List Nat) (position : Nat) :
    total (dropAt leases position) ≤ total leases := by
  induction leases generalizing position with
  | nil => simp
  | cons weight rest ih =>
    cases position with
    | zero => simp [Nat.le_add_right]
    | succ n => simpa using Nat.add_le_add_right (ih n) weight

theorem release_bound (s : State) (name position : Nat) (h : bounded s) :
    bounded (release s name position) := by
  apply set_bound _ _ _ h
  exact Nat.le_trans (dropAt_bound (s name) position) (h name)

theorem arbitrary_release (before after : List Nat) (weight : Nat) :
    total (dropAt (before ++ weight :: after) before.length) + weight =
      total (before ++ weight :: after) := by
  induction before with
  | nil => simp
  | cons charged rest ih =>
    simp
    omega

theorem release_restores (s : State) (name weight : Nat) (pinned : Bool)
    (admitted : (admit s name weight pinned).1 = .admitted) :
    release (admit s name weight pinned).2 name 0 = s := by
  unfold admit at admitted ⊢
  split at admitted
  · contradiction
  · rename_i valid
    split at admitted
    · rename_i pin
      funext other
      by_cases same : other = name <;> simp [valid, pin, release, set, same]
    · rename_i pin
      split at admitted
      · rename_i within
        funext other
        by_cases same : other = name <;> simp [valid, pin, within, release, set, same]
      · contradiction

theorem admission_isolated (s : State) (name other weight : Nat) (pinned : Bool)
    (different : other ≠ name) : (admit s name weight pinned).2 other = s other := by
  unfold admit
  repeat' first | split | simp [set, different]

theorem release_isolated (s : State) (name other position : Nat) (different : other ≠ name) :
    release s name position other = s other := by
  simp [release, set, different]

inductive Op where
  | acquire (name weight : Nat) (pinned : Bool)
  | release (name position : Nat)

def render : Decision → String
  | .admitted => "ok"
  | .busy => "busy"
  | .invalid => "invalid"

def step (s : State) : Op → String × State
  | .acquire name weight pinned =>
    let (decision, next) := admit s name weight pinned
    (render decision, next)
  | .release name position => ("released", release s name position)

def alphabet : List Op :=
  [.acquire 0 1 false, .acquire 0 2 false, .acquire 0 16 false, .acquire 0 17 false,
   .acquire 0 2 true, .acquire 1 16 false, .release 0 0, .release 1 0, .release 0 1]

def traces : Nat → List (List Op)
  | 0 => [[]]
  | n+1 => alphabet.bind (fun op => (traces n).map (fun xs => op :: xs))

def observe (s : State) : List Op → List String
  | [] => []
  | op :: rest =>
    let (label, next) := step s op
    s!"{label} {active next 0} {active next 1}" :: observe next rest

end Admission

open Admission

def main : IO Unit := do
  for weight in [0, 14, 16] do
    let s : State := fun name => if name == 0 && weight != 0 then [weight] else []
    for ops in traces 3 do
      IO.println (String.intercalate ";" (observe s ops))
