/-!
The first pass of `Ranking.nearest` in `reef/vector_cache.py`. Every row has an exact distance and two
bounds of it that a fast, inexact pass computed. The first pass keeps the rows whose lower bound is
at most a limit, where the limit is no less than the upper bounds of `k` rows. Theorem
`page_is_kept` says that the `k` nearest rows, ties included, are the same among the kept rows as
among all rows. Theorem `margin_is_kept` says the same of every row within a margin of the last one,
and `one_error_bound` is the case of one error for all rows.

Distances are integers here: finitely many finite floats are integers in units of a small power of
two, and the code compares them without arithmetic. That the bounds hold is an assumption, which
`tests/test_first_pass.py` checks on many vectors.
-/

namespace FirstPass

/-- One stored vector: the bounds from the first pass and the exact distance between them. -/
structure Row where
  lower : Int
  exact : Int
  upper : Int
  below : lower ≤ exact
  above : exact ≤ upper

/-- How many rows have a property. -/
def count (property : Row → Bool) : List Row → Nat
  | [] => 0
  | row :: rows => cond (property row) 1 0 + count property rows

theorem count_le (p q : Row → Bool) (more : ∀ row, p row = true → q row = true) (rows : List Row) :
    count p rows ≤ count q rows := by
  induction rows with
  | nil => exact Nat.le_refl _
  | cons row rows ih =>
    have := more row
    simp only [count]
    cases hp : p row <;> cases hq : q row <;> simp_all <;> omega

theorem count_filter (p keep : Row → Bool) (inside : ∀ row, p row = true → keep row = true)
    (rows : List Row) : count p (rows.filter keep) = count p rows := by
  induction rows with
  | nil => rfl
  | cons row rows ih =>
    have := inside row
    cases hk : keep row
    · cases hp : p row
      · simp [List.filter, hk, count, hp, ih]
      · simp_all
    · simp [List.filter, hk, count, ih]

theorem filter_filter (p keep q : Row → Bool) (same : ∀ row, (keep row && p row) = q row)
    (rows : List Row) : (rows.filter keep).filter p = rows.filter q := by
  induction rows with
  | nil => rfl
  | cons row rows ih =>
    have := same row
    cases hk : keep row <;> cases hp : p row <;> cases hq : q row <;> simp_all [List.filter]

/-- How many rows are strictly nearer than a distance. -/
def nearer (rows : List Row) (distance : Int) : Nat :=
  count (fun row => decide (row.exact < distance)) rows

/-- The rows that belong to the `k` nearest, with every row that ties with the last of them. -/
def page (rows : List Row) (k : Nat) : List Row :=
  rows.filter (fun row => decide (nearer rows row.exact < k))

/-- The rows that the first pass keeps. -/
def kept (rows : List Row) (limit : Int) : List Row :=
  rows.filter (fun row => decide (row.lower ≤ limit))

/-- How many rows are certain to be at most at a limit. -/
def settled (rows : List Row) (limit : Int) : Nat :=
  count (fun row => decide (row.upper ≤ limit)) rows

theorem settled_rows_are_kept (rows : List Row) (limit : Int) :
    settled (kept rows limit) limit = settled rows limit := by
  unfold settled kept
  apply count_filter
  intro row small
  have := row.below
  have := row.above
  simp only [decide_eq_true_eq] at small ⊢
  omega

theorem settled_rows_are_nearer (rows : List Row) (limit distance : Int) (far : limit < distance) :
    settled rows limit ≤ nearer rows distance := by
  unfold settled nearer
  apply count_le
  intro row small
  have := row.above
  simp only [decide_eq_true_eq] at small ⊢
  omega

theorem dropped_rows_are_far (rows : List Row) (k : Nat) (limit : Int)
    (enough : k ≤ settled rows limit) (row : Row) (dropped : ¬ row.lower ≤ limit) :
    k ≤ nearer rows row.exact ∧ k ≤ nearer (kept rows limit) row.exact := by
  have := row.below
  have far : limit < row.exact := by omega
  constructor
  · exact Nat.le_trans enough (settled_rows_are_nearer rows limit _ far)
  · rw [← settled_rows_are_kept] at enough
    exact Nat.le_trans enough (settled_rows_are_nearer _ limit _ far)

theorem nearer_among_kept (rows : List Row) (k : Nat) (limit : Int)
    (enough : k ≤ settled rows limit) (distance : Int) :
    nearer (kept rows limit) distance < k ↔ nearer rows distance < k := by
  by_cases far : limit < distance
  · have all := settled_rows_are_nearer rows limit _ far
    have some := settled_rows_are_nearer (kept rows limit) limit _ far
    rw [settled_rows_are_kept] at some
    omega
  · have same : nearer (kept rows limit) distance = nearer rows distance := by
      unfold nearer kept
      apply count_filter
      intro row near
      have := row.below
      simp only [decide_eq_true_eq] at near ⊢
      omega
    rw [same]

/-- The page among the rows that the first pass keeps is the page among all rows, in their order. -/
theorem page_is_kept (rows : List Row) (k : Nat) (limit : Int) (enough : k ≤ settled rows limit) :
    page (kept rows limit) k = page rows k := by
  unfold page
  apply filter_filter
  intro row
  rw [Bool.eq_iff_iff]
  simp only [Bool.and_eq_true, decide_eq_true_eq]
  constructor
  · exact fun both => (nearer_among_kept rows k limit enough _).mp both.2
  · intro near
    refine ⟨?_, (nearer_among_kept rows k limit enough _).mpr near⟩
    apply Decidable.byContradiction
    intro dropped
    have := (dropped_rows_are_far rows k limit enough row dropped).1
    omega

/-- A row within a margin of a row on the page is kept if the limit is the margin of the settled one. -/
theorem margin_is_kept (rows : List Row) (k : Nat) (limit : Int) (margin : Int → Int)
    (rising : ∀ a b, a ≤ b → margin a ≤ margin b) (enough : k ≤ settled rows limit)
    (last row : Row) (onPage : nearer rows last.exact < k) (near : row.exact ≤ margin last.exact) :
    row.lower ≤ margin limit := by
  have reached : last.exact ≤ limit := by
    apply Decidable.byContradiction
    intro far
    have := settled_rows_are_nearer rows limit last.exact (by omega)
    omega
  have := rising _ _ reached
  have := row.below
  omega

/-- With one error for all rows: whoever is on the page is estimated within twice the error of the limit. -/
theorem one_error_bound (rows : List Row) (estimate : Row → Int) (error limit : Int) (k : Nat)
    (low : ∀ row, row.lower = estimate row - error) (high : ∀ row, row.upper = estimate row + error)
    (enough : k ≤ count (fun row => decide (estimate row ≤ limit)) rows)
    (row : Row) (onPage : nearer rows row.exact < k) : estimate row ≤ limit + 2 * error := by
  have all : k ≤ settled rows (limit + error) := by
    refine Nat.le_trans enough ?_
    unfold settled
    apply count_le
    intro other small
    have := high other
    simp only [decide_eq_true_eq] at small ⊢
    omega
  apply Decidable.byContradiction
  intro far
  have := low row
  have := (dropped_rows_are_far rows k (limit + error) all row (by omega)).1
  omega

end FirstPass
