/- Why an index path returns what the scan returns. Documents are a list in key order; a filter is a
   Boolean function of a document. scripts/check_refinement.py runs `main` against reef/predicate.py,
   reef/attributes.py and reef/source.py. -/
import Lean

namespace ReadPaths
variable {α : Type}

/- Candidate supersets. -/

theorem superset_filter (docs : List α) (candidate f : α → Bool)
    (superset : ∀ d ∈ docs, f d = true → candidate d = true) :
    (docs.filter candidate).filter f = docs.filter f := by
  induction docs with
  | nil => rfl
  | cons d rest ih =>
    have tail := ih (fun x hx => superset x (List.mem_cons_of_mem _ hx))
    have head := superset d (List.mem_cons_self _ _)
    cases hf : f d <;> cases hc : candidate d <;> simp_all [List.filter]

def insert (le : α → α → Bool) (x : α) : List α → List α
  | [] => [x]
  | y :: ys => if le x y then x :: y :: ys else y :: insert le x ys

def sort (le : α → α → Bool) : List α → List α
  | [] => []
  | x :: xs => insert le x (sort le xs)

def Ascending (le : α → α → Bool) : List α → Prop
  | [] => True
  | x :: xs => (∀ y ∈ xs, le x y = true) ∧ Ascending le xs

def Distinct : List α → Prop
  | [] => True
  | x :: xs => x ∉ xs ∧ Distinct xs

/-- A total order, in which only equal documents of `docs` tie. -/
structure Order (le : α → α → Bool) (docs : List α) : Prop where
  total : ∀ a b, le a b = true ∨ le b a = true
  trans : ∀ a b c, le a b = true → le b c = true → le a c = true
  antisymm : ∀ a ∈ docs, ∀ b ∈ docs, le a b = true → le b a = true → a = b

theorem mem_insert (le : α → α → Bool) (x z : α) (xs : List α) :
    z ∈ insert le x xs ↔ z = x ∨ z ∈ xs := by
  induction xs with
  | nil => simp [insert]
  | cons y ys ih =>
    unfold insert
    split
    · simp
    · simp only [List.mem_cons, ih]
      constructor
      · rintro (h | h | h) <;> simp [h]
      · rintro (h | h | h) <;> simp [h]

theorem mem_sort (le : α → α → Bool) (z : α) (xs : List α) : z ∈ sort le xs ↔ z ∈ xs := by
  induction xs with
  | nil => simp [sort]
  | cons x xs ih => simp [sort, mem_insert, ih]

theorem insert_ascending (le : α → α → Bool) (total : ∀ a b, le a b = true ∨ le b a = true)
    (trans : ∀ a b c, le a b = true → le b c = true → le a c = true) (x : α) (xs : List α)
    (h : Ascending le xs) : Ascending le (insert le x xs) := by
  induction xs with
  | nil => simp [insert, Ascending]
  | cons y ys ih =>
    unfold insert
    split
    · rename_i first
      refine ⟨?_, h⟩
      intro z hz
      cases List.mem_cons.mp hz with
      | inl e => rw [e]; exact first
      | inr m => exact trans x y z first (h.1 z m)
    · rename_i later
      refine ⟨?_, ih h.2⟩
      intro z hz
      cases (mem_insert le x z ys).mp hz with
      | inl e =>
        rw [e]
        cases total x y with
        | inl l => exact absurd l later
        | inr r => exact r
      | inr m => exact h.1 z m

theorem sort_ascending (le : α → α → Bool) (docs : List α) (order : Order le docs) (xs : List α) :
    Ascending le (sort le xs) := by
  induction xs with
  | nil => trivial
  | cons x xs ih => exact insert_ascending le order.total order.trans x _ ih

theorem insert_distinct (le : α → α → Bool) (x : α) (xs : List α) (new : x ∉ xs)
    (h : Distinct xs) : Distinct (insert le x xs) := by
  induction xs with
  | nil => simp [insert, Distinct]
  | cons y ys ih =>
    unfold insert
    split
    · exact ⟨new, h⟩
    · refine ⟨?_, ih (fun m => new (List.mem_cons_of_mem _ m)) h.2⟩
      intro m
      cases (mem_insert le x y ys).mp m with
      | inl e => exact new (by simp [e])
      | inr m => exact h.1 m

theorem sort_distinct (le : α → α → Bool) (xs : List α) (h : Distinct xs) :
    Distinct (sort le xs) := by
  induction xs with
  | nil => trivial
  | cons x xs ih =>
    exact insert_distinct le x _ (fun m => h.1 ((mem_sort le x xs).mp m)) (ih h.2)

theorem filter_distinct (f : α → Bool) (xs : List α) (h : Distinct xs) :
    Distinct (xs.filter f) := by
  induction xs with
  | nil => trivial
  | cons x xs ih =>
    cases hf : f x <;> simp only [List.filter, hf]
    · exact ih h.2
    · exact ⟨fun m => h.1 (List.mem_filter.mp m).1, ih h.2⟩

theorem filter_ascending (le : α → α → Bool) (f : α → Bool) (xs : List α)
    (h : Ascending le xs) : Ascending le (xs.filter f) := by
  induction xs with
  | nil => trivial
  | cons x xs ih =>
    cases hf : f x <;> simp only [List.filter, hf]
    · exact ih h.2
    · exact ⟨fun y m => h.1 y (List.mem_filter.mp m).1, ih h.2⟩

/-- An order without ties leaves one way to sort a set of documents. -/
theorem ascending_unique (le : α → α → Bool) (xs ys : List α)
    (antisymm : ∀ a ∈ xs, ∀ b ∈ xs, le a b = true → le b a = true → a = b)
    (ax : Ascending le xs) (ay : Ascending le ys) (dx : Distinct xs) (dy : Distinct ys)
    (same : ∀ z, z ∈ xs ↔ z ∈ ys) : xs = ys := by
  induction xs generalizing ys with
  | nil =>
    cases ys with
    | nil => rfl
    | cons y ys => exact absurd ((same y).mpr (List.mem_cons_self _ _)) (List.not_mem_nil _)
  | cons x xs ih =>
    cases ys with
    | nil => exact absurd ((same x).mp (List.mem_cons_self _ _)) (List.not_mem_nil _)
    | cons y ys =>
      have hx := (same x).mp (List.mem_cons_self _ _)
      have hy := (same y).mpr (List.mem_cons_self _ _)
      have e : x = y := by
        cases List.mem_cons.mp hx with
        | inl e => exact e
        | inr mx =>
          cases List.mem_cons.mp hy with
          | inl e => exact e.symm
          | inr my =>
            exact antisymm x (List.mem_cons_self _ _) y hy (ax.1 y my) (ay.1 x mx)
      subst e
      congr 1
      apply ih ys (fun a ha b hb => antisymm a (List.mem_cons_of_mem _ ha) b (List.mem_cons_of_mem _ hb))
        ax.2 ay.2 dx.2 dy.2
      intro z
      constructor
      · intro m
        cases List.mem_cons.mp ((same z).mp (List.mem_cons_of_mem _ m)) with
        | inl e => exact absurd (e ▸ m) dx.1
        | inr m => exact m
      · intro m
        cases List.mem_cons.mp ((same z).mpr (List.mem_cons_of_mem _ m)) with
        | inl e => exact absurd (e ▸ m) dy.1
        | inr m => exact m

def page (le : α → α → Bool) (k : Nat) (rows : List α) : List α := (sort le rows).take k

/-- The candidates may come in any order and hold any other documents. -/
theorem candidates_page (le : α → α → Bool) (docs candidates : List α) (f : α → Bool) (k : Nat)
    (order : Order le docs) (dd : Distinct docs) (dc : Distinct candidates)
    (stored : ∀ c ∈ candidates, c ∈ docs)
    (superset : ∀ d ∈ docs, f d = true → d ∈ candidates) :
    page le k (candidates.filter f) = page le k (docs.filter f) := by
  unfold page
  congr 1
  apply ascending_unique le
  · intro a ha b hb
    have inside : ∀ z ∈ sort le (candidates.filter f), z ∈ docs := fun z hz =>
      stored z (List.mem_filter.mp ((mem_sort le z _).mp hz)).1
    exact order.antisymm a (inside a ha) b (inside b hb)
  · exact sort_ascending le docs order _
  · exact sort_ascending le docs order _
  · exact sort_distinct le _ (filter_distinct f _ dc)
  · exact sort_distinct le _ (filter_distinct f _ dd)
  · intro z
    simp only [mem_sort, List.mem_filter]
    exact ⟨fun h => ⟨stored z h.1, h.2⟩, fun h => ⟨superset z h.1 h.2, h.2⟩⟩

theorem take_filter (p : α → Bool) (xs : List α) (k : Nat)
    (leading : ∀ x ∈ xs.take k, p x = true) : (xs.filter p).take k = xs.take k := by
  induction xs generalizing k with
  | nil => rfl
  | cons x xs ih =>
    cases k with
    | zero => simp
    | succ k =>
      have head : p x = true := leading x (by simp)
      have tail := ih k (fun y m => leading y (by simp [m]))
      simp [List.filter, head, tail]

/-- A path may even drop matches, as long as it keeps those on the page. -/
theorem leading_page [DecidableEq α] (le : α → α → Bool) (matching found : List α) (k : Nat)
    (order : Order le matching) (dm : Distinct matching) (df : Distinct found)
    (stored : ∀ c ∈ found, c ∈ matching) (leading : ∀ d ∈ page le k matching, d ∈ found) :
    page le k found = page le k matching := by
  have e : sort le found = (sort le matching).filter (fun x => decide (x ∈ found)) := by
    apply ascending_unique le
    · intro a ha b hb
      exact order.antisymm a (stored a ((mem_sort le a _).mp ha)) b (stored b ((mem_sort le b _).mp hb))
    · exact sort_ascending le matching order _
    · exact filter_ascending le _ _ (sort_ascending le matching order _)
    · exact sort_distinct le _ df
    · exact filter_distinct _ _ (sort_distinct le _ dm)
    · intro z
      simp only [mem_sort, List.mem_filter, decide_eq_true_eq]
      exact ⟨fun h => ⟨stored z h, h⟩, fun h => h.2⟩
  unfold page at leading ⊢
  rw [e]
  exact take_filter _ _ _ (fun x m => by simpa using leading x m)

/-- Reef's order: the smallest score first, and equal scores by ascending ID. -/
def before (score : α → Int) (id : α → Nat) (a b : α) : Bool :=
  decide (score a < score b ∨ score a = score b ∧ id a ≤ id b)

theorem before_order (score : α → Int) (id : α → Nat) (docs : List α)
    (unique : ∀ a ∈ docs, ∀ b ∈ docs, id a = id b → a = b) : Order (before score id) docs where
  total a b := by simp only [before, decide_eq_true_eq]; omega
  trans a b c := by simp only [before, decide_eq_true_eq]; omega
  antisymm a ha b hb := by
    simp only [before, decide_eq_true_eq]
    intro x y
    exact unique a ha b hb (by omega)

/- What the index answers of a filter, and what is left to the engine. -/

theorem and_residual (docs : List α) (key : α → Nat) (keys : List Nat) (g h : α → Bool)
    (exact : ∀ d ∈ docs, keys.contains (key d) = g d) :
    (docs.filter (fun d => keys.contains (key d))).filter h = docs.filter (fun d => g d && h d) := by
  induction docs with
  | nil => rfl
  | cons d rest ih =>
    have tail := ih (fun x hx => exact x (List.mem_cons_of_mem _ hx))
    have head := exact d (List.mem_cons_self _ _)
    cases hg : g d <;> cases hh : h d <;> simp_all [List.filter]

theorem contains_append (xs ys : List Nat) (k : Nat) :
    (xs ++ ys).contains k = (xs.contains k || ys.contains k) := by
  induction xs with
  | nil => simp [List.contains, List.elem]
  | cons x xs ih =>
    simp only [List.contains] at ih ⊢
    simp only [List.cons_append, List.elem]
    split <;> simp [ih]

theorem or_union (docs : List α) (key : α → Nat) (left right : List Nat) (g h : α → Bool)
    (exactLeft : ∀ d ∈ docs, left.contains (key d) = g d)
    (exactRight : ∀ d ∈ docs, right.contains (key d) = h d) :
    docs.filter (fun d => (left ++ right).contains (key d)) = docs.filter (fun d => g d || h d) := by
  induction docs with
  | nil => rfl
  | cons d rest ih =>
    have tail := ih (fun x hx => exactLeft x (List.mem_cons_of_mem _ hx))
      (fun x hx => exactRight x (List.mem_cons_of_mem _ hx))
    have hl := exactLeft d (List.mem_cons_self _ _)
    have hr := exactRight d (List.mem_cons_self _ _)
    have both : (left ++ right).contains (key d) = (g d || h d) := by
      rw [contains_append, hl, hr]
    simp only [List.filter, both, tail]

inductive Filter (L : Type) where
  | leaf (l : L)
  | both (f g : Filter L)
  | either (f g : Filter L)
  | neg (f : Filter L)

/-- What the index knows about a condition: its matches, more documents than those, or nothing. -/
inductive Cover (α : Type) where
  | exact
  | wider (test : α → Bool)
  | unknown

variable {L : Type}

def holds (eval : L → α → Bool) : Filter L → α → Bool
  | .leaf l, d => eval l d
  | .both f g, d => holds eval f d && holds eval g d
  | .either f g, d => holds eval f d || holds eval g d
  | .neg f, d => !holds eval f d

def Sound (eval : L → α → Bool) (cover : L → Cover α) : Prop :=
  ∀ l test, cover l = .wider test → ∀ d, eval l d = true → test d = true

def meet : Option (α → Bool) → Option (α → Bool) → Option (α → Bool)
  | some f, some g => some (fun d => f d && g d)
  | some f, none => some f
  | none, g => g

/-- attributes._Planner.keys: a condition it cannot answer is left out of an And and spoils an Or. -/
def candidates (eval : L → α → Bool) (cover : L → Cover α) : Filter L → Option (α → Bool)
  | .leaf l => match cover l with
    | .exact => some (eval l)
    | .wider test => some test
    | .unknown => none
  | .both f g => meet (candidates eval cover f) (candidates eval cover g)
  | .either f g => match candidates eval cover f, candidates eval cover g with
    | some a, some b => some (fun d => a d || b d)
    | _, _ => none
  | .neg _ => none

theorem candidates_superset (eval : L → α → Bool) (cover : L → Cover α) (sound : Sound eval cover)
    (f : Filter L) (keys : α → Bool) (planned : candidates eval cover f = some keys) (d : α)
    (hit : holds eval f d = true) : keys d = true := by
  induction f generalizing keys with
  | leaf l =>
    simp only [candidates] at planned
    split at planned
    · injection planned with e; rw [← e]; exact hit
    · rename_i test c
      injection planned with e; rw [← e]; exact sound l test c d hit
    · contradiction
  | both f g hf hg =>
    simp only [holds, Bool.and_eq_true] at hit
    simp only [candidates] at planned
    cases cf : candidates eval cover f with
    | none =>
      rw [cf] at planned
      exact hg keys planned hit.2
    | some a =>
      have ha := hf a cf hit.1
      cases cg : candidates eval cover g with
      | none =>
        rw [cf, cg] at planned
        injection planned with e; rw [← e]; exact ha
      | some b =>
        rw [cf, cg] at planned
        injection planned with e; rw [← e]; simp [ha, hg b cg hit.2]
  | either f g hf hg =>
    simp only [holds, Bool.or_eq_true] at hit
    simp only [candidates] at planned
    split at planned
    · rename_i a b cf cg
      injection planned with e
      rw [← e]
      cases hit with
      | inl h => simp [hf a cf h]
      | inr h => simp [hg b cg h]
    · contradiction
  | neg f _ => simp [candidates] at planned

/-- predicate._Compiler.condition: a test for precisely the filter, or none. -/
def precise (eval : L → α → Bool) (cover : L → Cover α) : Filter L → Option (α → Bool)
  | .leaf l => match cover l with
    | .exact => some (eval l)
    | _ => none
  | .both f g => match precise eval cover f, precise eval cover g with
    | some a, some b => some (fun d => a d && b d)
    | _, _ => none
  | .either f g => match precise eval cover f, precise eval cover g with
    | some a, some b => some (fun d => a d || b d)
    | _, _ => none
  | .neg f => match precise eval cover f with
    | some a => some (fun d => !a d)
    | none => none

theorem precise_exact (eval : L → α → Bool) (cover : L → Cover α) (f : Filter L) (keys : α → Bool)
    (planned : precise eval cover f = some keys) (d : α) : keys d = holds eval f d := by
  induction f generalizing keys with
  | leaf l =>
    simp only [precise] at planned
    split at planned
    · injection planned with e; rw [← e]; rfl
    · contradiction
  | both f g hf hg =>
    simp only [precise] at planned
    split at planned
    · rename_i a b cf cg
      injection planned with e; rw [← e]; simp only [holds, hf a cf, hg b cg]
    · contradiction
  | either f g hf hg =>
    simp only [precise] at planned
    split at planned
    · rename_i a b cf cg
      injection planned with e; rw [← e]; simp only [holds, hf a cf, hg b cg]
    · contradiction
  | neg f hf =>
    simp only [precise] at planned
    split at planned
    · rename_i a cf
      injection planned with e; rw [← e]; simp only [holds, hf a cf]
    · contradiction

/-- predicate._Compiler.conjunction: (test over the index, conditions the engine still applies). -/
def split (eval : L → α → Bool) (cover : L → Cover α) : Filter L → Option (α → Bool) × List (Filter L)
  | .both f g =>
    let (a, r) := split eval cover f
    let (b, s) := split eval cover g
    (meet a b, r ++ s)
  | .leaf l => match cover l with
    | .exact => (some (eval l), [])
    | .wider test => (some test, [.leaf l])
    | .unknown => (none, [.leaf l])
  | f => match precise eval cover f with
    | some keys => (some keys, [])
    | none => (none, [f])

/-- Without a test, every document is read. -/
def tested : Option (α → Bool) → α → Bool
  | some keys, d => keys d
  | none, _ => true

theorem meet_tested (a b : Option (α → Bool)) (d : α) :
    tested (meet a b) d = (tested a d && tested b d) := by
  cases a <;> cases b <;> simp [meet, tested]

theorem all_append (test : α → Bool) (xs ys : List α) :
    (xs ++ ys).all test = (xs.all test && ys.all test) := by
  induction xs with
  | nil => simp
  | cons x xs ih =>
    simp only [List.all] at ih
    simp [List.all, ih, Bool.and_assoc]

theorem split_exact (eval : L → α → Bool) (cover : L → Cover α) (sound : Sound eval cover)
    (f : Filter L) (d : α) :
    (tested (split eval cover f).1 d && (split eval cover f).2.all (fun r => holds eval r d))
      = holds eval f d := by
  induction f with
  | leaf l =>
    simp only [split]
    split
    · simp [tested, holds]
    · rename_i test c
      have h := sound l test c d
      cases e : eval l d <;> simp_all [tested, holds]
    · simp [tested, holds]
  | both f g hf hg =>
    simp only [split, meet_tested, all_append, holds]
    rw [← hf, ← hg]
    cases tested (split eval cover f).1 d <;> cases tested (split eval cover g).1 d <;> simp
  | either f g _ _ =>
    simp only [split]
    split
    · rename_i keys planned
      simp [tested, precise_exact eval cover _ keys planned d]
    · simp [tested]
  | neg f _ =>
    simp only [split]
    split
    · rename_i keys planned
      simp [tested, precise_exact eval cover _ keys planned d]
    · simp [tested]

theorem split_scan (eval : L → α → Bool) (cover : L → Cover α) (sound : Sound eval cover)
    (f : Filter L) (docs : List α) :
    (docs.filter (tested (split eval cover f).1)).filter
        (fun d => (split eval cover f).2.all (fun r => holds eval r d))
      = docs.filter (holds eval f) := by
  induction docs with
  | nil => rfl
  | cons d rest ih =>
    have h := split_exact eval cover sound f d
    cases t : tested (split eval cover f).1 d <;>
      cases u : (split eval cover f).2.all (fun r => holds eval r d) <;>
      rw [t, u] at h <;> simp only [List.filter, t, u, ← h] <;> simp [ih]

/- A limit per group. -/

def occurrences (g : Nat) : List Nat → Nat
  | [] => 0
  | x :: xs => (if x = g then 1 else 0) + occurrences g xs

/-- At most `p` rows of each group; `seen` has the group of every row kept before. -/
def grouped (group : α → Nat) (p : Nat) (seen : List Nat) : List α → List α
  | [] => []
  | x :: xs =>
    if occurrences (group x) seen < p then x :: grouped group p (group x :: seen) xs
    else grouped group p seen xs

theorem grouped_prefix (group : α → Nat) (p : Nat) (seen : List Nat) (xs ys : List α) :
    ∃ rest, grouped group p seen (xs ++ ys) = grouped group p seen xs ++ rest := by
  induction xs generalizing seen with
  | nil => exact ⟨grouped group p seen ys, rfl⟩
  | cons x xs ih =>
    simp only [List.cons_append, grouped]
    split
    · cases ih (group x :: seen) with
      | intro rest h => exact ⟨rest, by simp [h]⟩
    · exact ih seen

theorem take_prefix (xs ys : List α) (k : Nat) (full : (xs.take k).length = k) :
    (xs ++ ys).take k = xs.take k := by
  induction xs generalizing k with
  | nil => simp at full; simp [← full]
  | cons x xs ih =>
    cases k with
    | zero => simp
    | succ k =>
      simp only [List.take, List.length_cons, Nat.succ.injEq] at full
      simp [ih k full]

/-- A page that the first rows fill is the page of the whole ranking. -/
theorem full_page (group : α → Nat) (p needed n : Nat) (ranked : List α)
    (full : ((grouped group p [] (ranked.take n)).take needed).length = needed) :
    (grouped group p [] (ranked.take n)).take needed = (grouped group p [] ranked).take needed := by
  cases grouped_prefix group p [] (ranked.take n) (ranked.drop n) with
  | intro rest h =>
    rw [List.take_append_drop] at h
    rw [h, take_prefix _ _ _ full]

theorem length_take (xs : List α) (k : Nat) : (xs.take k).length = min k xs.length := by
  induction xs generalizing k with
  | nil => simp
  | cons x xs ih =>
    cases k with
    | zero => simp
    | succ k => simp [ih, Nat.succ_min_succ]

theorem take_all (xs : List α) (k : Nat) (h : xs.length ≤ k) : xs.take k = xs := by
  induction xs generalizing k with
  | nil => simp
  | cons x xs ih =>
    cases k with
    | zero => simp at h
    | succ k => simp [ih k (Nat.le_of_succ_le_succ h)]

/-- source.IndexedSource._deepened; `none` leaves the page to a scan. -/
def deepen (group : α → Nat) (p needed growth most : Nat) (ranked : List α) :
    Nat → Nat → Option (List α)
  | 0, _ => none
  | fuel+1, count =>
    let rows := ranked.take count
    let found := (grouped group p [] rows).take needed
    if rows.length < count ∨ found.length = needed then some found
    else if count = most then none
    else deepen group p needed growth most ranked fuel (min (count * growth) most)

theorem deepen_page (group : α → Nat) (p needed growth most : Nat) (ranked : List α)
    (fuel count : Nat) (found : List α)
    (answered : deepen group p needed growth most ranked fuel count = some found) :
    found = (grouped group p [] ranked).take needed := by
  induction fuel generalizing count with
  | zero => simp [deepen] at answered
  | succ fuel ih =>
    simp only [deepen] at answered
    split at answered
    · rename_i done
      injection answered with e
      rw [← e]
      cases done with
      | inl short =>
        have all : ranked.take count = ranked := by
          apply take_all
          rw [length_take] at short
          omega
        rw [all]
      | inr full => exact full_page group p needed count ranked full
    · split at answered
      · contradiction
      · exact ih _ answered

/-- Without a cap in the way the page is always found, in at most `most` rounds. -/
theorem deepen_answers (group : α → Nat) (p needed growth most : Nat) (ranked : List α)
    (grows : 2 ≤ growth) (room : ranked.length < most) (fuel count : Nat) (positive : 1 ≤ count)
    (within : count ≤ most) (enough : most - count < fuel) :
    ∃ found, deepen group p needed growth most ranked fuel count = some found := by
  induction fuel generalizing count with
  | zero => omega
  | succ fuel ih =>
    simp only [deepen]
    split
    · exact ⟨_, rfl⟩
    · rename_i more
      have long : count ≤ ranked.length := by
        have h : ¬ (ranked.take count).length < count := fun l => more (Or.inl l)
        rw [length_take] at h
        omega
      have further : count * 2 ≤ count * growth := Nat.mul_le_mul_left count grows
      split
      · omega
      · apply ih <;> omega

theorem deepening (group : α → Nat) (p needed growth : Nat) (ranked : List α) (grows : 2 ≤ growth)
    (count : Nat) (positive : 1 ≤ count) :
    deepen group p needed growth (ranked.length + 1 + count) ranked (ranked.length + 2) count
      = some ((grouped group p [] ranked).take needed) := by
  cases deepen_answers group p needed growth (ranked.length + 1 + count) ranked grows (by omega)
    (ranked.length + 2) count positive (by omega) (by omega) with
  | intro found h => rw [h, deepen_page group p needed growth _ ranked _ count found h]

/- Executable states. Their order is part of the interchange format. -/

structure Doc where
  id : Nat
  n : Option Nat
  text : List Nat

inductive Leaf where
  | nEq1 | nLt1 | phrase | hasY | glob

def words (d : Doc) : Bool := d.text.contains 0 && d.text.contains 1

/-- The words are 0 for x and 1 for y. A missing number is below every number. -/
def eval : Leaf → Doc → Bool
  | .nEq1, d => d.n == some 1
  | .nLt1, d => d.n.getD 0 < 1
  | .phrase, d => d.text == [0, 1]
  | .hasY, d => d.text.contains 1
  | .glob, d => d.text.head? == some 0

def postings : Leaf → Cover Doc
  | .nEq1 | .nLt1 => .exact
  | _ => .unknown

def compiled : Leaf → Cover Doc
  | .phrase => .wider words
  | .glob => .unknown
  | _ => .exact

theorem postings_sound : Sound eval postings := by
  intro l test h
  cases l <;> simp [postings] at h

theorem compiled_sound : Sound eval compiled := by
  intro l test h d hit
  cases l <;> simp [compiled] at h
  subst h
  have e : d.text = [0, 1] := by simpa [eval] using hit
  rw [words, e]
  rfl

def a := Filter.leaf Leaf.nEq1
def b := Filter.leaf Leaf.nLt1
def c := Filter.leaf Leaf.phrase
def y := Filter.leaf Leaf.hasY
def e := Filter.leaf Leaf.glob

def filters : List (Filter Leaf) :=
  [a, b, c, y, e, .both a e, .both y e, .both b c, .both a y, .either a y, .either b c, .either a e,
   .neg a, .neg c, .both (.either a y) e, .both (.either b y) c, .both (.neg a) c,
   .neg (.either a y), .either (.both b y) (.both a e), .both (.both b e) (.neg y)]

def values : List (Option Doc) :=
  none :: ([none, some 0, some 1].bind fun n =>
    [[0], [0, 1], [1, 0]].map fun text => some ⟨0, n, text⟩)

def product (choices : List α) : Nat → List (List α)
  | 0 => [[]]
  | n+1 => choices.bind fun x => (product choices n).map fun xs => x :: xs

def numbered (state : List (Option Doc)) : List Doc :=
  (state.zip [1, 2, 3]).filterMap fun (d, id) => d.map fun d => { d with id }

def descending (d : Doc) : Int := match d.n with | none => 1 | some n => -n
def ascending (d : Doc) : Int := match d.n with | none => -1 | some n => n

def render (rows : List Nat) : String :=
  if rows.isEmpty then "." else String.intercalate "," (rows.map toString)

def ids (rows : List Doc) : String := render (rows.map Doc.id)

/-- candidates, predicate, is there a residual, matches, two sorted pages, a page with limit.per. -/
def observe (docs : List Doc) (f : Filter Leaf) : String :=
  let few := match candidates eval postings f with
    | some keys => ids (docs.filter keys)
    | none => "-"
  let (keys, left) := match split eval compiled f with
    | (some keys, rest) => (ids (docs.filter keys), if rest.isEmpty then "exact" else "residual")
    | (none, _) => ("-", "-")
  let rows := docs.filter (holds eval f)
  let desc := page (before descending Doc.id) 2 rows
  let asc := page (before ascending Doc.id) 1 rows
  let group := fun d : Doc => match d.n with | none => 0 | some n => n + 1
  let per := (grouped group 1 [] (sort (before (fun _ => 0) Doc.id) rows)).take 2
  s!"{few} {keys} {left} {ids rows} {ids desc} {ids asc} {ids per}"

/-- Rankings of up to seven rows in two groups; small steps, so that they need several rounds. -/
def rankings : List (List Nat) := (List.range 8).bind (product [0, 1])

/-- Rankings that need several rounds with the steps of the production code. -/
def longRankings : List (List Nat) :=
  [4, 8, 16, 33].bind fun m =>
    ((List.range 4).bind (product [0, 1])).map fun tail => List.replicate m 0 ++ tail

def shapes : List (Nat × Nat × Nat) :=
  [1, 2].bind fun p => [(1, 0), (2, 0), (2, 1), (3, 0)].map fun (limit, offset) => (p, limit, offset)

def deepened (depth growth most : Nat) (ranked : List Nat) (shape : Nat × Nat × Nat) : String :=
  let (p, limit, offset) := shape
  let needed := limit + offset
  let rows := (List.range ranked.length).zip ranked
  let whole := (grouped Prod.snd p [] rows).take needed
  let found := if needed > most then none
    else deepen Prod.snd p needed growth most rows (most + 1) (min (needed * depth) most)
  let shown := match found with | some page => render (page.map Prod.fst) | none => "-"
  s!"{shown} {render ((whole.drop offset).map Prod.fst)}"

end ReadPaths

open ReadPaths

def main : IO Unit := do
  for state in product values 3 do
    for f in filters do
      IO.println (observe (numbered state) f)
  for most in [100, 3] do
    for ranked in rankings do
      for shape in shapes do
        IO.println (deepened 1 2 most ranked shape)
  for ranked in longRankings do
    for shape in shapes do
      IO.println (deepened 4 4 100 ranked shape)
