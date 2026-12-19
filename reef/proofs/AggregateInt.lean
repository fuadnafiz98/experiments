import Lean

namespace AggregateInt

inductive Kind where
  | signed | unsigned

inductive Operator where
  | add | sub | mul | div | least | greatest
  deriving DecidableEq

inductive Outcome where
  | missing | value (n : Int) | overflow | zero
  deriving DecidableEq

def lower : Kind → Int
  | .signed => -(2^63 : Int)
  | .unsigned => 0

def upper : Kind → Int
  | .signed => 2^63 - 1
  | .unsigned => 2^64 - 1

def trunc (a b : Int) : Int :=
  let magnitude := Int.ofNat (a.natAbs / b.natAbs)
  if (a < 0) = (b < 0) then magnitude else -magnitude

def arithmetic : Operator → Int → Int → Int
  | .add, a, b => a + b
  | .sub, a, b => a - b
  | .mul, a, b => a * b
  | .div, a, b => trunc a b
  | .least, a, b => min a b
  | .greatest, a, b => max a b

def checked (kind : Kind) (value : Int) : Outcome :=
  if lower kind ≤ value ∧ value ≤ upper kind then .value value else .overflow

def evaluate (kind : Kind) (op : Operator) : Option Int → Option Int → Outcome
  | some a, some b =>
    if op = .div ∧ b = 0 then .zero else checked kind (arithmetic op a b)
  | _, _ => .missing

theorem value_agreement (kind : Kind) (op : Operator) (a b result : Int) :
    evaluate kind op (some a) (some b) = .value result ↔
      ¬ (op = .div ∧ b = 0) ∧ result = arithmetic op a b ∧
      lower kind ≤ result ∧ result ≤ upper kind := by
  simp only [evaluate, checked]
  split
  · rename_i h
    simp [h]
  · rename_i h
    split
    · rename_i range
      constructor
      · intro equal
        have same : result = arithmetic op a b := (Outcome.value.inj equal).symm
        exact ⟨h, same, same.symm ▸ range⟩
      · intro facts
        simp [facts.2.1]
    · rename_i outside
      constructor
      · intro impossible
        contradiction
      · intro facts
        exact (outside (facts.2.1 ▸ facts.2.2)).elim

theorem unsigned_never_negative (op : Operator) (a b result : Int)
    (h : evaluate .unsigned op (some a) (some b) = .value result) : 0 ≤ result :=
  ((value_agreement .unsigned op a b result).mp h).2.2.1

theorem division_truncates_magnitude (a b : Int) :
    (trunc a b).natAbs = a.natAbs / b.natAbs := by
  unfold trunc
  split <;> simp only [Int.natAbs_neg] <;> rfl

theorem division_same_sign (a b : Int) (same : (a < 0) = (b < 0)) :
    trunc a b = Int.ofNat (a.natAbs / b.natAbs) := by
  simp [trunc, same]

theorem division_opposite_sign (a b : Int) (different : (a < 0) ≠ (b < 0)) :
    trunc a b = -(Int.ofNat (a.natAbs / b.natAbs)) := by
  simp [trunc, different]

theorem division_zero (kind : Kind) (a : Int) :
    evaluate kind .div (some a) (some 0) = .zero := by
  simp [evaluate]

theorem missing_left (kind : Kind) (op : Operator) (right : Option Int) :
    evaluate kind op none right = .missing := by
  cases right <;> rfl

theorem missing_right (kind : Kind) (op : Operator) (left : Option Int) :
    evaluate kind op left none = .missing := by
  cases left <;> rfl

def render : Outcome → String
  | .missing => "null"
  | .value n => toString n
  | .overflow => "overflow"
  | .zero => "zero"

def values : Kind → List (Option Int)
  | .signed =>
    [none, some (lower .signed), some (lower .signed + 1), some (-3), some (-2), some (-1),
     some 0, some 1, some 2, some 3, some (upper .signed - 1), some (upper .signed)]
  | .unsigned =>
    [none, some 0, some 1, some 2, some 3, some (2^63), some (upper .unsigned - 1),
     some (upper .unsigned)]

end AggregateInt

open AggregateInt

def main : IO Unit := do
  for kind in [Kind.signed, Kind.unsigned] do
    for op in [Operator.add, .sub, .mul, .div, .least, .greatest] do
      for a in values kind do
        for b in values kind do
          IO.println (render (evaluate kind op a b))
