import Lean

namespace OrderedWalk
variable {α : Type}

/-- Take documents to the front of a sorted list until `x` is in its place. -/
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

/-- A total preorder. -/
structure Preorder (le : α → α → Bool) : Prop where
  total : ∀ a b, le a b = true ∨ le b a = true
  trans : ∀ a b c, le a b = true → le b c = true → le a c = true

theorem Preorder.refl {le : α → α → Bool} (order : Preorder le) (a : α) : le a a = true := by
  cases order.total a a <;> assumption

theorem of_singleton {x y : α} (h : x ∈ [y]) : x = y := by simpa using h

theorem mem_append (x : α) (xs ys : List α) : x ∈ xs ++ ys ↔ x ∈ xs ∨ x ∈ ys := by
  induction xs with
  | nil => simp
  | cons y xs ih => simp only [List.cons_append, List.mem_cons, ih, or_assoc]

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

theorem insert_ascending (le : α → α → Bool) (order : Preorder le) (x : α) (xs : List α)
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
      | inr m => exact order.trans x y z first (h.1 z m)
    · rename_i later
      refine ⟨?_, ih h.2⟩
      intro z hz
      cases (mem_insert le x z ys).mp hz with
      | inl e =>
        rw [e]
        cases order.total x y with
        | inl l => exact absurd l later
        | inr r => exact r
      | inr m => exact h.1 z m

theorem sort_ascending (le : α → α → Bool) (order : Preorder le) (xs : List α) :
    Ascending le (sort le xs) := by
  induction xs with
  | nil => trivial
  | cons x xs ih => exact insert_ascending le order x _ ih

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

theorem length_insert (le : α → α → Bool) (x : α) (xs : List α) :
    (insert le x xs).length = xs.length + 1 := by
  induction xs with
  | nil => rfl
  | cons y ys ih => unfold insert; split <;> simp [ih]

theorem length_sort (le : α → α → Bool) (xs : List α) : (sort le xs).length = xs.length := by
  induction xs with
  | nil => rfl
  | cons x xs ih => simp [sort, length_insert, ih]

theorem filter_distinct (f : α → Bool) (xs : List α) (h : Distinct xs) :
    Distinct (xs.filter f) := by
  induction xs with
  | nil => trivial
  | cons x xs ih =>
    cases hf : f x <;> simp only [List.filter, hf]
    · exact ih h.2
    · exact ⟨fun m => h.1 (List.mem_filter.mp m).1, ih h.2⟩

theorem append_distinct (xs ys : List α) (hx : Distinct xs) (hy : Distinct ys)
    (apart : ∀ x ∈ xs, x ∉ ys) : Distinct (xs ++ ys) := by
  induction xs with
  | nil => exact hy
  | cons x xs ih =>
    refine ⟨?_, ih hx.2 (fun z m => apart z (List.mem_cons_of_mem _ m))⟩
    intro m
    cases (mem_append x xs ys).mp m with
    | inl m => exact hx.1 m
    | inr m => exact apart x (List.mem_cons_self _ _) m

theorem append_ascending (le : α → α → Bool) (xs ys : List α) (hx : Ascending le xs)
    (hy : Ascending le ys) (before : ∀ x ∈ xs, ∀ y ∈ ys, le x y = true) :
    Ascending le (xs ++ ys) := by
  induction xs with
  | nil => exact hy
  | cons x xs ih =>
    refine ⟨?_, ih hx.2 (fun z m => before z (List.mem_cons_of_mem _ m))⟩
    intro y m
    cases (mem_append y xs ys).mp m with
    | inl m => exact hx.1 y m
    | inr m => exact before x (List.mem_cons_self _ _) y m

/-- Two orders that agree on the documents of a list sort it alike. -/
theorem ascending_congr (le le' : α → α → Bool) (xs : List α) (h : Ascending le xs)
    (same : ∀ x ∈ xs, ∀ y ∈ xs, le x y = true → le' x y = true) : Ascending le' xs := by
  induction xs with
  | nil => trivial
  | cons x xs ih =>
    exact ⟨fun y m => same x (List.mem_cons_self _ _) y (List.mem_cons_of_mem _ m) (h.1 y m),
      ih h.2 (fun a ha b hb => same a (List.mem_cons_of_mem _ ha) b (List.mem_cons_of_mem _ hb))⟩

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

theorem length_take (n : Nat) (xs : List α) : (xs.take n).length = min n xs.length := by
  induction xs generalizing n with
  | nil => simp
  | cons x xs ih =>
    cases n with
    | zero => simp
    | succ n => simp only [List.take_cons_succ, List.length_cons, ih]; omega

theorem take_append (n : Nat) (xs ys : List α) :
    (xs ++ ys).take n = xs.take n ++ ys.take (n - xs.length) := by
  induction xs generalizing n with
  | nil => simp
  | cons x xs ih =>
    cases n with
    | zero => simp
    | succ n => simp [ih, Nat.succ_sub_succ]

theorem mem_take (n : Nat) (x : α) (xs : List α) (h : x ∈ xs.take n) : x ∈ xs := by
  induction xs generalizing n with
  | nil => simp at h
  | cons y ys ih =>
    cases n with
    | zero => simp at h
    | succ n =>
      cases List.mem_cons.mp h with
      | inl e => simp [e]
      | inr m => exact List.mem_cons_of_mem _ (ih n m)

theorem take_distinct (n : Nat) (xs : List α) (h : Distinct xs) : Distinct (xs.take n) := by
  induction xs generalizing n with
  | nil => simpa using h
  | cons x xs ih =>
    cases n with
    | zero => trivial
    | succ n => exact ⟨fun m => h.1 (mem_take n x xs m), ih n h.2⟩

theorem take_ascending (le : α → α → Bool) (n : Nat) (xs : List α) (h : Ascending le xs) :
    Ascending le (xs.take n) := by
  induction xs generalizing n with
  | nil => simpa using h
  | cons x xs ih =>
    cases n with
    | zero => trivial
    | succ n => exact ⟨fun y m => h.1 y (mem_take n y xs m), ih n h.2⟩

theorem drop_take (o k : Nat) (xs : List α) : (xs.take (o + k)).drop o = (xs.drop o).take k := by
  induction xs generalizing o with
  | nil => simp
  | cons x xs ih =>
    cases o with
    | zero => simp
    | succ o => simpa [Nat.succ_add] using ih o

/-- A string, ID or number as SQLite and Python compare it: element by element, a prefix first. A
    number is a list of one element. -/
abbrev Key := List Int

def keyLe : Key → Key → Bool
  | [], _ => true
  | _ :: _, [] => false
  | x :: xs, y :: ys => if x = y then keyLe xs ys else decide (x < y)

theorem keyLe_order : Preorder keyLe where
  total := by
    intro a
    induction a with
    | nil => intro b; simp [keyLe]
    | cons x xs ih =>
      intro b
      cases b with
      | nil => simp [keyLe]
      | cons y ys =>
        by_cases e : x = y
        · simpa [keyLe, e] using ih ys
        · have e' : ¬ y = x := fun h => e h.symm
          simp [keyLe, e, e']; omega
  trans := by
    intro a
    induction a with
    | nil => intro b c; simp [keyLe]
    | cons x xs ih =>
      intro b c
      cases b with
      | nil => simp [keyLe]
      | cons y ys =>
        cases c with
        | nil => simp [keyLe]
        | cons z zs =>
          by_cases e : x = y
          · by_cases e' : y = z
            · simpa [keyLe, e, e'] using ih ys zs
            · simp [keyLe, e, e']
          · by_cases e' : y = z
            · subst e'; simp [keyLe, e]; intro h _; exact h
            · simp only [keyLe, e, e', if_false, decide_eq_true_eq]
              intro h h'
              have : ¬ x = z := by omega
              simp [this]; omega

theorem keyLe_antisymm (a b : Key) (h : keyLe a b = true) (h' : keyLe b a = true) : a = b := by
  induction a generalizing b with
  | nil => cases b with
    | nil => rfl
    | cons y ys => simp [keyLe] at h'
  | cons x xs ih => cases b with
    | nil => simp [keyLe] at h
    | cons y ys =>
      by_cases e : x = y
      · subst e; simp [keyLe] at h h'; rw [ih ys h h']
      · have e' : ¬ y = x := fun h => e h.symm
        simp [keyLe, e, e'] at h h'; omega

/-- A missing value sorts below every value. -/
def valueLe : Option Key → Option Key → Bool
  | none, _ => true
  | some _, none => false
  | some x, some y => keyLe x y

/-- The order of a sort in one direction. -/
def before (descending : Bool) (x y : Option Key) : Bool :=
  if descending then valueLe y x else valueLe x y

theorem before_order (descending : Bool) : Preorder (before descending) := by
  have order : Preorder valueLe := by
    constructor
    · intro a b
      cases a <;> cases b <;> simp [valueLe]
      exact keyLe_order.total _ _
    · intro a b c
      cases a <;> cases b <;> cases c <;> simp [valueLe]
      exact keyLe_order.trans _ _ _
  cases descending with
  | false => exact ⟨order.total, order.trans⟩
  | true => exact ⟨fun a b => order.total b a, fun a b c h h' => order.trans c b a h' h⟩

theorem before_antisymm (descending : Bool) (x y : Option Key)
    (h : before descending x y = true) (h' : before descending y x = true) : x = y := by
  have anti : ∀ x y, valueLe x y = true → valueLe y x = true → x = y := by
    intro x y
    cases x <;> cases y <;> simp [valueLe]
    exact keyLe_antisymm _ _
  cases descending with
  | false => exact anti x y h h'
  | true => exact anti x y h' h

inductive Field where
  | a | b | id
deriving DecidableEq

/-- A document with two attributes that may be missing. -/
structure Doc where
  id : Key
  a : Option Key
  b : Option Key
deriving DecidableEq, Inhabited

def Doc.value (d : Doc) : Field → Option Key
  | .a => d.a
  | .b => d.b
  | .id => some d.id

def idLe (d e : Doc) : Bool := keyLe d.id e.id

/-- What `rank_by` means: compare by the first attribute, then by the next, at last by ascending ID. -/
def docLe : List (Field × Bool) → Doc → Doc → Bool
  | [], d, e => idLe d e
  | (f, w) :: rest, d, e =>
    if d.value f = e.value f then docLe rest d e else before w (d.value f) (e.value f)

/-- IDs are unique. -/
def Keyed (docs : List Doc) : Prop := ∀ d ∈ docs, ∀ e ∈ docs, d.id = e.id → d = e

theorem docLe_order (sorts : List (Field × Bool)) : Preorder (docLe sorts) := by
  induction sorts with
  | nil => exact ⟨fun _ _ => keyLe_order.total _ _, fun _ _ _ => keyLe_order.trans _ _ _⟩
  | cons s rest ih =>
    obtain ⟨f, w⟩ := s
    constructor
    · intro d e
      by_cases h : d.value f = e.value f
      · simpa [docLe, h] using ih.total d e
      · have h' : ¬ e.value f = d.value f := fun x => h x.symm
        simpa [docLe, h, h'] using (before_order w).total _ _
    · intro c d e
      by_cases h : c.value f = d.value f
      · by_cases h' : d.value f = e.value f
        · simpa [docLe, h, h'] using ih.trans c d e
        · simp [docLe, h, h']
      · by_cases h' : d.value f = e.value f
        · simp only [docLe, h, if_false]
          rw [← h']
          simp only [h, if_false]
          exact fun x _ => x
        · simp only [docLe, h, h', if_false]
          intro x y
          by_cases h'' : c.value f = e.value f
          · rw [h''] at x
            exact absurd (before_antisymm w _ _ y x) h'
          · simp only [h'', if_false]
            exact (before_order w).trans _ _ _ x y

theorem docLe_antisymm (sorts : List (Field × Bool)) (docs : List Doc) (keyed : Keyed docs)
    (d : Doc) (hd : d ∈ docs) (e : Doc) (he : e ∈ docs)
    (h : docLe sorts d e = true) (h' : docLe sorts e d = true) : d = e := by
  induction sorts with
  | nil => exact keyed d hd e he (keyLe_antisymm _ _ h h')
  | cons s rest ih =>
    obtain ⟨f, w⟩ := s
    by_cases x : d.value f = e.value f
    · simp only [docLe, x, if_true] at h h'
      exact ih h h'
    · have x' : ¬ e.value f = d.value f := fun y => x y.symm
      simp only [docLe, x, x', if_false] at h h'
      exact absurd (before_antisymm w _ _ h h') x

/-- Any list with the matching documents in the right order is the sorted list. -/
theorem sorted_unique (sorts : List (Field × Bool)) (docs xs : List Doc) (keyed : Keyed docs)
    (distinct : Distinct docs) (hx : Distinct xs) (ax : Ascending (docLe sorts) xs)
    (same : ∀ z, z ∈ xs ↔ z ∈ docs) : xs = sort (docLe sorts) docs :=
  ascending_unique (docLe sorts) xs _
    (fun a ha b hb => docLe_antisymm sorts docs keyed a ((same a).mp ha) b ((same b).mp hb))
    ax (sort_ascending _ (docLe_order sorts) _) hx (sort_distinct _ _ distinct)
    (fun z => by rw [mem_sort]; exact same z)

/-- heapq.nsmallest by ID. -/
def smallest (n : Nat) (docs : List Doc) : List Doc := (sort idLe docs).take n

/-- itertools.groupby: neighbours with the same value. -/
def groups (f : Field) : List Doc → List (List Doc)
  | [] => []
  | d :: rest =>
    match groups f rest with
    | (e :: g) :: gs => if d.value f = e.value f then (d :: e :: g) :: gs else [d] :: (e :: g) :: gs
    | gs => [d] :: gs

/-- The loop of Reader.first_keys: IDs of one group after the other until the page is full. -/
def collect (n : Nat) : List (List Doc) → List Doc
  | [] => []
  | g :: gs =>
    let found := smallest n g
    if found.length = n then found else found ++ collect (n - found.length) gs

/-- Reader.first_keys. `walk` has the entries as SQLite returns them, `absent` the documents without
    a value (none if the Span leaves them out), `allowed` the set of keys that may restrict both. -/
def firstKeys (f : Field) (descending : Bool) (n : Nat) (walk absent : List Doc)
    (allowed : Doc → Bool) : List Doc :=
  let valued := fun n => collect n ((groups f walk).map (List.filter allowed))
  let missing := fun n => smallest n (absent.filter allowed)
  if descending then
    let page := valued n
    page ++ missing (n - page.length)
  else
    let page := missing n
    if page.length < n then page ++ valued (n - page.length) else page

/-- What first_keys needs of SQLite: the entries come in the order of their values, ties in any order,
    and with `allowed` they are the matching documents that have a value; likewise for the others. -/
structure Walk (docs : List Doc) (accepts allowed : Doc → Bool) (f : Field) (descending : Bool)
    (walk absent : List Doc) : Prop where
  ordered : Ascending (fun d e => before descending (d.value f) (e.value f)) walk
  distinct : Distinct walk
  distinct_absent : Distinct absent
  valued : ∀ d, (d ∈ walk ∧ allowed d = true) ↔ d ∈ docs ∧ accepts d = true ∧ d.value f ≠ none
  missing : ∀ d, (d ∈ absent ∧ allowed d = true) ↔ d ∈ docs ∧ accepts d = true ∧ d.value f = none

theorem collect_take (n : Nat) (gs : List (List Doc)) :
    collect n gs = ((gs.map (sort idLe)).join).take n := by
  induction gs generalizing n with
  | nil => simp [collect]
  | cons g gs ih =>
    simp only [collect, smallest, List.map, List.join_cons, take_append, ih, length_take]
    split
    · rename_i full
      have : n - (sort idLe g).length = 0 := by omega
      simp [this]
    · rename_i more
      have : min n (sort idLe g).length = (sort idLe g).length := by omega
      rw [this]

/-- Each group has one value, and all later groups come strictly later. -/
def Grouped (f : Field) (descending : Bool) : List (List Doc) → Prop
  | [] => True
  | g :: gs =>
    (∀ d ∈ g, ∀ e ∈ g, d.value f = e.value f) ∧
    (∀ d ∈ g, ∀ h ∈ gs, ∀ e ∈ h,
      d.value f ≠ e.value f ∧ before descending (d.value f) (e.value f) = true) ∧
    Grouped f descending gs

theorem groups_join (f : Field) (xs : List Doc) : (groups f xs).join = xs := by
  induction xs with
  | nil => rfl
  | cons d rest ih =>
    unfold groups
    split
    · rename_i h
      rw [h] at ih
      split <;> simp_all
    · simp [ih]

theorem mem_join (x : α) (gs : List (List α)) : x ∈ gs.join ↔ ∃ g ∈ gs, x ∈ g := by
  induction gs with
  | nil => simp
  | cons g gs ih => simp [mem_append, ih]

theorem groups_head (f : Field) (e : Doc) (rest : List Doc) :
    ∃ g gs, groups f (e :: rest) = (e :: g) :: gs := by
  unfold groups
  split
  · split
    · exact ⟨_, _, rfl⟩
    · exact ⟨[], _, rfl⟩
  · exact ⟨[], _, rfl⟩

theorem groups_grouped (f : Field) (descending : Bool) (xs : List Doc)
    (h : Ascending (fun d e => before descending (d.value f) (e.value f)) xs) :
    Grouped f descending (groups f xs) := by
  induction xs with
  | nil => trivial
  | cons d rest ih =>
    have tail := ih h.2
    cases rest with
    | nil => simp [groups, Grouped]
    | cons e rest =>
      obtain ⟨g, gs, shape⟩ := groups_head f e rest
      have inside : ∀ x, x ∈ e :: rest ↔ x ∈ e :: g ∨ ∃ k ∈ gs, x ∈ k := by
        intro x
        have := groups_join f (e :: rest)
        rw [shape] at this
        rw [← this, List.join_cons, mem_append, mem_join]
      rw [shape] at tail
      have eq : groups f (d :: e :: rest) =
          if d.value f = e.value f then (d :: e :: g) :: gs else [d] :: (e :: g) :: gs := by
        rw [groups, shape]
      rw [eq]
      have self := List.mem_cons_self e g
      split
      · rename_i same
        refine ⟨?_, ?_, tail.2.2⟩
        · intro x hx y hy
          have value : ∀ z ∈ d :: e :: g, z.value f = e.value f := by
            intro z hz
            cases List.mem_cons.mp hz with
            | inl eq => rw [eq, same]
            | inr m => exact tail.1 z m e self
          rw [value x hx, value y hy]
        · intro x hx k hk y hy
          cases List.mem_cons.mp hx with
          | inl eq => rw [eq, same]; exact tail.2.1 e self k hk y hy
          | inr m => exact tail.2.1 x m k hk y hy
      · rename_i differ
        refine ⟨?_, ?_, tail⟩
        · intro x hx y hy
          rw [of_singleton hx, of_singleton hy]
        · intro x hx k hk y hy
          rw [of_singleton hx]
          have my : y ∈ e :: rest := by
            rw [inside]
            cases List.mem_cons.mp hk with
            | inl eq => rw [eq] at hy; exact Or.inl hy
            | inr m => exact Or.inr ⟨k, m, hy⟩
          refine ⟨?_, h.1 y my⟩
          intro same
          apply differ
          apply before_antisymm descending _ _ (h.1 e (List.mem_cons_self _ _))
          rw [same]
          cases List.mem_cons.mp my with
          | inl eq => rw [eq]; exact (before_order descending).refl _
          | inr m => exact h.2.1 y m

theorem grouped_map (f : Field) (descending : Bool) (change : List Doc → List Doc)
    (keeps : ∀ g, ∀ x ∈ change g, x ∈ g) (gs : List (List Doc)) (h : Grouped f descending gs) :
    Grouped f descending (gs.map change) := by
  induction gs with
  | nil => trivial
  | cons g gs ih =>
    refine ⟨fun d hd e he => h.1 d (keeps g d hd) e (keeps g e he), ?_, ih h.2.2⟩
    intro d hd k hk e he
    obtain ⟨k', mk, eq⟩ := List.mem_map.mp hk
    rw [← eq] at he
    exact h.2.1 d (keeps g d hd) k' mk e (keeps k' e he)

theorem idLe_order : Preorder idLe := docLe_order []

theorem grouped_ascending (f : Field) (descending : Bool) (gs : List (List Doc))
    (h : Grouped f descending gs) :
    Ascending (docLe [(f, descending)]) (gs.map (sort idLe)).join := by
  induction gs with
  | nil => trivial
  | cons g gs ih =>
    rw [List.map, List.join_cons]
    apply append_ascending _ _ _ _ (ih h.2.2)
    · intro d hd e he
      obtain ⟨k, mk, me⟩ := (mem_join e _).mp he
      obtain ⟨k', mk', eq⟩ := List.mem_map.mp mk
      rw [← eq, mem_sort] at me
      have := h.2.1 d ((mem_sort _ _ _).mp hd) k' mk' e me
      simp [docLe, this.1, this.2]
    · apply ascending_congr idLe _ _ (sort_ascending _ idLe_order _)
      intro x hx y hy le
      rw [mem_sort] at hx hy
      simpa [docLe, h.1 x hx y hy] using le

theorem join_filter (p : α → Bool) (gs : List (List α)) :
    (gs.map (List.filter p)).join = gs.join.filter p := by
  induction gs with
  | nil => rfl
  | cons g gs ih =>
    have append : ∀ xs ys : List α, (xs ++ ys).filter p = xs.filter p ++ ys.filter p := by
      intro xs ys
      induction xs with
      | nil => rfl
      | cons x xs ih => cases h : p x <;> simp [List.filter, h, ih]
    simp [append, ih]

theorem mem_join_sort (z : Doc) (gs : List (List Doc)) :
    z ∈ (gs.map (sort idLe)).join ↔ z ∈ gs.join := by
  induction gs with
  | nil => simp
  | cons g gs ih => simp [mem_append, mem_sort, ih]

theorem distinct_split (xs ys : List α) (h : Distinct (xs ++ ys)) :
    Distinct xs ∧ Distinct ys ∧ ∀ x ∈ xs, x ∉ ys := by
  induction xs with
  | nil => exact ⟨trivial, h, by simp⟩
  | cons x xs ih =>
    have rest := ih h.2
    have new : x ∉ xs ∧ x ∉ ys :=
      ⟨fun m => h.1 ((mem_append _ _ _).mpr (Or.inl m)), fun m => h.1 ((mem_append _ _ _).mpr (Or.inr m))⟩
    refine ⟨⟨new.1, rest.1⟩, rest.2.1, ?_⟩
    intro z m
    cases List.mem_cons.mp m with
    | inl e => rw [e]; exact new.2
    | inr m => exact rest.2.2 z m

theorem distinct_join_sort (gs : List (List Doc)) (h : Distinct gs.join) :
    Distinct (gs.map (sort idLe)).join := by
  induction gs with
  | nil => trivial
  | cons g gs ih =>
    have parts := distinct_split g gs.join h
    apply append_distinct _ _ (sort_distinct _ _ parts.1) (ih parts.2.1)
    intro x hx hy
    exact parts.2.2 x ((mem_sort _ _ _).mp hx) ((mem_join_sort x gs).mp hy)

/-- **Reader.first_keys is right**: whatever the order in which SQLite returns ties, it gives the first
    `n` matching documents of the sort, with missing values lowest and ties by ascending ID. -/
theorem firstKeys_correct (docs : List Doc) (accepts allowed : Doc → Bool) (f : Field)
    (descending : Bool) (n : Nat) (walk absent : List Doc) (keyed : Keyed docs)
    (distinct : Distinct docs) (h : Walk docs accepts allowed f descending walk absent) :
    firstKeys f descending n walk absent allowed =
      (sort (docLe [(f, descending)]) (docs.filter accepts)).take n := by
  let A := sort idLe (absent.filter allowed)
  let V := (((groups f walk).map (List.filter allowed)).map (sort idLe)).join
  have memA : ∀ z, z ∈ A ↔ z ∈ docs ∧ accepts z = true ∧ z.value f = none := by
    intro z
    rw [← h.missing z, mem_sort, List.mem_filter]
  have memV : ∀ z, z ∈ V ↔ z ∈ docs ∧ accepts z = true ∧ z.value f ≠ none := by
    intro z
    rw [← h.valued z, mem_join_sort, join_filter, groups_join, List.mem_filter]
  have ascV : Ascending (docLe [(f, descending)]) V :=
    grouped_ascending f descending _ (grouped_map f descending _
      (fun g x m => (List.mem_filter.mp m).1) _ (groups_grouped f descending walk h.ordered))
  have ascA : Ascending (docLe [(f, descending)]) A := by
    apply ascending_congr idLe _ _ (sort_ascending _ idLe_order _)
    intro x hx y hy le
    have ex := ((memA x).mp hx).2.2
    have ey := ((memA y).mp hy).2.2
    simpa [docLe, ex, ey] using le
  have disV : Distinct V := by
    apply distinct_join_sort
    rw [join_filter, groups_join]
    exact filter_distinct _ _ h.distinct
  have disA : Distinct A := sort_distinct _ _ (filter_distinct _ _ h.distinct_absent)
  have keyedM : Keyed (docs.filter accepts) := fun d hd e he =>
    keyed d (List.mem_filter.mp hd).1 e (List.mem_filter.mp he).1
  have disM := filter_distinct accepts docs distinct
  have size : A.length = (sort idLe (absent.filter allowed)).length := rfl
  have found : ∀ m, collect m ((groups f walk).map (List.filter allowed)) = V.take m :=
    fun m => collect_take m _
  cases descending with
  | true =>
    have whole : V ++ A = sort (docLe [(f, true)]) (docs.filter accepts) := by
      apply sorted_unique _ _ _ keyedM disM
      · apply append_distinct _ _ disV disA
        intro x hx hy
        exact ((memV x).mp hx).2.2 ((memA x).mp hy).2.2
      · apply append_ascending _ _ _ ascV ascA
        intro x hx y hy
        have ex := ((memV x).mp hx).2.2
        have ey := ((memA y).mp hy).2.2
        simp [docLe, ey, ex, before, valueLe]
      · intro z
        rw [mem_append, memV, memA, List.mem_filter]
        by_cases e : z.value f = none <;> simp [e]
    rw [← whole, take_append]
    simp only [firstKeys, found, smallest, if_true, length_take]
    congr 2
    omega
  | false =>
    have whole : A ++ V = sort (docLe [(f, false)]) (docs.filter accepts) := by
      apply sorted_unique _ _ _ keyedM disM
      · apply append_distinct _ _ disA disV
        intro x hx hy
        exact ((memV x).mp hy).2.2 ((memA x).mp hx).2.2
      · apply append_ascending _ _ _ ascA ascV
        intro x hx y hy
        have ex := ((memA x).mp hx).2.2
        have ey := ((memV y).mp hy).2.2
        have ey' : ¬ none = y.value f := fun e => ey e.symm
        simp [docLe, ex, ey', before, valueLe]
      · intro z
        rw [mem_append, memV, memA, List.mem_filter]
        by_cases e : z.value f = none <;> simp [e]
    rw [← whole, take_append]
    simp only [firstKeys, found, smallest, if_false, length_take]
    split
    · rename_i more
      congr 2
      omega
    · rename_i full
      have : n - A.length = 0 := by omega
      rw [this]
      simp

/-- walk.first_by_two: SQLite sorts the documents with a value of the first attribute by both, and
    those without by the second, each up to the number still needed. -/
def firstByTwo (f g : Field) (w w' : Bool) (n : Nat) (docs : List Doc) : List Doc :=
  let valued := fun n => (sort (docLe [(f, w), (g, w')]) (docs.filter (fun d => (d.value f).isSome))).take n
  let absent := fun n => (sort (docLe [(g, w')]) (docs.filter (fun d => (d.value f).isNone))).take n
  let parts := if w then (valued, absent) else (absent, valued)
  let page := if 0 < n then parts.1 n else []
  if page.length < n then page ++ parts.2 (n - page.length) else page

/-- **walk.first_by_two is right**: its two statements give the first `n` documents of the sort by both
    attributes, then by ascending ID. -/
theorem firstByTwo_correct (docs : List Doc) (f g : Field) (w w' : Bool) (n : Nat)
    (keyed : Keyed docs) (distinct : Distinct docs) :
    firstByTwo f g w w' n docs = (sort (docLe [(f, w), (g, w')]) docs).take n := by
  let V := sort (docLe [(f, w), (g, w')]) (docs.filter (fun d => (d.value f).isSome))
  let A := sort (docLe [(g, w')]) (docs.filter (fun d => (d.value f).isNone))
  have memV : ∀ z, z ∈ V ↔ z ∈ docs ∧ z.value f ≠ none := by
    intro z
    rw [mem_sort, List.mem_filter]
    cases z.value f <;> simp
  have memA : ∀ z, z ∈ A ↔ z ∈ docs ∧ z.value f = none := by
    intro z
    rw [mem_sort, List.mem_filter]
    cases z.value f <;> simp
  have ascV : Ascending (docLe [(f, w), (g, w')]) V := sort_ascending _ (docLe_order _) _
  have ascA : Ascending (docLe [(f, w), (g, w')]) A := by
    apply ascending_congr (docLe [(g, w')]) _ _ (sort_ascending _ (docLe_order _) _)
    intro x hx y hy le
    have ex := ((memA x).mp hx).2
    have ey := ((memA y).mp hy).2
    rw [docLe, ex, ey]
    simpa using le
  have disV : Distinct V := sort_distinct _ _ (filter_distinct _ _ distinct)
  have disA : Distinct A := sort_distinct _ _ (filter_distinct _ _ distinct)
  have join : ∀ X Y : List Doc,
      (let page := if 0 < n then X.take n else []
       if page.length < n then page ++ Y.take (n - page.length) else page) = (X ++ Y).take n := by
    intro X Y
    rw [take_append]
    cases n with
    | zero => simp
    | succ n =>
      simp only [Nat.zero_lt_succ, if_true, length_take]
      split
      · congr 2
        omega
      · have : n + 1 - X.length = 0 := by omega
        simp [this]
  cases w with
  | true =>
    have whole : V ++ A = sort (docLe [(f, true), (g, w')]) docs := by
      apply sorted_unique _ _ _ keyed distinct
      · apply append_distinct _ _ disV disA
        intro x hx hy
        exact ((memV x).mp hx).2 ((memA x).mp hy).2
      · apply append_ascending _ _ _ ascV ascA
        intro x hx y hy
        have ex := ((memV x).mp hx).2
        have ey := ((memA y).mp hy).2
        rw [docLe, ey]
        simp [ex, before, valueLe]
      · intro z
        rw [mem_append, memV, memA]
        by_cases e : z.value f = none <;> simp [e]
    rw [← whole]
    exact join V A
  | false =>
    have whole : A ++ V = sort (docLe [(f, false), (g, w')]) docs := by
      apply sorted_unique _ _ _ keyed distinct
      · apply append_distinct _ _ disA disV
        intro x hx hy
        exact ((memV x).mp hy).2 ((memA x).mp hx).2
      · apply append_ascending _ _ _ ascA ascV
        intro x hx y hy
        have ex := ((memA x).mp hx).2
        have ey := ((memV y).mp hy).2
        have ey' : ¬ none = y.value f := fun e => ey e.symm
        rw [docLe, ex]
        simp [ey', before, valueLe]
      · intro z
        rw [mem_append, memV, memA]
        by_cases e : z.value f = none <;> simp [e]
    rw [← whole]
    exact join A V

/-- **A sort by two attributes is the lexicographic order**: strictly earlier by the first; or equal
    there and strictly earlier by the second; or equal in both and the smaller ID. -/
theorem two_keys_lexicographic (f g : Field) (w w' : Bool) (d e : Doc) :
    docLe [(f, w), (g, w')] d e = true ↔
      (d.value f ≠ e.value f ∧ before w (d.value f) (e.value f) = true) ∨
      (d.value f = e.value f ∧ d.value g ≠ e.value g ∧ before w' (d.value g) (e.value g) = true) ∨
      (d.value f = e.value f ∧ d.value g = e.value g ∧ keyLe d.id e.id = true) := by
  by_cases h : d.value f = e.value f <;> by_cases h' : d.value g = e.value g <;>
    simp [docLe, idLe, h, h']

/-- The page that a request asks for. -/
def page (offset limit : Nat) (sorted : List α) : List α := (sorted.drop offset).take limit

/-- **The page is right although the engine sorts again**: the source hands over the documents of
    first_keys(offset + limit) in another order, and the engine sorts them and takes the page. -/
theorem page_of_first (sorts : List (Field × Bool)) (docs rows : List Doc) (o k : Nat)
    (keyed : Keyed docs) (distinct : Distinct docs) (rows_distinct : Distinct rows)
    (same : ∀ z, z ∈ rows ↔ z ∈ (sort (docLe sorts) docs).take (o + k)) :
    page o k (sort (docLe sorts) rows) = page o k (sort (docLe sorts) docs) := by
  have inside : ∀ z ∈ rows, z ∈ docs := fun z m =>
    (mem_sort _ _ _).mp (mem_take _ _ _ ((same z).mp m))
  have : (sort (docLe sorts) docs).take (o + k) = sort (docLe sorts) rows := by
    apply sorted_unique _ _ _ (fun d hd e he => keyed d (inside d hd) e (inside e he)) rows_distinct
    · exact take_distinct _ _ (sort_distinct _ _ distinct)
    · exact take_ascending _ _ _ (sort_ascending _ (docLe_order _) _)
    · exact fun z => (same z).symm
  rw [← this, page, drop_take, page, List.take_length_le]
  rw [length_take]
  omega

/-- The first `m` pages of `k` rows, one after the other. -/
def pages (k : Nat) (sorted : List α) : Nat → List α
  | 0 => []
  | m+1 => pages k sorted m ++ page (m * k) k sorted

theorem pages_take (k : Nat) (sorted : List α) (m : Nat) :
    pages k sorted m = sorted.take (m * k) := by
  induction m with
  | zero => simp [pages]
  | succ m ih =>
    have split : ∀ o (xs : List α), xs.take (o + k) = xs.take o ++ (xs.drop o).take k := by
      intro o xs
      induction xs generalizing o with
      | nil => simp
      | cons x xs ih =>
        cases o with
        | zero => simp
        | succ o => simp [Nat.succ_add, ih]
    rw [pages, ih, page, Nat.succ_mul, split]

/-- **Paging loses and repeats nothing**: the pages from offset 0 on make up the sorted list. -/
theorem pages_concat (k : Nat) (sorted : List α) (m : Nat) (enough : sorted.length ≤ m * k) :
    pages k sorted m = sorted := by
  rw [pages_take, List.take_length_le enough]

inductive Op where
  | lt | lte | gt | gte
deriving DecidableEq

def Op.holds : Op → Key → Key → Bool
  | .lt, x, y => !keyLe y x
  | .lte, x, y => keyLe x y
  | .gt, x, y => !keyLe x y
  | .gte, x, y => keyLe y x

/-- Whether a missing value satisfies the comparison: null sorts below every value. -/
def Op.missing : Op → Bool
  | .lt | .lte => true
  | .gt | .gte => false

/-- A filter. `ranged` tells an equality that is read as a Span, one of floats or datetimes, from one
    that the postings answer. -/
inductive Expr where
  | always
  | never
  | compare (f : Field) (op : Op) (operand : Key)
  | among (f : Field) (ranged : Bool) (operands : List (Option Key))
  | not (e : Expr)
  | and (l r : Expr)
  | or (l r : Expr)

def Expr.accepts (d : Doc) : Expr → Bool
  | .always => true
  | .never => false
  | .compare f op operand =>
    match d.value f with
    | none => op.missing
    | some v => op.holds v operand
  | .among f _ operands => decide (d.value f ∈ operands)
  | .not e => !e.accepts d
  | .and l r => l.accepts d && r.accepts d
  | .or l r => l.accepts d || r.accepts d

/-- One condition of an ordered.Span: a comparison, or IN with the operands that are not null. -/
inductive Condition where
  | compare (op : Op) (operand : Key)
  | among (operands : List (Option Key))

def Condition.holds (v : Key) : Condition → Bool
  | .compare op operand => op.holds v operand
  | .among operands => decide (some v ∈ operands)

/-- ordered.Span: the documents whose value satisfies all of `conditions`. -/
structure Span where
  conditions : List Condition
  missing : Bool

def Span.holds (s : Span) : Option Key → Bool
  | none => s.missing
  | some v => s.conditions.all (fun c => c.holds v)

def Span.both (s t : Span) : Span := ⟨s.conditions ++ t.conditions, s.missing && t.missing⟩

/-- Reader.spans for one attribute: the comparisons in a conjunction, as one Span. -/
def Expr.span (f : Field) : Expr → Span
  | .compare g op operand => if g = f then ⟨[.compare op operand], op.missing⟩ else ⟨[], true⟩
  | .among g ranged operands =>
    if g = f ∧ ranged = true then ⟨[.among operands], decide (none ∈ operands)⟩ else ⟨[], true⟩
  | .and l r => (l.span f).both (r.span f)
  | _ => ⟨[], true⟩

theorem both_holds (s t : Span) (v : Option Key) :
    (s.both t).holds v = (s.holds v && t.holds v) := by
  cases v with
  | none => rfl
  | some v =>
    simp only [Span.holds, Span.both]
    induction s.conditions with
    | nil => simp
    | cons c cs ih => simp [ih, Bool.and_assoc]

/-- **No matching document is outside the Span** that a walk under a filter is restricted to. -/
theorem span_superset (f : Field) (e : Expr) (d : Doc) (h : e.accepts d = true) :
    (e.span f).holds (d.value f) = true := by
  induction e with
  | compare g op operand =>
    unfold Expr.span
    split
    · rename_i same
      subst same
      simp only [Expr.accepts] at h
      cases v : d.value g <;> simp_all [Span.holds, Condition.holds]
    · cases d.value f <;> simp [Span.holds]
  | among g ranged operands =>
    unfold Expr.span
    split
    · rename_i same
      obtain ⟨same, _⟩ := same
      subst same
      simp only [Expr.accepts] at h
      cases v : d.value g <;> simp_all [Span.holds, Condition.holds]
    · cases d.value f <;> simp [Span.holds]
  | and l r il ir =>
    simp only [Expr.accepts, Bool.and_eq_true] at h
    rw [Expr.span, both_holds, il h.1, ir h.2]
    rfl
  | _ => cases d.value f <;> simp [Expr.span, Span.holds]

/-- Whether a filter only compares the one attribute, or looks it up in the ordered index, so that Reader.single answers it alone. -/
def Expr.only (f : Field) : Expr → Bool
  | .always => true
  | .compare g _ _ => decide (g = f)
  | .among g ranged _ => decide (g = f) && ranged
  | .and l r => l.only f && r.only f
  | _ => false

/-- **A filter that is one Span** matches precisely the documents of the Span, also where the value is
    missing: the intersection of two ranges leaves out a missing value if one of them does. -/
theorem span_exact (f : Field) (e : Expr) (only : e.only f = true) (d : Doc) :
    (e.span f).holds (d.value f) = e.accepts d := by
  induction e with
  | always => cases d.value f <;> simp [Expr.span, Span.holds, Expr.accepts]
  | compare g op operand =>
    have same : g = f := by simpa [Expr.only] using only
    subst same
    cases v : d.value g <;> simp [Expr.span, Span.holds, Condition.holds, Expr.accepts, v]
  | among g ranged operands =>
    have same : g = f ∧ ranged = true := by simpa [Expr.only] using only
    obtain ⟨same, yes⟩ := same
    subst same
    subst yes
    cases v : d.value g <;> simp [Expr.span, Span.holds, Condition.holds, Expr.accepts, v]
  | and l r il ir =>
    simp only [Expr.only, Bool.and_eq_true] at only
    rw [Expr.span, both_holds, il only.1, ir only.2, Expr.accepts]
  | _ => simp [Expr.only] at only

/-- The entries that a Span selects, in the order that sorting them by value alone may give: here ties
    are in the order of `docs`. -/
def entries (s : Span) (f : Field) (descending : Bool) (docs : List Doc) : List Doc :=
  sort (fun d e => before descending (d.value f) (e.value f))
    (docs.filter (fun d => (d.value f).isSome && s.holds (d.value f)))

/-- The documents without a value, if the Span includes them. -/
def absences (s : Span) (f : Field) (docs : List Doc) : List Doc :=
  if s.missing then docs.filter (fun d => (d.value f).isNone) else []

/-- **Entries of a Span meet the needs of first_keys** if the Span has all matches, and `allowed` drops
    the others. -/
theorem span_walk (docs : List Doc) (accepts allowed : Doc → Bool) (s : Span) (f : Field)
    (descending : Bool) (distinct : Distinct docs)
    (exact : ∀ d ∈ docs, accepts d = (s.holds (d.value f) && allowed d)) :
    Walk docs accepts allowed f descending (entries s f descending docs) (absences s f docs) where
  ordered := by
    apply sort_ascending
    exact ⟨fun _ _ => (before_order _).total _ _, fun _ _ _ => (before_order _).trans _ _ _⟩
  distinct := sort_distinct _ _ (filter_distinct _ _ distinct)
  distinct_absent := by
    unfold absences
    split
    · exact filter_distinct _ _ distinct
    · trivial
  valued := by
    intro d
    rw [entries, mem_sort, List.mem_filter]
    constructor
    · rintro ⟨⟨m, h⟩, a⟩
      simp only [Bool.and_eq_true] at h
      refine ⟨m, by rw [exact d m, h.2, a]; rfl, ?_⟩
      intro e
      rw [e] at h
      simp at h
    · rintro ⟨m, h, v⟩
      rw [exact d m, Bool.and_eq_true] at h
      refine ⟨⟨m, ?_⟩, h.2⟩
      rw [h.1]
      cases e : d.value f with
      | none => exact absurd e v
      | some _ => rfl
  missing := by
    intro d
    unfold absences
    constructor
    · rintro ⟨m, a⟩
      split at m
      · rename_i holds
        have m := List.mem_filter.mp m
        have e : d.value f = none := by
          cases e : d.value f with
          | none => rfl
          | some _ => rw [e] at m; simp at m
        exact ⟨m.1, by rw [exact d m.1, e, a]; simp [Span.holds, holds], e⟩
      · simp at m
    · rintro ⟨m, h, e⟩
      rw [exact d m, e, Bool.and_eq_true] at h
      have holds : s.missing = true := h.1
      exact ⟨by simp [holds, List.mem_filter, m, e], h.2⟩

/-- **A filtered walk gives the sorted matches**: the documents that a filter accepts, read through the
    Span of the filter and tested one by one. -/
theorem filtered_walk (docs : List Doc) (e : Expr) (f : Field) (descending : Bool) (n : Nat)
    (keyed : Keyed docs) (distinct : Distinct docs) :
    firstKeys f descending n (entries (e.span f) f descending docs) (absences (e.span f) f docs)
        (fun d => e.accepts d) =
      (sort (docLe [(f, descending)]) (docs.filter (fun d => e.accepts d))).take n := by
  apply firstKeys_correct _ _ _ _ _ _ _ _ keyed distinct
  apply span_walk _ _ _ _ _ _ distinct
  intro d _
  cases h : e.accepts d with
  | false => simp
  | true => simp [span_superset f e d h]

/-- Decide `Walk` for the entries that SQLite returned. -/
def ascends (le : α → α → Bool) : List α → Bool
  | [] => true
  | x :: xs => xs.all (le x) && ascends le xs

def distinctB [DecidableEq α] : List α → Bool
  | [] => true
  | x :: xs => !decide (x ∈ xs) && distinctB xs

def walkOk (docs : List Doc) (accepts allowed : Doc → Bool) (f : Field) (descending : Bool)
    (walk absent : List Doc) : Bool :=
  ascends (fun d e => before descending (d.value f) (e.value f)) walk &&
  distinctB walk && distinctB absent &&
  (walk.all (fun d => decide (d ∈ docs) && (d.value f).isSome && (!allowed d || accepts d)) &&
   absent.all (fun d => decide (d ∈ docs) && (d.value f).isNone && (!allowed d || accepts d)) &&
   docs.all (fun d => !accepts d || (allowed d &&
     if (d.value f).isSome then decide (d ∈ walk) else decide (d ∈ absent))))

theorem ascends_spec (le : α → α → Bool) (xs : List α) (h : ascends le xs = true) :
    Ascending le xs := by
  induction xs with
  | nil => trivial
  | cons x xs ih =>
    simp only [ascends, Bool.and_eq_true, List.all_eq_true] at h
    exact ⟨h.1, ih h.2⟩

theorem distinctB_spec [DecidableEq α] (xs : List α) (h : distinctB xs = true) : Distinct xs := by
  induction xs with
  | nil => trivial
  | cons x xs ih =>
    simp only [distinctB, Bool.and_eq_true] at h
    exact ⟨by simpa using h.1, ih h.2⟩

theorem walkOk_spec (docs : List Doc) (accepts allowed : Doc → Bool) (f : Field) (descending : Bool)
    (walk absent : List Doc) (h : walkOk docs accepts allowed f descending walk absent = true) :
    Walk docs accepts allowed f descending walk absent := by
  simp only [walkOk, Bool.and_eq_true, List.all_eq_true] at h
  obtain ⟨⟨⟨asc, dw⟩, da⟩, ⟨inw, ina⟩, all⟩ := h
  refine ⟨ascends_spec _ _ asc, distinctB_spec _ dw, distinctB_spec _ da, ?_, ?_⟩
  · intro d
    constructor
    · rintro ⟨m, a⟩
      have ⟨⟨m', v⟩, ok⟩ := inw d m
      refine ⟨by simpa using m', by simpa [a] using ok, ?_⟩
      intro e
      rw [e] at v
      simp at v
    · rintro ⟨m, ok, v⟩
      have := all d m
      cases e : d.value f with
      | none => exact absurd e v
      | some _ => simp [ok, e] at this; exact ⟨this.2, this.1⟩
  · intro d
    constructor
    · rintro ⟨m, a⟩
      have ⟨⟨m', v⟩, ok⟩ := ina d m
      refine ⟨by simpa using m', by simpa [a] using ok, ?_⟩
      cases e : d.value f with
      | none => rfl
      | some _ => rw [e] at v; simp at v
    · rintro ⟨m, ok, e⟩
      have := all d m
      simp [ok, e] at this
      exact ⟨this.2, this.1⟩

/-- **A recorded run of the product is right** if `walkOk` accepts its entries: `main` prints both. -/
theorem recorded_walk (docs : List Doc) (accepts allowed : Doc → Bool) (f : Field)
    (descending : Bool) (n : Nat) (walk absent : List Doc) (keyed : Keyed docs)
    (distinct : Distinct docs) (h : walkOk docs accepts allowed f descending walk absent = true) :
    firstKeys f descending n walk absent allowed =
      (sort (docLe [(f, descending)]) (docs.filter accepts)).take n :=
  firstKeys_correct docs accepts allowed f descending n walk absent keyed distinct
    (walkOk_spec docs accepts allowed f descending walk absent h)

/-- **Unique IDs are enough** for what the theorems ask of a namespace. `main` checks them. -/
theorem unique_ids (docs : List Doc) (h : distinctB (docs.map Doc.id) = true) :
    Keyed docs ∧ Distinct docs := by
  have unique := distinctB_spec _ h
  clear h
  induction docs with
  | nil => exact ⟨fun _ m => absurd m (List.not_mem_nil _), trivial⟩
  | cons d rest ih =>
    have tail := ih unique.2
    have new : ∀ e ∈ rest, d.id ≠ e.id := fun e m same =>
      unique.1 (by rw [same]; exact List.mem_map_of_mem _ m)
    refine ⟨?_, fun m => new d m rfl, tail.2⟩
    intro x hx y hy same
    cases List.mem_cons.mp hx with
    | inl ex =>
      cases List.mem_cons.mp hy with
      | inl ey => rw [ex, ey]
      | inr my => rw [ex] at same; exact absurd same (new y my)
    | inr mx =>
      cases List.mem_cons.mp hy with
      | inl ey => rw [ey] at same; exact absurd same.symm (new x mx)
      | inr my => exact tail.1 x mx y my same

/-- **A filtered sort by two attributes** gives the first documents of the sorted matches. -/
theorem filtered_two_keys (docs : List Doc) (e : Expr) (f g : Field) (w w' : Bool) (n : Nat)
    (keyed : Keyed docs) (distinct : Distinct docs) :
    firstByTwo f g w w' n (docs.filter (fun d => e.accepts d)) =
      (sort (docLe [(f, w), (g, w')]) (docs.filter (fun d => e.accepts d))).take n :=
  firstByTwo_correct _ _ _ _ _ _
    (fun d hd e he => keyed d (List.mem_filter.mp hd).1 e (List.mem_filter.mp he).1)
    (filter_distinct _ _ distinct)

/-- The `k` decimal digits of a number, with leading zeros. -/
def digits : Nat → Nat → Key
  | 0, _ => []
  | k+1, n => Int.ofNat (n / 10 ^ k) :: digits k (n % 10 ^ k)

theorem length_digits (k n : Nat) : (digits k n).length = k := by
  induction k generalizing n with
  | zero => rfl
  | succ k ih => simp [digits, ih]

theorem digits_order (k m n : Nat) (hm : m < 10 ^ k) (hn : n < 10 ^ k) :
    keyLe (digits k m) (digits k n) = decide (m ≤ n) := by
  induction k generalizing m n with
  | zero =>
    have : m = 0 := by simp at hm; omega
    subst this
    simp [digits, keyLe]
  | succ k ih =>
    have pos : 0 < 10 ^ k := Nat.pos_pow_of_pos k (by decide)
    have em := Nat.div_add_mod m (10 ^ k)
    have en := Nat.div_add_mod n (10 ^ k)
    have lm := Nat.mod_lt m pos
    have ln := Nat.mod_lt n pos
    simp only [digits, keyLe]
    by_cases e : m / 10 ^ k = n / 10 ^ k
    · simp only [e, if_true, ih _ _ lm ln]
      rw [e] at em
      congr 1
      apply propext
      omega
    · have e' : ¬ Int.ofNat (m / 10 ^ k) = Int.ofNat (n / 10 ^ k) := fun h => e (Int.ofNat.inj h)
      simp only [e', if_false]
      congr 1
      apply propext
      constructor
      · intro h
        have h : m / 10 ^ k < n / 10 ^ k := Int.ofNat_lt.mp h
        have := Nat.mul_le_mul_left (10 ^ k) h
        rw [Nat.mul_succ] at this
        omega
      · intro h
        apply Int.ofNat_lt.mpr
        apply Nat.lt_of_not_le
        intro h'
        have := Nat.mul_le_mul_left (10 ^ k) (Nat.lt_of_le_of_ne h' (fun h => e h.symm))
        rw [Nat.mul_succ] at this
        omega

/-- A value in SQLite: every integer sorts before every text. -/
inductive Stored where
  | integer (n : Int)
  | text (characters : Key)

def Stored.le : Stored → Stored → Bool
  | .integer m, .integer n => decide (m ≤ n)
  | .integer _, .text _ => true
  | .text _, .integer _ => false
  | .text s, .text t => keyLe s t

/-- ordered.sortable for a uint. -/
def sortable (n : Nat) : Stored :=
  if n < 2 ^ 63 then .integer n else .text (digits 20 n)

/-- **SQLite sorts the entries of a uint by value**, also beyond its signed integers. -/
theorem sortable_order (m n : Nat) (hm : m < 2 ^ 64) (hn : n < 2 ^ 64) :
    (sortable m).le (sortable n) = decide (m ≤ n) := by
  unfold sortable
  split <;> split <;> simp only [Stored.le]
  · congr 1
    apply propext
    exact Int.ofNat_le
  · exact (decide_eq_true (by omega)).symm
  · exact (decide_eq_false (by omega)).symm
  · exact digits_order 20 m n (by omega) (by omega)

/-- The order `length(key), key` of walk.first_by_two. -/
def shortLe (s t : Key) : Bool :=
  if s.length = t.length then keyLe s t else decide (s.length < t.length)

/-- **Decimal IDs sorted by length and then as text are sorted by value.** `m` has `p + 1` digits and
    `n` has `q + 1`, without leading zeros. -/
theorem decimal_order (m n p q : Nat) (hm : m < 10 ^ (p + 1)) (hn : n < 10 ^ (q + 1))
    (lm : p = 0 ∨ 10 ^ p ≤ m) (ln : q = 0 ∨ 10 ^ q ≤ n) :
    shortLe (digits (p + 1) m) (digits (q + 1) n) = decide (m ≤ n) := by
  unfold shortLe
  simp only [length_digits]
  split
  · rename_i same
    have : p = q := by omega
    subst this
    exact digits_order _ m n hm hn
  · congr 1
    apply propext
    constructor
    · intro h
      have := Nat.pow_le_pow_right (n := 10) (by decide) (show p + 1 ≤ q by omega)
      omega
    · intro h
      apply Nat.lt_of_not_le
      intro h'
      have := Nat.pow_le_pow_right (n := 10) (by decide) (show q + 1 ≤ p by omega)
      omega

/-- ordered._cut: the first characters that take more than `limit` bytes, or the whole text. -/
def cut (size : Int → Nat) (limit : Nat) : Key → Key
  | [] => []
  | c :: rest => c :: if limit < size c then [] else cut size (limit - size c) rest

def bytes (size : Int → Nat) : Key → Nat
  | [] => 0
  | c :: rest => size c + bytes size rest

/-- **A cut text compares like the whole one** with every operand of at most `limit` bytes. -/
theorem cut_compares (size : Int → Nat) (limit : Nat) (text operand : Key)
    (fits : bytes size operand ≤ limit) :
    keyLe (cut size limit text) operand = keyLe text operand ∧
    keyLe operand (cut size limit text) = keyLe operand text := by
  induction text generalizing limit operand with
  | nil => exact ⟨rfl, rfl⟩
  | cons c rest ih =>
    cases operand with
    | nil => exact ⟨rfl, rfl⟩
    | cons d ds =>
      simp only [bytes] at fits
      simp only [cut, keyLe]
      by_cases same : c = d
      · subst same
        have short : ¬ limit < size c := by omega
        simp only [short, if_true, if_false]
        exact ih (limit - size c) ds (by omega)
      · have other : ¬ d = c := fun e => same e.symm
        simp [same, other]

theorem keyLe_prefix (first rest : Key) : keyLe first (first ++ rest) = true := by
  induction first with
  | nil => simp [keyLe]
  | cons c cs ih => simp [keyLe, ih]

/-- **Texts with a common beginning lie in one range** of the ordered index: from `first ++ [c]` on and
    below `first ++ [next]`, whatever character above `c` ordered.after puts in its place. -/
theorem prefix_range (first rest : Key) (c next : Int) (above : c < next) :
    keyLe (first ++ [c]) (first ++ c :: rest) = true ∧
    keyLe (first ++ [next]) (first ++ c :: rest) = false := by
  constructor
  · simpa using keyLe_prefix (first ++ [c]) rest
  · induction first with
    | nil =>
      have other : ¬ next = c := by omega
      have below : ¬ next < c := by omega
      simp [keyLe, other, below]
    | cons d ds ih => simpa [keyLe] using ih

/-- ordered.span: the operand of a comparison with a datetime, brought into 64 bits. -/
def clamp (n : Int) : Int := max (-(2 ^ 63)) (min n (2 ^ 63 - 1))

/-- **Clamping an operand changes no comparison** with a value strictly inside the 64-bit range. -/
theorem clamp_compares (v n : Int) (low : -(2 ^ 63) < v) (high : v < 2 ^ 63 - 1) :
    (v < clamp n ↔ v < n) ∧ (v ≤ clamp n ↔ v ≤ n) ∧
    (clamp n < v ↔ n < v) ∧ (clamp n ≤ v ↔ n ≤ v) := by
  unfold clamp
  omega

end OrderedWalk

open OrderedWalk

/-- Reads numbers from one line of the input of `main`. -/
abbrev Reads := StateT (List Int) (Except String)

def number : Reads Int := do
  match ← get with
  | [] => throw "line too short"
  | n :: rest => set rest; pure n

def many {β : Type} (one : Reads β) : Reads (List β) := do
  let count ← number
  (List.range count.toNat).mapM (fun _ => one)

def nullable : Reads (Option Key) := do
  if (← number) = 0 then pure none else some <$> many number

def field : Reads Field := do
  match ← number with
  | 0 => pure .a
  | 1 => pure .b
  | _ => pure .id

def flag : Reads Bool := do pure ((← number) ≠ 0)

def operator : Reads Op := do
  match ← number with
  | 0 => pure .lt
  | 1 => pure .lte
  | 2 => pure .gt
  | _ => pure .gte

instance : Inhabited (Reads Expr) := ⟨throw ""⟩

partial def expression : Reads Expr := do
  match ← number with
  | 0 => pure .always
  | 1 => pure .never
  | 2 => pure (.compare (← field) (← operator) (← many number))
  | 3 => pure (.among (← field) (← flag) (← many nullable))
  | 4 => pure (.not (← expression))
  | 5 => pure (.and (← expression) (← expression))
  | 6 => pure (.or (← expression) (← expression))
  | _ => throw "unknown filter"

def document : Reads Doc := do pure ⟨← many number, ← nullable, ← nullable⟩

def shown (docs : List Doc) (found : List Doc) : String :=
  " ".intercalate (found.map (fun d => toString (docs.enum.find? (·.2.id = d.id)).get!.1))

def picked (docs : Array Doc) : Reads (List Doc) := do
  pure ((← many number).map (fun n => docs[n.toNat]?.getD ⟨[], none, none⟩))

/-- One line: a namespace, a page of it, a recorded walk, or a uint; see the script. -/
def answer (docs : List Doc) : Reads (List Doc × String) := do
  match ← number with
  | 0 =>
    let docs ← many document
    pure (docs, toString (distinctB (docs.map Doc.id)))
  | 1 =>
    let sorts ← many (do pure (← field, ← flag))
    let e ← expression
    let offset := (← number).toNat
    let limit := (← number).toNat
    pure (docs, shown docs
      (page offset limit (sort (docLe sorts) (docs.filter (fun d => e.accepts d)))))
  | 2 =>
    let f ← field
    let descending ← flag
    let e ← expression
    let n := (← number).toNat
    let table := docs.toArray
    let restricted ← flag
    let keys ← picked table
    let walk ← picked table
    let absent ← picked table
    let allowed := fun d => !restricted || decide (d ∈ keys)
    let ok := walkOk docs (fun d => e.accepts d) allowed f descending walk absent
    pure (docs, s!"{ok} {(docs.filter (fun d => (e.span f).holds (d.value f))).length};\
      {shown docs (firstKeys f descending n walk absent allowed)}")
  | 3 =>
    let f ← field
    let w ← flag
    let g ← field
    let w' ← flag
    let e ← expression
    let n := (← number).toNat
    pure (docs, shown docs (firstByTwo f g w w' n (docs.filter (fun d => e.accepts d))))
  | 4 =>
    let n := (← number).toNat
    pure (docs, match sortable n with
      | .integer m => s!"integer {m}"
      | .text s => "text " ++ String.join (s.map toString))
  | 5 => pure (docs, toString (clamp (← number)))
  | 6 =>
    let limit := (← number).toNat
    let width := fun c : Int => if c < 0x80 then 1 else if c < 0x800 then 2 else if c < 0x10000 then 3 else 4
    pure (docs, " ".intercalate ((cut width limit (← many number)).map toString))
  | _ => throw "unknown line"

def main : IO Unit := do
  let input ← IO.getStdin
  let mut docs : List Doc := []
  repeat
    let line := (← input.getLine).trim
    if line.isEmpty then break
    match (answer docs).run ((line.splitOn " ").map String.toInt!) with
    | .error problem => throw (IO.userError problem)
    | .ok ((now, text), rest) =>
      unless rest.isEmpty do throw (IO.userError "line too long")
      docs := now
      IO.println text
