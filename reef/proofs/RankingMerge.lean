import Lean

namespace RankingMerge

/-- A fraction with a positive denominator. It is not reduced: equality of scores is `same`, and
`add` is commutative and associative on the representation itself. -/
structure Score where
  num : Int
  den : Nat
  pos : 0 < den

namespace Score

theorem ext {a b : Score} (n : a.num = b.num) (d : a.den = b.den) : a = b := by
  cases a; cases b; cases n; cases d; rfl

def zero : Score := ⟨0, 1, by decide⟩

def add (a b : Score) : Score :=
  ⟨a.num * b.den + b.num * a.den, a.den * b.den, Nat.mul_pos a.pos b.pos⟩

/-- The score divided by a rank. -/
def over (a : Score) (rank : Nat) (h : 0 < rank) : Score :=
  ⟨a.num, a.den * rank, Nat.mul_pos a.pos h⟩

def le (a b : Score) : Prop := a.num * b.den ≤ b.num * a.den
def same (a b : Score) : Prop := a.num * b.den = b.num * a.den

instance (a b : Score) : Decidable (le a b) := inferInstanceAs (Decidable (_ ≤ _))
instance (a b : Score) : Decidable (same a b) := inferInstanceAs (Decidable (_ = _))

theorem add_comm (a b : Score) : add a b = add b a :=
  ext (Int.add_comm _ _) (Nat.mul_comm _ _)

theorem add_assoc (a b c : Score) : add (add a b) c = add a (add b c) := by
  apply ext
  · simp only [add, Int.ofNat_mul, Int.add_mul, Int.mul_add, Int.add_assoc]
    congr 1
    · ac_rfl
    · congr 1 <;> ac_rfl
  · exact Nat.mul_assoc _ _ _

theorem add_right_comm (a b c : Score) : add (add a b) c = add (add a c) b := by
  rw [add_assoc, add_comm b c, ← add_assoc]

theorem zero_add (a : Score) : add zero a = a := by
  apply ext <;> simp [add, zero]

theorem le_total (a b : Score) : le a b ∨ le b a := Int.le_total _ _

theorem le_trans {a b c : Score} (x : le a b) (y : le b c) : le a c := by
  unfold le at *
  have pa : (0 : Int) ≤ a.den := Int.ofNat_nonneg _
  have pc : (0 : Int) ≤ c.den := Int.ofNat_nonneg _
  have pb : (0 : Int) < b.den := Int.ofNat_lt.mpr b.pos
  have first := Int.mul_le_mul_of_nonneg_right x pc
  have second := Int.mul_le_mul_of_nonneg_right y pa
  apply Int.le_of_mul_le_mul_right (a := (b.den : Int)) _ pb
  calc a.num * c.den * b.den = a.num * b.den * c.den := by ac_rfl
    _ ≤ b.num * a.den * c.den := first
    _ = b.num * c.den * a.den := by ac_rfl
    _ ≤ c.num * b.den * a.den := second
    _ = c.num * a.den * b.den := by ac_rfl

theorem same_iff (a b : Score) : same a b ↔ le a b ∧ le b a :=
  ⟨fun h => ⟨by unfold le; rw [h]; exact Int.le_refl _, by unfold le; rw [h]; exact Int.le_refl _⟩,
    fun h => Int.le_antisymm h.1 h.2⟩

end Score

variable {α : Type}

/-- A total preorder. -/
structure Linear (le : α → α → Bool) : Prop where
  total : ∀ a b, le a b = true ∨ le b a = true
  trans : ∀ a b c, le a b = true → le b c = true → le a c = true

/-- No two different members tie. -/
def Tieless (le : α → α → Bool) (xs : List α) : Prop :=
  ∀ a ∈ xs, ∀ b ∈ xs, le a b = true → le b a = true → a = b

inductive Perm : List α → List α → Prop where
  | nil : Perm [] []
  | cons (x : α) {xs ys : List α} : Perm xs ys → Perm (x :: xs) (x :: ys)
  | swap (x y : α) (xs : List α) : Perm (x :: y :: xs) (y :: x :: xs)
  | trans {xs ys zs : List α} : Perm xs ys → Perm ys zs → Perm xs zs

namespace Perm

theorem refl : (xs : List α) → Perm xs xs
  | [] => nil
  | x :: xs => cons x (refl xs)

theorem symm {xs ys : List α} (h : Perm xs ys) : Perm ys xs := by
  induction h with
  | nil => exact nil
  | cons x _ ih => exact cons x ih
  | swap x y xs => exact swap y x xs
  | trans _ _ a b => exact trans b a

theorem mem {xs ys : List α} (h : Perm xs ys) (z : α) : z ∈ xs ↔ z ∈ ys := by
  induction h with
  | nil => exact Iff.rfl
  | cons x _ ih => simp [ih]
  | swap x y xs =>
    simp only [List.mem_cons]
    constructor
    · rintro (h | h | h) <;> simp [h]
    · rintro (h | h | h) <;> simp [h]
  | trans _ _ a b => exact a.trans b

theorem length {xs ys : List α} (h : Perm xs ys) : xs.length = ys.length := by
  induction h with
  | nil => rfl
  | cons _ _ ih => simp [ih]
  | swap _ _ _ => rfl
  | trans _ _ a b => exact a.trans b

theorem append_left (zs : List α) {xs ys : List α} (h : Perm xs ys) : Perm (zs ++ xs) (zs ++ ys) := by
  induction zs with
  | nil => exact h
  | cons z zs ih => exact cons z ih

theorem append_right (zs : List α) {xs ys : List α} (h : Perm xs ys) : Perm (xs ++ zs) (ys ++ zs) := by
  induction h with
  | nil => exact refl _
  | cons x _ ih => exact cons x ih
  | swap x y xs => exact swap x y _
  | trans _ _ a b => exact trans a b

theorem middle (x : α) : (xs ys : List α) → Perm (x :: (xs ++ ys)) (xs ++ x :: ys)
  | [], _ => refl _
  | y :: xs, ys => trans (swap x y _) (cons y (middle x xs ys))

theorem append_comm : (xs ys : List α) → Perm (xs ++ ys) (ys ++ xs)
  | [], ys => by simpa using refl ys
  | x :: xs, ys => trans (cons x (append_comm xs ys)) (middle x ys xs)

theorem filter (p : α → Bool) {xs ys : List α} (h : Perm xs ys) : Perm (xs.filter p) (ys.filter p) := by
  induction h with
  | nil => exact nil
  | cons x _ ih => cases e : p x <;> simp only [List.filter, e]; exact ih; exact cons x ih
  | swap x y xs =>
    cases e : p x <;> cases f : p y <;> simp only [List.filter, e, f] <;>
      first | exact refl _ | exact swap _ _ _
  | trans _ _ a b => exact trans a b

end Perm

def insert (le : α → α → Bool) (x : α) : List α → List α
  | [] => [x]
  | y :: ys => if le y x then y :: insert le x ys else x :: y :: ys

/-- The full sort that defines every page. -/
def sort (le : α → α → Bool) : List α → List α
  | [] => []
  | x :: xs => insert le x (sort le xs)

def topk (le : α → α → Bool) (k : Nat) (xs : List α) : List α := (sort le xs).take k

def Ascending (le : α → α → Bool) : List α → Prop
  | [] => True
  | x :: xs => (∀ y ∈ xs, le x y = true) ∧ Ascending le xs

theorem tieless_mono {le : α → α → Bool} {xs ys : List α} (h : Tieless le ys)
    (sub : ∀ z ∈ xs, z ∈ ys) : Tieless le xs :=
  fun a ha b hb => h a (sub a ha) b (sub b hb)

theorem mem_append {z : α} {xs ys : List α} : z ∈ xs ++ ys ↔ z ∈ xs ∨ z ∈ ys := by
  induction xs with
  | nil => simp
  | cons x xs ih => simp only [List.cons_append, List.mem_cons, ih, or_assoc]

theorem take_cons (x : α) (xs : List α) (k : Nat) : (x :: xs).take (k + 1) = x :: xs.take k := rfl

theorem take_take (k n : Nat) (xs : List α) (h : k ≤ n) : (xs.take n).take k = xs.take k := by
  induction xs generalizing k n with
  | nil => simp
  | cons x xs ih =>
    cases k with
    | zero => simp
    | succ k =>
      cases n with
      | zero => omega
      | succ n => simp only [take_cons, ih k n (by omega)]

theorem take_whole (xs : List α) (k : Nat) (h : xs.length ≤ k) : xs.take k = xs := by
  induction xs generalizing k with
  | nil => simp
  | cons x xs ih =>
    cases k with
    | zero => simp at h
    | succ k =>
      simp only [List.length_cons] at h
      rw [take_cons, ih k (by omega)]

theorem take_prefix (xs ys : List α) : (xs ++ ys).take xs.length = xs := by
  induction xs with
  | nil => simp
  | cons x xs ih => simp only [List.cons_append, List.length_cons, take_cons, ih]

theorem length_take (xs : List α) (k : Nat) : (xs.take k).length = min k xs.length := by
  induction xs generalizing k with
  | nil => simp
  | cons x xs ih =>
    cases k with
    | zero => simp
    | succ k => simp only [take_cons, List.length_cons, ih]; omega

theorem mem_drop {k : Nat} {xs : List α} {z : α} (h : z ∈ xs.drop k) : z ∈ xs := by
  rw [← List.take_append_drop k xs]
  exact mem_append.mpr (Or.inr h)

theorem insert_perm (le : α → α → Bool) (x : α) (xs : List α) : Perm (x :: xs) (insert le x xs) := by
  induction xs with
  | nil => exact Perm.refl _
  | cons y ys ih =>
    unfold insert
    split
    · exact Perm.trans (Perm.swap x y ys) (Perm.cons y ih)
    · exact Perm.refl _

theorem sort_perm (le : α → α → Bool) (xs : List α) : Perm xs (sort le xs) := by
  induction xs with
  | nil => exact Perm.nil
  | cons x xs ih => exact Perm.trans (Perm.cons x ih) (insert_perm le x _)

theorem insert_ascending {le : α → α → Bool} (lin : Linear le) (x : α) (xs : List α)
    (h : Ascending le xs) : Ascending le (insert le x xs) := by
  induction xs with
  | nil => simp [insert, Ascending]
  | cons y ys ih =>
    unfold insert
    split
    · rename_i first
      refine ⟨?_, ih h.2⟩
      intro z hz
      cases List.mem_cons.mp (((insert_perm le x ys).mem z).mpr hz) with
      | inl e => rw [e]; exact first
      | inr m => exact h.1 z m
    · rename_i later
      have first := (lin.total x y).resolve_right later
      refine ⟨?_, h⟩
      intro z hz
      cases List.mem_cons.mp hz with
      | inl e => rw [e]; exact first
      | inr m => exact lin.trans x y z first (h.1 z m)

theorem sort_ascending {le : α → α → Bool} (lin : Linear le) (xs : List α) :
    Ascending le (sort le xs) := by
  induction xs with
  | nil => trivial
  | cons x xs ih => exact insert_ascending lin x _ ih

theorem insert_comm {le : α → α → Bool} (lin : Linear le) (x y : α)
    (tie : le x y = true → le y x = true → x = y) (xs : List α) :
    insert le x (insert le y xs) = insert le y (insert le x xs) := by
  have total := lin.total x y
  induction xs with
  | nil =>
    cases a : le x y <;> cases b : le y x <;> simp_all [insert]
  | cons z zs ih =>
    have zxy := lin.trans z x y
    have zyx := lin.trans z y x
    cases a : le x y <;> cases b : le y x <;> cases c : le z x <;> cases d : le z y <;>
      simp_all [insert]

/-- The sort does not depend on the order in which the documents arrive. -/
theorem sort_invariant {le : α → α → Bool} (lin : Linear le) {xs ys : List α} (h : Perm xs ys)
    (tieless : Tieless le xs) : sort le xs = sort le ys := by
  induction h with
  | nil => rfl
  | cons x _ ih =>
    simp only [sort]
    rw [ih (tieless_mono tieless fun z m => List.mem_cons_of_mem _ m)]
  | swap x y xs => exact insert_comm lin x y (tieless x (by simp) y (by simp)) _
  | trans a _ ih₁ ih₂ =>
    rw [ih₁ tieless, ih₂ (tieless_mono tieless fun z m => (a.mem z).mpr m)]

theorem topk_invariant {le : α → α → Bool} (lin : Linear le) (k : Nat) {xs ys : List α}
    (h : Perm xs ys) (tieless : Tieless le xs) : topk le k xs = topk le k ys := by
  unfold topk; rw [sort_invariant lin h tieless]

theorem insert_least {le : α → α → Bool} (x : α) (xs : List α) (least : ∀ z ∈ xs, le x z = true)
    (tieless : Tieless le (x :: xs)) : insert le x xs = x :: xs := by
  induction xs with
  | nil => rfl
  | cons y ys ih =>
    unfold insert
    split
    · rename_i h
      have e : x = y := tieless x (by simp) y (by simp) (least y (by simp)) h
      subst e
      rw [ih (fun z m => least z (List.mem_cons_of_mem _ m))
        (tieless_mono tieless fun z m => List.mem_cons_of_mem _ m)]
    · rfl

theorem sort_sorted {le : α → α → Bool} (xs : List α) (h : Ascending le xs)
    (tieless : Tieless le xs) : sort le xs = xs := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    simp only [sort]
    rw [ih h.2 (tieless_mono tieless fun z m => List.mem_cons_of_mem _ m)]
    exact insert_least x xs h.1 tieless

theorem insert_greatest {le : α → α → Bool} (x : α) (xs : List α)
    (greatest : ∀ z ∈ xs, le z x = true) : insert le x xs = xs ++ [x] := by
  induction xs with
  | nil => rfl
  | cons y ys ih =>
    simp only [insert, greatest y (by simp), if_true, List.cons_append]
    rw [ih fun z m => greatest z (List.mem_cons_of_mem _ m)]

theorem mem_take {k : Nat} {xs : List α} {z : α} (h : z ∈ xs.take k) : z ∈ xs := by
  induction xs generalizing k with
  | nil => simp at h
  | cons x xs ih =>
    cases k with
    | zero => simp at h
    | succ k =>
      rw [take_cons, List.mem_cons] at h
      exact List.mem_cons.mpr (h.imp_right ih)

theorem take_ascending {le : α → α → Bool} (k : Nat) (xs : List α) (h : Ascending le xs) :
    Ascending le (xs.take k) := by
  induction xs generalizing k with
  | nil => simp [Ascending]
  | cons x xs ih =>
    cases k with
    | zero => simp [Ascending]
    | succ k => exact ⟨fun y m => h.1 y (mem_take m), ih k h.2⟩

/-- Only the first `k` of a list decide the first `k` after one more document. -/
theorem insert_take (le : α → α → Bool) (x : α) (k : Nat) (xs : List α) :
    (insert le x (xs.take k)).take k = (insert le x xs).take k := by
  induction xs generalizing k with
  | nil => simp
  | cons y ys ih =>
    cases k with
    | zero => simp
    | succ k =>
      simp only [take_cons, insert]
      split
      · simp only [take_cons, ih]
      · simp only [take_cons]
        congr 1
        cases k with
        | zero => simp
        | succ k => simp only [take_cons, take_take _ _ _ (Nat.le_succ k)]

theorem mem_topk {le : α → α → Bool} {k : Nat} {xs : List α} {z : α} (h : z ∈ topk le k xs) :
    z ∈ xs := ((sort_perm le xs).mem z).mpr (mem_take h)

theorem topk_ascending {le : α → α → Bool} (lin : Linear le) (k : Nat) (xs : List α) :
    Ascending le (topk le k xs) := take_ascending k _ (sort_ascending lin xs)

theorem topk_length (le : α → α → Bool) (k : Nat) (xs : List α) :
    (topk le k xs).length = min k xs.length := by
  unfold topk; rw [length_take, ← (sort_perm le xs).length]

theorem cut_ascending {le : α → α → Bool} (k : Nat) (xs : List α) (h : Ascending le xs) :
    ∀ a ∈ xs.take k, ∀ b ∈ xs.drop k, le a b = true := by
  induction xs generalizing k with
  | nil => simp
  | cons x xs ih =>
    cases k with
    | zero => simp
    | succ k =>
      intro a ha b hb
      rw [take_cons, List.mem_cons] at ha
      cases ha with
      | inl e => rw [e]; exact h.1 b (mem_drop hb)
      | inr m => exact ih k h.2 a m b hb

/-- No document left out precedes one that is returned. -/
theorem topk_best {le : α → α → Bool} (lin : Linear le) (k : Nat) (xs : List α) (a b : α)
    (inside : a ∈ topk le k xs) (stored : b ∈ xs) (outside : b ∉ topk le k xs) : le a b = true := by
  have m := ((sort_perm le xs).mem b).mp stored
  rw [← List.take_append_drop k (sort le xs), mem_append] at m
  exact cut_ascending k _ (sort_ascending lin xs) a inside b (m.resolve_left outside)

theorem filter_ascending {le : α → α → Bool} (p : α → Bool) (xs : List α) (h : Ascending le xs) :
    Ascending le (xs.filter p) := by
  induction xs with
  | nil => trivial
  | cons x xs ih =>
    cases c : p x <;> simp only [List.filter, c]
    · exact ih h.2
    · exact ⟨fun y m => h.1 y (List.mem_filter.mp m).1, ih h.2⟩

/-- Testing the documents in rank order gives the ranking of those that pass. -/
theorem sort_filter {le : α → α → Bool} (lin : Linear le) (p : α → Bool) (xs : List α)
    (tieless : Tieless le xs) : sort le (xs.filter p) = (sort le xs).filter p := by
  have fewer : Tieless le (xs.filter p) := tieless_mono tieless fun z m => (List.mem_filter.mp m).1
  have perm := (sort_perm le xs).filter p
  rw [sort_invariant lin perm fewer]
  exact sort_sorted _ (filter_ascending p _ (sort_ascending lin xs))
    (tieless_mono fewer fun z m => (perm.mem z).mpr m)

theorem filter_take (p : α → Bool) (k : Nat) (xs : List α) (h : ∀ z ∈ xs.take k, p z = true) :
    (xs.filter p).take k = xs.take k := by
  induction xs generalizing k with
  | nil => simp
  | cons x xs ih =>
    cases k with
    | zero => simp
    | succ k =>
      have first : p x = true := h x (by simp [take_cons])
      simp only [List.filter, first, take_cons]
      rw [ih k fun z m => h z (by rw [take_cons]; exact List.mem_cons_of_mem _ m)]

/-- Ranking only some documents gives the same page if the page is among them. -/
theorem topk_superset {le : α → α → Bool} (lin : Linear le) (k : Nat) (p : α → Bool) (xs : List α)
    (tieless : Tieless le xs) (kept : ∀ z ∈ topk le k xs, p z = true) :
    topk le k (xs.filter p) = topk le k xs := by
  unfold topk
  rw [sort_filter lin p xs tieless]
  exact filter_take p k _ kept

/-- A shard may keep only its own first `k`. -/
theorem topk_append_right {le : α → α → Bool} (lin : Linear le) (k : Nat) (xs ys : List α)
    (tieless : Tieless le ys) : topk le k (xs ++ topk le k ys) = topk le k (xs ++ ys) := by
  induction xs with
  | nil =>
    have s := sort_sorted (topk le k ys) (topk_ascending lin k ys)
      (tieless_mono tieless fun z m => mem_topk m)
    show (sort le (topk le k ys)).take k = _
    rw [s]
    exact take_take _ _ _ (Nat.le_refl k)
  | cons x xs ih =>
    unfold topk at ih ⊢
    show (insert le x (sort le (xs ++ (sort le ys).take k))).take k = (insert le x (sort le (xs ++ ys))).take k
    rw [← insert_take, ih, insert_take]

/-- Merging the first `k` of two shards gives the first `k` of their union. -/
theorem merge_two {le : α → α → Bool} (lin : Linear le) (k : Nat) (xs ys : List α)
    (tieless : Tieless le (xs ++ ys)) :
    topk le k (topk le k xs ++ topk le k ys) = topk le k (xs ++ ys) := by
  have tx : Tieless le xs := tieless_mono tieless fun z m => List.mem_append_of_mem_left _ m
  have ty : Tieless le ys := tieless_mono tieless fun z m => List.mem_append_of_mem_right _ m
  have flip : Tieless le (topk le k xs ++ ys) := tieless_mono tieless fun z m => by
    rw [mem_append] at m ⊢
    exact m.imp_left mem_topk
  rw [topk_append_right lin k _ ys ty, topk_invariant lin k (Perm.append_comm _ _) flip,
    topk_append_right lin k ys xs tx,
    ← topk_invariant lin k (Perm.append_comm xs ys) tieless]

def union : List (List α) → List α
  | [] => []
  | shard :: shards => shard ++ union shards

/-- Every shard sends its first `k`; the first `k` of what arrives are the answer. -/
theorem merge_shards {le : α → α → Bool} (lin : Linear le) (k : Nat) (shards : List (List α))
    (tieless : Tieless le (union shards)) :
    topk le k (union (shards.map (topk le k))) = topk le k (union shards) := by
  have inside : ∀ (shards : List (List α)), ∀ z ∈ union (shards.map (topk le k)), z ∈ union shards := by
    intro shards
    induction shards with
    | nil => intro z m; exact m
    | cons s rest ih =>
      intro z m
      simp only [List.map, union, mem_append] at m ⊢
      exact m.elim (fun h => Or.inl (mem_topk h)) (fun h => Or.inr (ih z h))
  induction shards with
  | nil => rfl
  | cons s rest ih =>
    have tr : Tieless le (union rest) :=
      tieless_mono tieless fun z m => List.mem_append_of_mem_right _ m
    simp only [List.map, union]
    rw [← topk_append_right lin k _ _ (tieless_mono tr (inside rest)), ih tr,
      merge_two lin k s (union rest) tieless]

/-- The best `k` so far, renewed with each batch. -/
def running (le : α → α → Bool) (k : Nat) : List α → List (List α) → List α
  | best, [] => best
  | best, batch :: batches => running le k (topk le k (best ++ batch)) batches

theorem running_from {le : α → α → Bool} (lin : Linear le) (k : Nat) (batches : List (List α))
    (seen : List α) (tieless : Tieless le (seen ++ union batches)) :
    running le k (topk le k seen) batches = topk le k (seen ++ union batches) := by
  induction batches generalizing seen with
  | nil => simp [running, union]
  | cons batch rest ih =>
    have t : Tieless le (seen ++ batch) := tieless_mono tieless fun z m => by
      simp only [union, mem_append] at m ⊢
      exact m.elim Or.inl (fun h => Or.inr (Or.inl h))
    have s : Tieless le seen := tieless_mono t fun z m => List.mem_append_of_mem_left _ m
    have u : Tieless le (topk le k seen ++ batch) := tieless_mono t fun z m => by
      rw [mem_append] at m ⊢
      exact m.imp_left mem_topk
    have e : topk le k (topk le k seen ++ batch) = topk le k (seen ++ batch) := by
      rw [topk_invariant lin k (Perm.append_comm _ _) u, topk_append_right lin k _ _ s,
        ← topk_invariant lin k (Perm.append_comm seen batch) t]
    simp only [running, union]
    rw [e, ih (seen ++ batch) (by rw [List.append_assoc]; exact tieless), List.append_assoc]

/-- Batches read one after the other give the first `k` of all documents. -/
theorem running_topk {le : α → α → Bool} (lin : Linear le) (k : Nat) (batches : List (List α))
    (tieless : Tieless le (union batches)) : running le k [] batches = topk le k (union batches) := by
  have := running_from lin k batches [] tieless
  simpa [topk, sort] using this

/-- A binary heap whose root is the kept document that comes last. -/
inductive Heap (α : Type) where
  | leaf
  | node (root : α) (left right : Heap α)

namespace Heap

def elems : Heap α → List α
  | leaf => []
  | node x l r => x :: (elems l ++ elems r)

def Ordered (le : α → α → Bool) : Heap α → Prop
  | leaf => True
  | node x l r => (∀ y ∈ elems l ++ elems r, le y x = true) ∧ Ordered le l ∧ Ordered le r

def meld (le : α → α → Bool) : Heap α → Heap α → Heap α
  | leaf, h => h
  | h, leaf => h
  | node x l r, node y s t =>
    if le y x then node x (meld le r (node y s t)) l else node y (meld le t (node x l r)) s
termination_by a b => sizeOf a + sizeOf b

theorem meld_leaf (le : α → α → Bool) (h : Heap α) : meld le leaf h = h := by
  cases h <;> (unfold meld; rfl)

theorem meld_perm (le : α → α → Bool) (a b : Heap α) :
    Perm (elems a ++ elems b) (elems (meld le a b)) := by
  match a, b with
  | leaf, h => rw [meld_leaf]; exact Perm.refl _
  | node x l r, leaf => unfold meld; simpa [elems] using Perm.refl _
  | node x l r, node y s t =>
    unfold meld
    split
    · refine Perm.cons x ?_
      show Perm ((elems l ++ elems r) ++ _) _
      rw [List.append_assoc]
      exact Perm.trans (Perm.append_comm _ _) (Perm.append_right _ (meld_perm le r (node y s t)))
    · refine Perm.trans (Perm.append_comm _ _) (Perm.cons y ?_)
      show Perm ((elems s ++ elems t) ++ _) _
      rw [List.append_assoc]
      exact Perm.trans (Perm.append_comm _ _) (Perm.append_right _ (meld_perm le t (node x l r)))
termination_by sizeOf a + sizeOf b

theorem meld_ordered {le : α → α → Bool} (lin : Linear le) (a b : Heap α) (ha : Ordered le a)
    (hb : Ordered le b) : Ordered le (meld le a b) := by
  match a, b with
  | leaf, h => rw [meld_leaf]; exact hb
  | node x l r, leaf => unfold meld; exact ha
  | node x l r, node y s t =>
    unfold meld
    split
    · rename_i first
      refine ⟨?_, meld_ordered lin r (node y s t) ha.2.2 hb, ha.2.1⟩
      intro z m
      rw [mem_append, ← (meld_perm le r (node y s t)).mem z, mem_append] at m
      rcases m with (m | m) | m
      · exact ha.1 z (mem_append.mpr (Or.inr m))
      · cases List.mem_cons.mp m with
        | inl e => rw [e]; exact first
        | inr m => exact lin.trans z y x (hb.1 z m) first
      · exact ha.1 z (mem_append.mpr (Or.inl m))
    · rename_i later
      have first := (lin.total x y).resolve_right later
      refine ⟨?_, meld_ordered lin t (node x l r) hb.2.2 ha, hb.2.1⟩
      intro z m
      rw [mem_append, ← (meld_perm le t (node x l r)).mem z, mem_append] at m
      rcases m with (m | m) | m
      · exact hb.1 z (mem_append.mpr (Or.inr m))
      · cases List.mem_cons.mp m with
        | inl e => rw [e]; exact first
        | inr m => exact lin.trans z x y (ha.1 z m) first
      · exact hb.1 z (mem_append.mpr (Or.inl m))
termination_by sizeOf a + sizeOf b

def single (x : α) : Heap α := node x leaf leaf

/-- One document of the stream: kept while there is room, and later only in place of the root. -/
def offer (le : α → α → Bool) (room : Bool) (x : α) : Heap α → Heap α
  | leaf => if room then single x else leaf
  | node m l r =>
    if room then meld le (node m l r) (single x)
    else if le m x then node m l r
    else meld le (meld le l r) (single x)

/-- Read a stream with a heap of at most `k` documents, `count` of which are taken. -/
def select (le : α → α → Bool) (k : Nat) : Nat → Heap α → List α → Heap α
  | _, h, [] => h
  | count, h, x :: xs => select le k (count + 1) (offer le (decide (count < k)) x h) xs

end Heap

/-- What `heapq.nsmallest` returns: the kept documents, sorted. -/
def heapTopk (le : α → α → Bool) (k : Nat) (xs : List α) : List α :=
  sort le (Heap.select le k 0 .leaf xs).elems

theorem insert_before_last {le : α → α → Bool} (x m : α) (xs : List α) (h : le m x ≠ true) :
    insert le x (xs ++ [m]) = insert le x xs ++ [m] := by
  induction xs with
  | nil => simp [insert, h]
  | cons y ys ih =>
    simp only [List.cons_append, insert]
    split
    · exact congrArg (y :: ·) ih
    · rfl

theorem sort_length (le : α → α → Bool) (xs : List α) : (sort le xs).length = xs.length :=
  (sort_perm le xs).length.symm

theorem offer_ordered {le : α → α → Bool} (lin : Linear le) (room : Bool) (x : α) (h : Heap α)
    (o : h.Ordered le) : (h.offer le room x).Ordered le := by
  have one : (Heap.single x).Ordered le := ⟨by simp [Heap.elems], trivial, trivial⟩
  cases h with
  | leaf => cases room <;> simp only [Heap.offer] <;> first | exact one | trivial
  | node m l r =>
    cases room with
    | true => exact Heap.meld_ordered lin _ _ o one
    | false =>
      by_cases last : le m x = true
      · simpa only [Heap.offer, last, if_true, Bool.false_eq_true, if_false] using o
      · simp only [Heap.offer, last, Bool.false_eq_true, if_false]
        exact Heap.meld_ordered lin _ _ (Heap.meld_ordered lin _ _ o.2.1 o.2.2) one

theorem offer_topk {le : α → α → Bool} (lin : Linear le) (k : Nat) (x : α) (seen : List α)
    (h : Heap α) (o : h.Ordered le) (kept : sort le h.elems = topk le k seen)
    (tieless : Tieless le (x :: seen)) :
    sort le (h.offer le (decide (seen.length < k)) x).elems = topk le k (x :: seen) := by
  have size : h.elems.length = min k seen.length := by
    rw [← sort_length le, kept, topk_length]
  have inside : ∀ z ∈ h.elems, z ∈ seen := fun z m =>
    mem_topk (kept ▸ ((sort_perm le _).mem z).mp m)
  have target : topk le k (x :: seen) = (insert le x (sort le h.elems)).take k := by
    rw [kept]; exact (insert_take le x k (sort le seen)).symm
  have small : Tieless le (x :: h.elems) := tieless_mono tieless fun z m => by
    rw [List.mem_cons] at m ⊢
    exact m.imp_right (inside z)
  rw [target]
  by_cases room : seen.length < k
  · have p : Perm (x :: h.elems) (h.offer le true x).elems := by
      cases h with
      | leaf => exact Perm.refl _
      | node m l r =>
        exact Perm.trans (Perm.append_comm [x] _) (Heap.meld_perm le (.node m l r) (.single x))
    rw [decide_eq_true room, ← sort_invariant lin p small]
    refine (take_whole _ k ?_).symm
    show (sort le (x :: h.elems)).length ≤ k
    rw [sort_length, List.length_cons]
    omega
  · rw [decide_eq_false room]
    cases h with
    | leaf =>
      simp only [Heap.elems, List.length_nil] at size
      have : k = 0 := by omega
      subst this
      simp [Heap.offer, Heap.elems, sort]
    | node m l r =>
      have shape : sort le (Heap.node m l r).elems = sort le (l.elems ++ r.elems) ++ [m] :=
        insert_greatest m _ fun z hz => o.1 z (((sort_perm le _).mem z).mpr hz)
      have count : (l.elems ++ r.elems).length + 1 = k := by
        have : (Heap.node m l r).elems.length = (l.elems ++ r.elems).length + 1 := rfl
        omega
      simp only [Heap.offer]
      by_cases last : le m x = true
      · rw [if_neg (by decide), if_pos last]
        have far : ∀ z ∈ sort le (Heap.node m l r).elems, le z x = true := by
          intro z hz
          cases List.mem_cons.mp (((sort_perm le _).mem z).mpr hz) with
          | inl e => rw [e]; exact last
          | inr hz => exact lin.trans z m x (o.1 z hz) last
        have full : (sort le (Heap.node m l r).elems).length = k := by
          rw [sort_length]; exact count
        rw [insert_greatest x _ far]
        exact (full ▸ take_prefix _ [x]).symm
      · rw [if_neg (by decide), if_neg last, shape, insert_before_last x m _ last]
        have p : Perm (x :: (l.elems ++ r.elems)) (Heap.meld le (Heap.meld le l r) (.single x)).elems :=
          Perm.trans (Perm.cons x (Heap.meld_perm le l r))
            (Perm.trans (Perm.append_comm [x] _) (Heap.meld_perm le _ (Heap.single x)))
        have t : Tieless le (x :: (l.elems ++ r.elems)) := tieless_mono small fun z hz => by
          rw [List.mem_cons] at hz ⊢
          exact hz.imp_right (List.mem_cons_of_mem m)
        rw [← sort_invariant lin p t]
        have full : (insert le x (sort le (l.elems ++ r.elems))).length = k := by
          rw [← (insert_perm le x _).length, List.length_cons, sort_length]; exact count
        exact (full ▸ take_prefix _ [m]).symm

theorem select_topk {le : α → α → Bool} (lin : Linear le) (k : Nat) (xs seen : List α)
    (h : Heap α) (o : h.Ordered le) (kept : sort le h.elems = topk le k seen)
    (tieless : Tieless le (xs ++ seen)) :
    sort le (h.select le k seen.length xs).elems = topk le k (xs ++ seen) := by
  induction xs generalizing seen h with
  | nil => exact kept
  | cons x xs ih =>
    have p : Perm (x :: (xs ++ seen)) (xs ++ x :: seen) := Perm.middle x xs seen
    have t : Tieless le (xs ++ x :: seen) := tieless_mono tieless fun z m => (p.mem z).mpr m
    have head : Tieless le (x :: seen) :=
      tieless_mono t fun z m => List.mem_append_of_mem_right _ m
    have := ih (x :: seen) _ (offer_ordered lin _ x h o) (offer_topk lin k x seen h o kept head) t
    exact this.trans (topk_invariant lin k p tieless).symm

/-- Selection with a heap of `k` documents is the first `k` of the full sort. -/
theorem heap_topk {le : α → α → Bool} (lin : Linear le) (k : Nat) (xs : List α)
    (tieless : Tieless le xs) : heapTopk le k xs = topk le k xs := by
  have start : sort le (Heap.leaf : Heap α).elems = topk le k [] := by simp [Heap.elems, sort, topk]
  have := select_topk lin k xs [] .leaf trivial start (by simpa using tieless)
  simpa [heapTopk] using this

structure Entry where
  score : Score
  id : Nat

/-- The documented order: the highest score first, equal scores by ascending ID. -/
def before (a b : Entry) : Bool :=
  decide (b.score.le a.score ∧ (a.score.le b.score → a.id ≤ b.id))

/-- The order of a vector search: the smallest distance first, equal distances by ascending ID. -/
def nearer (a b : Entry) : Bool :=
  decide (a.score.le b.score ∧ (b.score.le a.score → a.id ≤ b.id))

theorem before_linear : Linear before where
  total a b := by
    simp only [before, decide_eq_true_eq]
    by_cases x : a.score.le b.score <;> by_cases y : b.score.le a.score
    · simp only [x, y, true_and, true_implies]; exact Nat.le_total _ _
    · exact Or.inr ⟨x, fun h => absurd h y⟩
    · exact Or.inl ⟨y, fun h => absurd h x⟩
    · exact absurd (Score.le_total a.score b.score) (by simp [x, y])
  trans a b c := by
    simp only [before, decide_eq_true_eq]
    intro x y
    refine ⟨Score.le_trans y.1 x.1, fun h => ?_⟩
    exact Nat.le_trans (x.2 (Score.le_trans h y.1)) (y.2 (Score.le_trans x.1 h))

theorem nearer_linear : Linear nearer where
  total a b := by
    simp only [nearer, decide_eq_true_eq]
    by_cases x : a.score.le b.score <;> by_cases y : b.score.le a.score
    · simp only [x, y, true_and, true_implies]; exact Nat.le_total _ _
    · exact Or.inl ⟨x, fun h => absurd h y⟩
    · exact Or.inr ⟨y, fun h => absurd h x⟩
    · exact absurd (Score.le_total a.score b.score) (by simp [x, y])
  trans a b c := by
    simp only [nearer, decide_eq_true_eq]
    intro x y
    refine ⟨Score.le_trans x.1 y.1, fun h => ?_⟩
    exact Nat.le_trans (x.2 (Score.le_trans y.1 h)) (y.2 (Score.le_trans h x.1))

/-- Each document appears once. -/
def Once : List Entry → Prop
  | [] => True
  | e :: es => (∀ f ∈ es, f.id ≠ e.id) ∧ Once es

theorem once_member {es : List Entry} (h : Once es) :
    ∀ a ∈ es, ∀ b ∈ es, a.id = b.id → a = b := by
  induction es with
  | nil => simp
  | cons e es ih =>
    intro a ha b hb same
    rw [List.mem_cons] at ha hb
    rcases ha with ha | ha <;> rcases hb with hb | hb
    · rw [ha, hb]
    · exact absurd (same.symm.trans (congrArg Entry.id ha)) (h.1 b hb)
    · exact absurd (same.trans (congrArg Entry.id hb)) (h.1 a ha)
    · exact ih h.2 a ha b hb same

theorem once_perm {es fs : List Entry} (p : Perm es fs) (h : Once es) : Once fs := by
  induction p with
  | nil => exact h
  | cons e p ih => exact ⟨fun f m => h.1 f ((p.mem f).mpr m), ih h.2⟩
  | swap e f es =>
    refine ⟨?_, fun g m => h.1 g (List.mem_cons_of_mem _ m), h.2.2⟩
    intro g m
    cases List.mem_cons.mp m with
    | inl x => rw [x]; exact fun same => h.1 f (List.mem_cons_self _ _) same.symm
    | inr m => exact h.2.1 g m
  | trans _ _ a b => exact b (a h)

theorem before_tieless {es : List Entry} (h : Once es) : Tieless before es := by
  intro a ha b hb
  simp only [before, decide_eq_true_eq]
  intro x y
  exact once_member h a ha b hb (Nat.le_antisymm (x.2 y.1) (y.2 x.1))

theorem nearer_tieless {es : List Entry} (h : Once es) : Tieless nearer es := by
  intro a ha b hb
  simp only [nearer, decide_eq_true_eq]
  intro x y
  exact once_member h a ha b hb (Nat.le_antisymm (x.2 y.1) (y.2 x.1))

def scoring (e : Entry) : Bool := decide (e.score.num ≠ 0)

/-- `ranking.rank` for a score expression: documents of score zero are no results. -/
def rank (rows : List Entry) : List Entry := sort before (rows.filter scoring)

/-- `ranking.bm25_page`. -/
def bm25Page (k : Nat) (rows : List Entry) : List Entry := heapTopk before k (rows.filter scoring)

theorem once_filter (p : Entry → Bool) {es : List Entry} (h : Once es) : Once (es.filter p) := by
  induction es with
  | nil => trivial
  | cons e es ih =>
    cases c : p e <;> simp only [List.filter, c]
    · exact ih h.2
    · exact ⟨fun f m => h.1 f (List.mem_filter.mp m).1, ih h.2⟩

/-- The heap page of `bm25_page` is the start of what `rank` returns. -/
theorem bm25_page_rank (k : Nat) (rows : List Entry) (once : Once rows) :
    bm25Page k rows = (rank rows).take k :=
  heap_topk before_linear k _ (before_tieless (once_filter scoring once))

/-- Batches of postings, each cut to its own best `k`, give the start of what `rank` returns. -/
theorem batches_rank (k : Nat) (batches : List (List Entry)) (once : Once (union batches)) :
    running before k [] (batches.map (List.filter scoring)) = (rank (union batches)).take k := by
  have e : union (batches.map (List.filter scoring)) = (union batches).filter scoring := by
    clear once
    induction batches with
    | nil => rfl
    | cons b rest ih =>
      simp only [List.map, union, ih]
      induction b with
      | nil => rfl
      | cons x xs ih₂ =>
        show List.filter scoring (x :: xs) ++ _ = List.filter scoring (x :: (xs ++ union rest))
        cases c : scoring x <;> simp only [List.filter, List.cons_append, c, ih₂]
  rw [running_topk before_linear k _ (by rw [e]; exact before_tieless (once_filter scoring once)), e]
  rfl

/-- A formula of `rank_by` over the scores of its parts. -/
inductive Formula where
  | part (number : Nat)
  | sum (a b : Formula)
  | max (a b : Formula)
  | scaled (weight : Score) (a : Formula)

/-- The score of a document from those of the parts; a part that lacks the document scores zero. -/
def Formula.value (scores : List Score) : Formula → Score
  | part n => scores.getD n Score.zero
  | sum a b => (a.value scores).add (b.value scores)
  | max a b => if (a.value scores).le (b.value scores) then b.value scores else a.value scores
  | scaled w a => ⟨w.num * (a.value scores).num, w.den * (a.value scores).den,
      Nat.mul_pos w.pos (a.value scores).pos⟩

/-- The scores of one document in every part. -/
structure Scored where
  parts : List Score
  id : Nat

def combined (f : Formula) (rows : List Scored) : List Entry :=
  rows.map fun row => ⟨f.value row.parts, row.id⟩

/-- `text_index._page_candidates`: the documents that score at least as much as one of the first
`k`, so all that tie with the last of them. -/
def candidates (k : Nat) (rows : List Entry) : List Entry :=
  rows.filter fun e => (topk before k rows).any fun t => decide (t.score.le e.score)

theorem candidates_topk (k : Nat) (rows : List Entry) (once : Once rows) :
    topk before k (candidates k rows) = topk before k rows := by
  refine topk_superset before_linear k _ rows (before_tieless once) fun z m => ?_
  exact List.any_eq_true.mpr ⟨z, m, decide_eq_true (Int.le_refl _)⟩

/-- Sorting the candidates alone gives the start of what `rank` returns, whatever the formula. -/
theorem formula_page (f : Formula) (k : Nat) (rows : List Scored) (once : Once (combined f rows)) :
    topk before k (candidates k ((combined f rows).filter scoring)) = (rank (combined f rows)).take k :=
  candidates_topk k _ (once_filter scoring once)

/-- The documents of a ranking that pass a filter are the ranking of the documents that pass it. -/
theorem rank_filter (p : Entry → Bool) (rows : List Entry) (once : Once rows) :
    rank (rows.filter p) = (rank rows).filter p := by
  unfold rank
  rw [← sort_filter before_linear p _ (before_tieless (once_filter scoring once))]
  congr 1
  induction rows with
  | nil => rfl
  | cons e es ih =>
    cases a : p e <;> cases b : scoring e <;> simp [List.filter, a, b, ih once.2]

/-- One ranked subquery: its weight and the IDs of its rows, best first. -/
structure Leg where
  weight : Score
  rows : List Nat

/-- Weight / (constant + rank) for each row; `above` rows come before the first. -/
def reciprocal (constant : Nat) (weight : Score) : Nat → List Nat → List Entry
  | _, [] => []
  | above, id :: ids =>
    ⟨weight.over (constant + (above + 1)) (Nat.succ_pos _), id⟩ :: reciprocal constant weight (above + 1) ids

/-- Add one contribution to the table of scores, held by ascending ID. -/
def bump (table : List Entry) (e : Entry) : List Entry :=
  match table with
  | [] => [e]
  | f :: rest =>
    if e.id = f.id then ⟨f.score.add e.score, f.id⟩ :: rest
    else if e.id < f.id then e :: f :: rest
    else f :: bump rest e

def contributions (constant : Nat) (legs : List Leg) : List Entry :=
  union (legs.map fun leg => reciprocal constant leg.weight 0 leg.rows)

def table (constant : Nat) (legs : List Leg) : List Entry :=
  (contributions constant legs).foldl bump []

/-- Reciprocal rank fusion, before the page is cut. -/
def fuse (constant : Nat) (legs : List Leg) : List Entry := sort before (table constant legs)

theorem bump_same {e f : Entry} (rest : List Entry) (h : e.id = f.id) :
    bump (f :: rest) e = ⟨f.score.add e.score, f.id⟩ :: rest := by simp only [bump, h, if_true]

theorem bump_less {e f : Entry} (rest : List Entry) (h : e.id < f.id) :
    bump (f :: rest) e = e :: f :: rest := by
  simp only [bump, h, Nat.ne_of_lt h, if_true, if_false]

theorem bump_more {e f : Entry} (rest : List Entry) (h : f.id < e.id) :
    bump (f :: rest) e = f :: bump rest e := by
  simp only [bump, Nat.lt_asymm h, Nat.ne_of_gt h, if_false]

theorem bump_front (e f : Entry) (rest : List Entry) (above : ∀ g ∈ rest.head?, e.id < g.id ∧ f.id < g.id) :
    bump (e :: rest) f = bump (f :: rest) e := by
  have single : ∀ x : Entry, x = e ∨ x = f → bump rest x = x :: rest := by
    intro x h
    cases rest with
    | nil => rfl
    | cons g rest =>
      have := above g rfl
      rcases h with h | h <;> subst h
      · exact bump_less rest this.1
      · exact bump_less rest this.2
  rcases Nat.lt_trichotomy e.id f.id with c | c | c
  · rw [bump_more rest c, bump_less rest c, single f (Or.inr rfl)]
  · rw [bump_same rest c, bump_same rest c.symm, Score.add_comm, c]
  · rw [bump_less rest c, bump_more rest c, single e (Or.inl rfl)]

theorem bump_comm (t : List Entry) (e f : Entry) : bump (bump t e) f = bump (bump t f) e := by
  induction t with
  | nil => exact bump_front e f [] (by simp)
  | cons g rest ih =>
    rcases Nat.lt_trichotomy e.id g.id with a | a | a <;>
      rcases Nat.lt_trichotomy f.id g.id with b | b | b
    · rw [bump_less rest a, bump_less rest b]
      refine bump_front e f (g :: rest) ?_
      intro x h
      cases h
      exact ⟨a, b⟩
    · rw [bump_less rest a, bump_same rest b, bump_more _ (show e.id < f.id by omega), bump_same rest b]
      exact (bump_less (f := ⟨g.score.add f.score, g.id⟩) rest a).symm
    · rw [bump_less rest a, bump_more rest b, bump_more _ (Nat.lt_trans a b), bump_more rest b,
        bump_less _ a]
    · rw [bump_same rest a, bump_less rest b, bump_more _ (show f.id < e.id by omega), bump_same rest a]
      exact bump_less (f := ⟨g.score.add e.score, g.id⟩) rest b
    · rw [bump_same rest a, bump_same rest b]
      exact (bump_same (f := ⟨g.score.add e.score, g.id⟩) rest b).trans
        ((congrArg (fun s => Entry.mk s g.id :: rest) (Score.add_right_comm _ _ _)).trans
          (bump_same (f := ⟨g.score.add f.score, g.id⟩) rest a).symm)
    · rw [bump_same rest a, bump_more rest b, bump_same _ a]
      exact bump_more (f := ⟨g.score.add e.score, g.id⟩) rest b
    · rw [bump_more rest a, bump_less rest b, bump_less _ b, bump_more _ (Nat.lt_trans b a),
        bump_more rest a]
    · rw [bump_more rest a, bump_same rest b, bump_same _ b]
      exact (bump_more (f := ⟨g.score.add f.score, g.id⟩) rest a).symm
    · rw [bump_more rest a, bump_more rest b, bump_more _ a, bump_more _ b, ih]

/-- The table does not depend on the order in which the contributions are added. -/
theorem table_invariant {es fs : List Entry} (p : Perm es fs) (t : List Entry) :
    es.foldl bump t = fs.foldl bump t := by
  induction p generalizing t with
  | nil => rfl
  | cons e _ ih => exact ih (bump t e)
  | swap e f es => simp only [List.foldl, bump_comm t e f]
  | trans _ _ a b => exact (a t).trans (b t)

theorem union_perm {xs ys : List (List α)} (p : Perm xs ys) : Perm (union xs) (union ys) := by
  induction p with
  | nil => exact Perm.nil
  | cons x _ ih => exact Perm.append_left x ih
  | swap x y rest =>
    simp only [union]
    rw [← List.append_assoc, ← List.append_assoc]
    exact Perm.append_right _ (Perm.append_comm x y)
  | trans _ _ a b => exact Perm.trans a b

theorem map_perm {β : Type} (f : α → β) {xs ys : List α} (p : Perm xs ys) :
    Perm (xs.map f) (ys.map f) := by
  induction p with
  | nil => exact Perm.nil
  | cons x _ ih => exact Perm.cons (f x) ih
  | swap x y _ => exact Perm.swap (f x) (f y) _
  | trans _ _ a b => exact Perm.trans a b

/-- Reordering the subqueries, each with its weight, changes neither rows, order nor scores. -/
theorem fuse_invariant (constant : Nat) {legs others : List Leg} (p : Perm legs others) :
    fuse constant legs = fuse constant others := by
  unfold fuse table contributions
  rw [table_invariant (union_perm (map_perm _ p))]

/-- IDs strictly ascend. -/
def Keyed : List Entry → Prop
  | [] => True
  | e :: es => (∀ f ∈ es, e.id < f.id) ∧ Keyed es

theorem bump_ids {t : List Entry} {e g : Entry} (m : g ∈ bump t e) : g.id = e.id ∨ ∃ f ∈ t, g.id = f.id := by
  induction t with
  | nil => simp only [bump, List.mem_cons, List.not_mem_nil, or_false] at m; exact Or.inl (congrArg _ m)
  | cons f rest ih =>
    unfold bump at m
    split at m
    · cases List.mem_cons.mp m with
      | inl h => exact Or.inr ⟨f, List.mem_cons_self _ _, by rw [h]⟩
      | inr h => exact Or.inr ⟨g, List.mem_cons_of_mem _ h, rfl⟩
    · split at m
      · cases List.mem_cons.mp m with
        | inl h => exact Or.inl (congrArg _ h)
        | inr h => exact Or.inr ⟨g, h, rfl⟩
      · cases List.mem_cons.mp m with
        | inl h => exact Or.inr ⟨f, List.mem_cons_self _ _, by rw [h]⟩
        | inr h =>
          rcases ih h with h | ⟨x, hx, h⟩
          · exact Or.inl h
          · exact Or.inr ⟨x, List.mem_cons_of_mem _ hx, h⟩

theorem bump_keyed {t : List Entry} (e : Entry) (h : Keyed t) : Keyed (bump t e) := by
  induction t with
  | nil => exact ⟨by simp, trivial⟩
  | cons f rest ih =>
    unfold bump
    split
    · exact ⟨fun g m => h.1 g m, h.2⟩
    · split
      · rename_i l
        refine ⟨?_, h⟩
        intro g m
        cases List.mem_cons.mp m with
        | inl x => rw [x]; exact l
        | inr m => exact Nat.lt_trans l (h.1 g m)
      · refine ⟨?_, ih h.2⟩
        intro g m
        rcases bump_ids m with x | ⟨y, hy, x⟩
        · omega
        · rw [x]; exact h.1 y hy

theorem fold_keyed (es t : List Entry) (h : Keyed t) : Keyed (es.foldl bump t) := by
  induction es generalizing t with
  | nil => exact h
  | cons e _ ih => exact ih _ (bump_keyed e h)

theorem keyed_once {t : List Entry} (h : Keyed t) : Once t := by
  induction t with
  | nil => trivial
  | cons _ _ ih => exact ⟨fun f m => Nat.ne_of_gt (h.1 f m), ih h.2⟩

theorem table_once (constant : Nat) (legs : List Leg) : Once (table constant legs) :=
  keyed_once (fold_keyed _ [] trivial)

/-- Each document appears at most once in a fusion. -/
theorem fuse_once (constant : Nat) (legs : List Leg) : Once (fuse constant legs) :=
  once_perm (sort_perm before _) (table_once constant legs)

/-- A fusion is in the documented order. -/
theorem fuse_ascending (constant : Nat) (legs : List Leg) : Ascending before (fuse constant legs) :=
  sort_ascending before_linear _

theorem ascending_pair {le : α → α → Bool} {a b : α} (xs ys zs : List α)
    (h : Ascending le (xs ++ a :: ys ++ b :: zs)) : le a b = true := by
  induction xs with
  | nil => exact h.1 b (mem_append.mpr (Or.inr (List.mem_cons_self _ _)))
  | cons x xs ih => exact ih h.2

/-- Of two documents with equal scores the one with the smaller ID comes first. -/
theorem fuse_ties (constant : Nat) (legs : List Leg) (a b : Entry) (xs ys zs : List Entry)
    (shape : fuse constant legs = xs ++ a :: ys ++ b :: zs) (tie : a.score.same b.score) :
    a.id ≤ b.id := by
  have h := ascending_pair xs ys zs (shape ▸ fuse_ascending constant legs)
  simp only [before, decide_eq_true_eq] at h
  exact h.2 ((Score.same_iff _ _).mp tie).1

/-- Any other order of the table's entries sorts to the same fusion. -/
theorem fuse_table_order (constant : Nat) (legs : List Leg) (entries : List Entry)
    (p : Perm (table constant legs) entries) : sort before entries = fuse constant legs :=
  (sort_invariant before_linear p (before_tieless (table_once constant legs))).symm

def plus : Option Score → Option Score → Option Score
  | none, b => b
  | a, none => a
  | some a, some b => some (a.add b)

theorem plus_none (a : Option Score) : plus a none = a := by cases a <;> rfl

theorem none_plus (a : Option Score) : plus none a = a := by cases a <;> rfl

theorem plus_assoc (a b c : Option Score) : plus (plus a b) c = plus a (plus b c) := by
  cases a <;> cases b <;> cases c <;> simp [plus, Score.add_assoc]

/-- The sum of all contributions to one document, or none if no subquery returned it. -/
def total (id : Nat) : List Entry → Option Score
  | [] => none
  | e :: es => plus (if e.id = id then some e.score else none) (total id es)

theorem total_absent (id : Nat) (es : List Entry) (h : ∀ e ∈ es, id < e.id) : total id es = none := by
  induction es with
  | nil => rfl
  | cons e es ih =>
    have : ¬ e.id = id := by have := h e (List.mem_cons_self _ _); omega
    simp only [total, this, if_false, plus]
    exact ih fun f m => h f (List.mem_cons_of_mem _ m)

theorem total_bump (id : Nat) (t : List Entry) (e : Entry) (h : Keyed t) :
    total id (bump t e) = plus (total id t) (if e.id = id then some e.score else none) := by
  induction t with
  | nil => simp only [bump, total]; split <;> rfl
  | cons f rest ih =>
    unfold bump
    split
    · rename_i same
      by_cases mine : f.id = id
      · have : total id rest = none := total_absent id rest fun g m => mine ▸ h.1 g m
        simp only [total, mine, same.trans mine, this, if_true, plus]
      · have : ¬ e.id = id := same ▸ mine
        simp only [total, mine, this, if_false, plus]
        cases total id rest <;> rfl
    · split
      · rename_i l
        by_cases mine : e.id = id
        · have : total id (f :: rest) = none := total_absent id _ fun g m => by
            cases List.mem_cons.mp m with
            | inl x => rw [x, ← mine]; exact l
            | inr m => rw [← mine]; exact Nat.lt_trans l (h.1 g m)
          rw [this]
          simp only [total] at this ⊢
          rw [this]
          simp only [mine, if_true, plus]
        · simp only [total, mine, if_false, plus_none, none_plus]
      · simp only [total]
        rw [ih h.2, plus_assoc]

theorem total_table (id : Nat) (es t : List Entry) (h : Keyed t) :
    total id (es.foldl bump t) = plus (total id t) (total id es) := by
  induction es generalizing t with
  | nil => simp only [List.foldl, total]; cases total id t <;> rfl
  | cons e es ih =>
    simp only [List.foldl, total]
    rw [ih _ (bump_keyed e h), total_bump id t e h, plus_assoc]

theorem total_member (t : List Entry) (h : Keyed t) (id : Nat) (s : Score) :
    total id t = some s ↔ ⟨s, id⟩ ∈ t := by
  induction t with
  | nil => simp [total]
  | cons e es ih =>
    by_cases mine : e.id = id
    · have none := total_absent id es fun g m => mine ▸ h.1 g m
      simp only [total, mine, if_true, none, plus, List.mem_cons, Option.some.injEq]
      constructor
      · intro x; exact Or.inl (by rw [← x, ← mine])
      · rintro (x | x)
        · rw [← x]
        · exact absurd (h.1 _ x) (by simp [mine])
    · simp only [total, mine, if_false, plus, List.mem_cons, ih h.2]
      constructor
      · exact Or.inr
      · rintro (x | x)
        · exact absurd (by rw [← x]) mine
        · exact x

/-- A row of a fusion has exactly the sum of weight / (constant + rank) over the subqueries that
returned the document, and every document that a subquery returned is there. -/
theorem fuse_scores (constant : Nat) (legs : List Leg) (id : Nat) (s : Score) :
    ⟨s, id⟩ ∈ fuse constant legs ↔ total id (contributions constant legs) = some s := by
  unfold fuse table
  rw [← (sort_perm before _).mem, ← total_member _ (fold_keyed _ [] trivial),
    total_table id _ [] trivial, total, none_plus]

def page (offset limit : Nat) (ranked : List Entry) : List Entry := (ranked.drop offset).take limit

/-- A page of a fusion is part of its first `offset + limit` rows. -/
theorem page_topk (offset limit constant : Nat) (legs : List Leg) :
    page offset limit (fuse constant legs) =
      (topk before (offset + limit) (table constant legs)).drop offset := by
  unfold page topk fuse
  generalize sort before (table constant legs) = xs
  induction offset generalizing xs with
  | zero => simp
  | succ n ih =>
    cases xs with
    | nil => simp
    | cons x xs => rw [Nat.succ_add]; exact ih xs

instance : Inhabited Score := ⟨Score.zero⟩
instance : Inhabited Formula := ⟨.part 0⟩
instance : Inhabited Leg := ⟨⟨Score.zero, []⟩⟩

def parseScore (text : String) : Score :=
  match text.splitOn "/" with
  | [n, d] =>
    let den := d.toNat!
    if h : 0 < den then ⟨n.toInt!, den, h⟩ else panic! text
  | _ => panic! text

def parseEntries (text : String) : List Entry :=
  (text.splitOn " ").filterMap fun word =>
    match word.splitOn ":" with
    | [s, id] => some ⟨parseScore s, id.toNat!⟩
    | _ => none

def parseLeg (text : String) : Leg :=
  match text.splitOn ":" with
  | [w, ids] => ⟨parseScore w, ((ids.splitOn " ").filter (· ≠ "")).map String.toNat!⟩
  | _ => panic! text

/-- A formula in prefix notation: `+ a b`, `^ a b` for the maximum, `* weight a`, or a part. -/
partial def parseFormula : List String → Formula × List String
  | "+" :: rest => let (a, rest) := parseFormula rest; let (b, rest) := parseFormula rest; (.sum a b, rest)
  | "^" :: rest => let (a, rest) := parseFormula rest; let (b, rest) := parseFormula rest; (.max a b, rest)
  | "*" :: w :: rest => let (a, rest) := parseFormula rest; (.scaled (parseScore w) a, rest)
  | n :: rest => (.part n.toNat!, rest)
  | [] => panic! "a formula ends too early"

def parseScored (text : String) : List Scored :=
  (text.splitOn " ").filterMap fun word =>
    match word.splitOn ":" with
    | [scores, id] => some ⟨(scores.splitOn ",").map parseScore, id.toNat!⟩
    | _ => none

def render (rows : List Entry) : String :=
  " ".intercalate (rows.map fun e =>
    let g := Nat.gcd e.score.num.natAbs e.score.den
    s!"{e.score.num / (g : Int)}/{e.score.den / g}:{e.id}")

def answer (line : String) : String :=
  match line.splitOn "|" with
  | ["rank", k, rows] => render ((rank (parseEntries rows)).take k.toNat!)
  | ["formula", k, formula, accepted, rows] =>
    let rows := combined (parseFormula (formula.splitOn " ")).1 (parseScored rows)
    let ids := ((accepted.splitOn " ").filter (· ≠ "")).map String.toNat!
    let passes (e : Entry) := ids.contains e.id
    let page := render (topk before k.toNat! (candidates k.toNat! ((rows.filter passes).filter scoring)))
    if page == render (((rank rows).filter passes).take k.toNat!) then page else panic! line
  | ["near", k, rows] => render (topk nearer k.toNat! (parseEntries rows))
  | ["heap", k, rows] => render (bm25Page k.toNat! (parseEntries rows))
  | ["merge", k, batches] =>
    let cut := (batches.splitOn ";").map fun b => (parseEntries b).filter scoring
    let one := render (running before k.toNat! [] cut)
    let all := render (topk before k.toNat! (union (cut.map (topk before k.toNat!))))
    if one == all then one else panic! line
  | ["fuse", constant, offset, limit, legs] =>
    render (page offset.toNat! limit.toNat! (fuse constant.toNat! ((legs.splitOn ";").map parseLeg)))
  | _ => panic! line

end RankingMerge

/-- Answer the cases of a file, one line each. Without a file only the theorems are checked. -/
def main (args : List String) : IO Unit := do
  if let [path] := args then
    for line in ← IO.FS.lines path do
      IO.println (RankingMerge.answer line)
