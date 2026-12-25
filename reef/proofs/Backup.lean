import Lean

namespace Backup

section Lists
variable {β γ : Type}

theorem mem_append {x : β} {xs ys : List β} : x ∈ xs ++ ys ↔ x ∈ xs ∨ x ∈ ys := by
  induction xs with
  | nil => simp
  | cons y rest ih => simp [ih, or_assoc]

theorem mem_one {x y : β} : x ∈ [y] ↔ x = y := by simp

theorem length_take (n : Nat) (xs : List β) : (xs.take n).length = min n xs.length := by
  induction xs generalizing n with
  | nil => simp
  | cons x rest ih =>
    cases n with
    | zero => simp
    | succ n => simp only [List.take_cons_succ, List.length_cons, ih]; omega

theorem mem_of_mem_take {x : β} {n : Nat} {xs : List β} (member : x ∈ xs.take n) : x ∈ xs := by
  rw [← List.take_append_drop n xs]; exact mem_append.mpr (Or.inl member)

theorem mem_of_mem_drop {x : β} {n : Nat} {xs : List β} (member : x ∈ xs.drop n) : x ∈ xs := by
  rw [← List.take_append_drop n xs]; exact mem_append.mpr (Or.inr member)

theorem take_left (xs ys : List β) : (xs ++ ys).take xs.length = xs := by
  induction xs with
  | nil => simp
  | cons x rest ih => simp [ih]

theorem map_take (f : β → γ) (n : Nat) (xs : List β) : (xs.map f).take n = (xs.take n).map f := by
  induction xs generalizing n with
  | nil => simp
  | cons x rest ih => cases n <;> simp [ih]

theorem map_drop (f : β → γ) (n : Nat) (xs : List β) : (xs.map f).drop n = (xs.drop n).map f := by
  induction xs generalizing n with
  | nil => simp
  | cons x rest ih => cases n <;> simp [ih]

theorem map_same {f g : β → γ} {xs : List β} (same : ∀ x ∈ xs, f x = g x) : xs.map f = xs.map g := by
  induction xs with
  | nil => rfl
  | cons x rest ih =>
    rw [List.map_cons, List.map_cons, same x (List.mem_cons_self _ _),
      ih fun y member => same y (List.mem_cons_of_mem _ member)]

end Lists

section Table
variable {K V : Type} [DecidableEq K]

/-- The value of a key in a table of files. -/
def get : List (K × V) → K → Option V
  | [], _ => none
  | (k, v) :: rest, key => if k = key then some v else get rest key

/-- The table with the keys that satisfy `keep`. -/
def select (keep : K → Bool) : List (K × V) → List (K × V)
  | [] => []
  | (k, v) :: rest => if keep k then (k, v) :: select keep rest else select keep rest

/-- The table after writing one file. -/
def set (table : List (K × V)) (key : K) (v : V) : List (K × V) :=
  (key, v) :: select (fun k => !decide (k = key)) table

theorem get_select (keep : K → Bool) (table : List (K × V)) (key : K) :
    get (select keep table) key = if keep key then get table key else none := by
  induction table with
  | nil => simp [select, get]
  | cons head rest ih =>
    obtain ⟨k, v⟩ := head
    by_cases same : k = key
    · subst same
      cases kept : keep k <;> simp [select, get, kept, ih]
    · cases kept : keep k <;> simp [select, get, kept, ih, same]

theorem get_set (table : List (K × V)) (key other : K) (v : V) :
    get (set table key v) other = if key = other then some v else get table other := by
  by_cases same : key = other
  · simp [set, get, same]
  · have flipped : ¬ other = key := fun h => same h.symm
    simp [set, get, get_select, same, flipped]

end Table

variable {α D : Type} [DecidableEq α] [DecidableEq D]

/-- Cut a file into chunks of `n` symbols; the last one may be shorter. `fuel` bounds the recursion. -/
def cut (n : Nat) : Nat → List α → List (List α)
  | _, [] => []
  | 0, _ :: _ => []
  | fuel + 1, x :: xs => (x :: xs).take n :: cut n fuel ((x :: xs).drop n)

/-- The chunks of a file. -/
def split (n : Nat) (file : List α) : List (List α) := cut n file.length file

/-- A manifest: the place of its name in the order of names, the file's size and chunk digests. -/
structure Manifest (D : Type) where
  time : Nat
  size : Nat
  digests : List D

/-- A backup directory: chunk files by name, manifests with the names that backups give them
(oldest first), and manifests that were given another name. -/
structure Dir (α D : Type) where
  chunks : List (D × List α) := []
  manifests : List (Manifest D) := []
  named : List (Manifest D) := []

/-- `_holds`: `_store_chunks` skips a chunk if the file of its name has its content. -/
def holds (hash : List α → D) (table : List (D × List α)) (chunk : List α) : Bool :=
  decide (get table (hash chunk) = some chunk)

def storeOne (hash : List α → D) (table : List (D × List α)) (chunk : List α) : List (D × List α) :=
  if holds hash table chunk then table else set table (hash chunk) chunk

/-- `_store_chunks`. -/
def storeAll (hash : List α → D) (table : List (D × List α)) (chunks : List (List α)) :
    List (D × List α) :=
  chunks.foldl (storeOne hash) table

/-- `_store_chunks` that fails at the write after `writes` successful ones. -/
def storeSome (hash : List α → D) : Nat → List (D × List α) → List (List α) → List (D × List α)
  | _, table, [] => table
  | writes, table, chunk :: rest =>
    if holds hash table chunk then storeSome hash writes table rest
    else match writes with
      | 0 => table
      | writes + 1 => storeSome hash writes (set table (hash chunk) chunk) rest

/-- `_new_manifest_path`: later than the newest manifest, also when the clock was set back. -/
def newTime (now : Nat) (manifests : List (Manifest D)) : Nat :=
  match manifests.getLast? with
  | some newest => max now (newest.time + 1)
  | none => now

/-- The manifest of a file. -/
def describe (hash : List α → D) (n time : Nat) (file : List α) : Manifest D :=
  { time, size := file.length, digests := (split n file).map hash }

/-- `backup`: the chunks first, the manifest last. -/
def backup (hash : List α → D) (n now : Nat) (file : List α) (dir : Dir α D) : Dir α D :=
  { dir with
    chunks := storeAll hash dir.chunks (split n file)
    manifests := dir.manifests ++ [describe hash n (newTime now dir.manifests) file] }

/-- `restore`'s loop: every chunk must have the expected size and the content that its name says. -/
def read (hash : List α → D) (n : Nat) (table : List (D × List α)) :
    Nat → List D → Option (List α)
  | _, [] => some []
  | left, digest :: rest =>
    match get table digest with
    | none => none
    | some chunk =>
      if chunk.length = min left n ∧ hash chunk = digest then
        (read hash n table (left - chunk.length) rest).map (chunk ++ ·)
      else none

/-- `restore`: the file, or `none` if it is refused. -/
def restore (hash : List α → D) (n : Nat) (dir : Dir α D) (m : Manifest D) : Option (List α) :=
  if m.digests.isEmpty ∨ m.digests.length ≠ (m.size + n - 1) / n then none
  else read hash n dir.chunks m.size m.digests

/-- Does a manifest that stays name this chunk? -/
def used (kept : List (Manifest D)) (digest : D) : Bool :=
  kept.any fun m => m.digests.contains digest

/-- `prune` that stops after deleting `dropped` old manifests and, once all of them are gone, those
unused chunks that satisfy `gone`. -/
def pruneSome (keep dropped : Nat) (gone : D → Bool) (dir : Dir α D) : Dir α D :=
  let old := dir.manifests.length - keep
  let kept := dir.manifests.drop old ++ dir.named
  { dir with
    manifests := dir.manifests.drop (min dropped old)
    chunks := if dropped < old then dir.chunks
      else select (fun digest => used kept digest || !gone digest) dir.chunks }

/-- `prune`, which refuses to keep no backup. -/
def prune (keep : Nat) (dir : Dir α D) : Dir α D :=
  if keep = 0 then dir else pruneSome keep dir.manifests.length (fun _ => true) dir

/-- Give a manifest another name. -/
def rename (index : Nat) (dir : Dir α D) : Dir α D :=
  { dir with
    manifests := dir.manifests.take index ++ dir.manifests.drop (index + 1)
    named := dir.named ++ (dir.manifests.drop index).take 1 }

/-- Whatever a disk or a person does to one chunk file: other content, or none. -/
def damage (digest : D) (content : Option (List α)) (dir : Dir α D) : Dir α D :=
  { dir with
    chunks := match content with
      | some chunk => set dir.chunks digest chunk
      | none => select (fun k => !decide (k = digest)) dir.chunks }

/-- What the commands do to a directory, whole or interrupted. -/
inductive Op (α D : Type) where
  | backup (now : Nat) (file : List α)
  | backupFails (writes : Nat) (file : List α)
  | prune (keep : Nat)
  | pruneFails (keep dropped : Nat) (gone : D → Bool)
  | rename (index : Nat)

def step (hash : List α → D) (n : Nat) (dir : Dir α D) : Op α D → Dir α D
  | .backup now file => if file = [] then dir else backup hash n now file dir
  | .backupFails writes file =>
    { dir with chunks := storeSome hash writes dir.chunks (split n file) }
  | .prune keep => prune keep dir
  | .pruneFails keep dropped gone => if keep = 0 then dir else pruneSome keep dropped gone dir
  | .rename index => rename index dir

/-- The manifests of a directory, whatever they are called. -/
def Dir.listed (dir : Dir α D) : List (Manifest D) := dir.manifests ++ dir.named

/-- Every one of the chunks is stored with its own content. -/
def Present (hash : List α → D) (table : List (D × List α)) (chunks : List (List α)) : Prop :=
  ∀ chunk ∈ chunks, get table (hash chunk) = some chunk

def Injective (hash : List α → D) : Prop := ∀ a b, hash a = hash b → a = b

/-- The manifest that `backup` writes for a file, with any name. -/
def Records (hash : List α → D) (n : Nat) (m : Manifest D) (file : List α) : Prop :=
  file ≠ [] ∧ m.size = file.length ∧ m.digests = (split n file).map hash

theorem join_cut (n : Nat) (positive : 0 < n) :
    ∀ fuel (file : List α), file.length ≤ fuel → (cut n fuel file).join = file := by
  intro fuel
  induction fuel with
  | zero =>
    intro file short
    cases file with
    | nil => rfl
    | cons x xs => simp at short
  | succ fuel ih =>
    intro file short
    cases file with
    | nil => rfl
    | cons x xs =>
      have shorter : ((x :: xs).drop n).length ≤ fuel := by
        rw [List.length_drop]; simp only [List.length_cons] at short ⊢; omega
      show (x :: xs).take n ++ (cut n fuel ((x :: xs).drop n)).join = x :: xs
      rw [ih _ shorter, List.take_append_drop]

/-- Cutting a file into chunks loses nothing. -/
theorem join_split (n : Nat) (positive : 0 < n) (file : List α) : (split n file).join = file :=
  join_cut n positive _ file (Nat.le_refl _)

theorem length_cut (n : Nat) (positive : 0 < n) :
    ∀ fuel (file : List α), file.length ≤ fuel →
      (cut n fuel file).length = (file.length + n - 1) / n := by
  intro fuel
  induction fuel with
  | zero =>
    intro file short
    cases file with
    | nil => simp only [cut, List.length_nil]; exact (Nat.div_eq_of_lt (by omega)).symm
    | cons x xs => simp at short
  | succ fuel ih =>
    intro file short
    cases file with
    | nil => simp only [cut, List.length_nil]; exact (Nat.div_eq_of_lt (by omega)).symm
    | cons x xs =>
      have size := List.length_drop n (x :: xs)
      have some_symbol : 0 < (x :: xs).length := by simp
      have shorter : ((x :: xs).drop n).length ≤ fuel := by
        rw [size]; omega
      show (cut n fuel ((x :: xs).drop n)).length + 1 = _
      rw [ih _ shorter, size]
      generalize (x :: xs).length = l at *
      by_cases last : l ≤ n
      · have empty : l - n + n - 1 = n - 1 := by omega
        have one : l + n - 1 = (l - 1) + n := by omega
        rw [empty, one, Nat.add_div_right _ positive, Nat.div_eq_of_lt (by omega : n - 1 < n),
          Nat.div_eq_of_lt (by omega : l - 1 < n)]
      · have more : l + n - 1 = (l - n + n - 1) + n := by omega
        rw [more, Nat.add_div_right _ positive]

/-- `restore` returns nothing but the recorded file, and only if each chunk is intact. -/
theorem read_only_original (hash : List α → D) (injective : Injective hash) (n : Nat)
    (positive : 0 < n) (table : List (D × List α)) :
    ∀ fuel (file result : List α), file.length ≤ fuel →
      read hash n table file.length ((cut n fuel file).map hash) = some result →
      result = file ∧ Present hash table (cut n fuel file) := by
  intro fuel
  induction fuel with
  | zero =>
    intro file result short found
    cases file with
    | nil => simp [cut, read] at found; subst found; exact ⟨rfl, by intro c h; cases h⟩
    | cons x xs => simp at short
  | succ fuel ih =>
    intro file result short found
    cases file with
    | nil => simp [cut, read] at found; subst found; exact ⟨rfl, by intro c h; cases h⟩
    | cons x xs =>
      have shorter : ((x :: xs).drop n).length ≤ fuel := by
        rw [List.length_drop]; simp only [List.length_cons] at short ⊢; omega
      simp only [cut, List.map_cons, read] at found
      split at found
      · cases found
      · next chunk stored =>
        split at found
        · next sound =>
          have content : chunk = (x :: xs).take n := injective _ _ sound.2
          have left : (x :: xs).length - chunk.length = ((x :: xs).drop n).length := by
            rw [sound.1, List.length_drop]; omega
          rw [left] at found
          cases tail : read hash n table ((x :: xs).drop n).length
              ((cut n fuel ((x :: xs).drop n)).map hash) with
          | none => rw [tail] at found; cases found
          | some rest =>
            rw [tail] at found
            have whole : chunk ++ rest = result := Option.some.inj found
            obtain ⟨same, present⟩ := ih _ _ shorter tail
            refine ⟨?_, ?_⟩
            · rw [← whole, same, content, List.take_append_drop]
            · intro c member
              cases List.mem_cons.mp member with
              | inl first => rw [first, ← content, sound.2, ← content] at *; exact stored
              | inr later => exact present c later
        · cases found

theorem read_present (hash : List α → D) (n : Nat) (positive : 0 < n)
    (table : List (D × List α)) :
    ∀ fuel (file : List α), file.length ≤ fuel → Present hash table (cut n fuel file) →
      read hash n table file.length ((cut n fuel file).map hash) = some file := by
  intro fuel
  induction fuel with
  | zero =>
    intro file short _
    cases file with
    | nil => rfl
    | cons x xs => simp at short
  | succ fuel ih =>
    intro file short present
    cases file with
    | nil => rfl
    | cons x xs =>
      have shorter : ((x :: xs).drop n).length ≤ fuel := by
        rw [List.length_drop]; simp only [List.length_cons] at short ⊢; omega
      have first := present ((x :: xs).take n) (List.mem_cons_self _ _)
      have rest := ih _ shorter fun c member => present c (List.mem_cons_of_mem _ member)
      have size : ((x :: xs).take n).length = min (x :: xs).length n := by
        rw [length_take]; omega
      have left : (x :: xs).length - ((x :: xs).take n).length = ((x :: xs).drop n).length := by
        rw [size, List.length_drop]; omega
      simp only [cut, List.map_cons, read]
      rw [first]
      simp only [size, and_self, if_true]
      rw [← size, left, rest]
      exact congrArg some (List.take_append_drop n (x :: xs))

theorem described (hash : List α → D) (n time : Nat) (file : List α) (some_symbol : file ≠ []) :
    Records hash n (describe hash n time file) file := ⟨some_symbol, rfl, rfl⟩

theorem restore_reads (hash : List α → D) (n : Nat) (positive : 0 < n) (dir : Dir α D)
    (m : Manifest D) (file : List α) (records : Records hash n m file) :
    restore hash n dir m = read hash n dir.chunks file.length ((split n file).map hash) := by
  obtain ⟨some_symbol, size, digests⟩ := records
  have count : m.digests.length = (m.size + n - 1) / n := by
    rw [digests, size, List.length_map]; exact length_cut n positive _ file (Nat.le_refl _)
  have not_empty : m.digests.isEmpty = false := by
    rw [digests]
    cases file with
    | nil => exact absurd rfl some_symbol
    | cons x xs => rfl
  unfold restore
  rw [if_neg (by rw [not_empty, count]; simp), digests, size]

/-- A backup restores to its file exactly if every one of its chunks is stored with its own content.
Hence a missing or changed chunk is always refused. -/
theorem restore_iff_intact (hash : List α → D) (injective : Injective hash) (n : Nat)
    (positive : 0 < n) (dir : Dir α D) (m : Manifest D) (file : List α)
    (records : Records hash n m file) :
    restore hash n dir m = some file ↔ Present hash dir.chunks (split n file) := by
  rw [restore_reads hash n positive dir m file records]
  constructor
  · intro found
    exact (read_only_original hash injective n positive _ _ _ _ (Nat.le_refl _) found).2
  · exact read_present hash n positive _ _ file (Nat.le_refl _)

/-- Whatever happened to the chunk files, `restore` refuses or returns the file that was backed up. -/
theorem restore_never_wrong (hash : List α → D) (injective : Injective hash) (n : Nat)
    (positive : 0 < n) (dir : Dir α D) (m : Manifest D) (file : List α)
    (records : Records hash n m file) :
    restore hash n dir m = none ∨ restore hash n dir m = some file := by
  cases found : restore hash n dir m with
  | none => exact Or.inl rfl
  | some result =>
    rw [restore_reads hash n positive dir m file records] at found
    rw [(read_only_original hash injective n positive _ _ _ _ (Nat.le_refl _) found).1]
    exact Or.inr rfl

/-- A chunk of a backup that is missing or has any other content makes `restore` refuse. -/
theorem damage_detected (hash : List α → D) (injective : Injective hash) (n : Nat)
    (positive : 0 < n) (dir : Dir α D) (m : Manifest D) (file chunk : List α)
    (records : Records hash n m file) (member : chunk ∈ split n file)
    (bad : get dir.chunks (hash chunk) ≠ some chunk) : restore hash n dir m = none := by
  cases restore_never_wrong hash injective n positive dir m file records with
  | inl refused => exact refused
  | inr found =>
    exact absurd ((restore_iff_intact hash injective n positive dir m file records).mp found chunk member)
      bad

theorem storeOne_keeps (hash : List α → D) (injective : Injective hash)
    (table : List (D × List α)) (chunk other : List α)
    (stored : get table (hash other) = some other) :
    get (storeOne hash table chunk) (hash other) = some other := by
  unfold storeOne
  split
  · exact stored
  · rw [get_set]
    split
    · next same => rw [injective _ _ same]
    · exact stored

theorem storeAll_keeps (hash : List α → D) (injective : Injective hash) (other : List α) :
    ∀ (chunks : List (List α)) (table : List (D × List α)),
      get table (hash other) = some other →
      get (storeAll hash table chunks) (hash other) = some other := by
  intro chunks
  induction chunks with
  | nil => intro table stored; exact stored
  | cons chunk _ ih =>
    intro table stored
    exact ih _ (storeOne_keeps hash injective table chunk other stored)

theorem storeSome_keeps (hash : List α → D) (injective : Injective hash) (other : List α) :
    ∀ (chunks : List (List α)) (writes : Nat) (table : List (D × List α)),
      get table (hash other) = some other →
      get (storeSome hash writes table chunks) (hash other) = some other := by
  intro chunks
  induction chunks with
  | nil => intro writes table stored; simpa [storeSome] using stored
  | cons chunk _ ih =>
    intro writes table stored
    unfold storeSome
    split
    · exact ih _ _ stored
    · next absent =>
      split
      · exact stored
      · apply ih
        have kept := storeOne_keeps hash injective table chunk other stored
        simpa [storeOne, absent] using kept

theorem storeOne_present (hash : List α → D) (table : List (D × List α)) (chunk : List α) :
    get (storeOne hash table chunk) (hash chunk) = some chunk := by
  unfold storeOne
  split
  · next held => exact of_decide_eq_true held
  · rw [get_set]; simp

theorem storeAll_present (hash : List α → D) (injective : Injective hash) :
    ∀ (chunks : List (List α)) (table : List (D × List α)),
      Present hash (storeAll hash table chunks) chunks := by
  intro chunks
  induction chunks with
  | nil => intro table c member; cases member
  | cons chunk _ ih =>
    intro table c member
    cases List.mem_cons.mp member with
    | inl first =>
      subst first
      exact storeAll_keeps hash injective c _ (storeOne hash table c) (storeOne_present hash table c)
    | inr later => exact ih _ c later

/-- A new backup restores to its file, whatever happened to the chunks in the directory before:
`backup` writes those again that are missing or have other content, of whatever size. -/
theorem restore_backup (hash : List α → D) (injective : Injective hash) (n : Nat)
    (positive : 0 < n) (now : Nat) (file : List α) (some_symbol : file ≠ []) (dir : Dir α D) :
    restore hash n (backup hash n now file dir)
      (describe hash n (newTime now dir.manifests) file) = some file :=
  (restore_iff_intact hash injective n positive _ _ file
    (described hash n _ file some_symbol)).mpr
    (storeAll_present hash injective _ _)

theorem pruneSome_keeps (hash : List α → D) (keep dropped : Nat) (gone : D → Bool) (dir : Dir α D)
    (m : Manifest D) (stays : m ∈ (pruneSome keep dropped gone dir).listed) (chunk : List α)
    (needs : hash chunk ∈ m.digests) (stored : get dir.chunks (hash chunk) = some chunk) :
    get (pruneSome keep dropped gone dir).chunks (hash chunk) = some chunk := by
  unfold pruneSome
  dsimp only
  split
  · exact stored
  · next finished =>
    rw [get_select]
    have least : min dropped (dir.manifests.length - keep) = dir.manifests.length - keep := by omega
    have kept : m ∈ dir.manifests.drop (dir.manifests.length - keep) ++ dir.named := by
      simpa [Dir.listed, pruneSome, least] using stays
    have is_used : used (dir.manifests.drop (dir.manifests.length - keep) ++ dir.named)
        (hash chunk) = true := by
      unfold used
      rw [List.any_eq_true]
      exact ⟨m, kept, List.elem_eq_true_of_mem needs⟩
    rw [is_used]
    exact stored

/-- No command, whole or interrupted anywhere, takes from a backup that it leaves in the directory
the chunks that it needs. This holds in a directory with any damage. -/
theorem step_keeps_restorable (hash : List α → D) (injective : Injective hash) (n : Nat)
    (positive : 0 < n) (dir : Dir α D) (op : Op α D) (m : Manifest D) (file : List α)
    (records : Records hash n m file) (before : restore hash n dir m = some file)
    (stays : m ∈ (step hash n dir op).listed) :
    restore hash n (step hash n dir op) m = some file := by
  rw [restore_iff_intact hash injective n positive _ m file records] at before ⊢
  intro chunk member
  have stored := before chunk member
  have needs : hash chunk ∈ m.digests := by
    rw [records.2.2]; exact List.mem_map_of_mem hash member
  cases op with
  | backup now other =>
    unfold step
    dsimp only
    split
    · exact stored
    · exact storeAll_keeps hash injective chunk _ _ stored
  | backupFails writes other => exact storeSome_keeps hash injective chunk _ _ _ stored
  | prune keep =>
    unfold step prune at stays ⊢
    dsimp only at stays ⊢
    split
    · exact stored
    · next positive_keep =>
      rw [if_neg positive_keep] at stays
      exact pruneSome_keeps hash _ _ _ dir m stays chunk needs stored
  | pruneFails keep dropped gone =>
    unfold step at stays ⊢
    dsimp only at stays ⊢
    split
    · exact stored
    · next positive_keep =>
      rw [if_neg positive_keep] at stays
      exact pruneSome_keeps hash _ _ _ dir m stays chunk needs stored
  | rename index => exact stored

/-- Every chunk file has the content that its name says. -/
def Sound (hash : List α → D) (table : List (D × List α)) : Prop :=
  ∀ digest chunk, get table digest = some chunk → hash chunk = digest

theorem set_sound (hash : List α → D) (table : List (D × List α)) (chunk : List α)
    (sound : Sound hash table) : Sound hash (set table (hash chunk) chunk) := by
  intro digest content found
  rw [get_set] at found
  split at found
  · next same => rw [← Option.some.inj found]; exact same
  · exact sound _ _ found

theorem select_sound (hash : List α → D) (table : List (D × List α)) (keep : D → Bool)
    (sound : Sound hash table) : Sound hash (select keep table) := by
  intro digest content found
  rw [get_select] at found
  split at found
  · exact sound _ _ found
  · cases found

theorem storeAll_sound (hash : List α → D) :
    ∀ (chunks : List (List α)) (table : List (D × List α)), Sound hash table →
      Sound hash (storeAll hash table chunks) := by
  intro chunks
  induction chunks with
  | nil => intro table sound; exact sound
  | cons chunk _ ih =>
    intro table sound
    apply ih
    unfold storeOne
    split
    · exact sound
    · exact set_sound hash table chunk sound

theorem storeSome_sound (hash : List α → D) :
    ∀ (chunks : List (List α)) (writes : Nat) (table : List (D × List α)), Sound hash table →
      Sound hash (storeSome hash writes table chunks) := by
  intro chunks
  induction chunks with
  | nil => intro writes table sound; simpa [storeSome] using sound
  | cons chunk _ ih =>
    intro writes table sound
    unfold storeSome
    split
    · exact ih _ _ sound
    · split
      · exact sound
      · exact ih _ _ (set_sound hash table chunk sound)

theorem pruneSome_sound (hash : List α → D) (keep dropped : Nat) (gone : D → Bool) (dir : Dir α D)
    (sound : Sound hash dir.chunks) : Sound hash (pruneSome keep dropped gone dir).chunks := by
  unfold pruneSome
  dsimp only
  split
  · exact sound
  · exact select_sound hash _ _ sound

theorem step_sound (hash : List α → D) (n : Nat) (dir : Dir α D) (op : Op α D)
    (sound : Sound hash dir.chunks) : Sound hash (step hash n dir op).chunks := by
  cases op with
  | backup now file =>
    unfold step
    dsimp only
    split
    · exact sound
    · exact storeAll_sound hash _ _ sound
  | backupFails writes file => exact storeSome_sound hash _ _ _ sound
  | prune keep =>
    unfold step prune
    dsimp only
    split
    · exact sound
    · exact pruneSome_sound hash _ _ _ dir sound
  | pruneFails keep dropped gone =>
    unfold step
    dsimp only
    split
    · exact sound
    · exact pruneSome_sound hash _ _ _ dir sound
  | rename index => exact sound

theorem pruneSome_listed (keep dropped : Nat) (gone : D → Bool) (dir : Dir α D) (m : Manifest D)
    (member : m ∈ (pruneSome keep dropped gone dir).listed) : m ∈ dir.listed := by
  cases mem_append.mp member with
  | inl h =>
    exact mem_append.mpr (Or.inl <| mem_of_mem_drop h)
  | inr h => exact mem_append.mpr (Or.inr h)

/-- A manifest in a directory was there before the command, or is the new one of a whole backup. -/
theorem step_listed (hash : List α → D) (n : Nat) (dir : Dir α D) (op : Op α D) (m : Manifest D)
    (member : m ∈ (step hash n dir op).listed) :
    m ∈ dir.listed ∨ ∃ now file, op = .backup now file ∧ file ≠ [] ∧
      m = describe hash n (newTime now dir.manifests) file := by
  cases op with
  | backup now file =>
    unfold step at member
    dsimp only at member
    split at member
    · exact Or.inl member
    · next some_symbol =>
      simp only [Dir.listed, backup, mem_append, mem_one] at member ⊢
      rcases member with (old | new) | named
      · exact Or.inl (Or.inl old)
      · exact Or.inr ⟨now, file, rfl, some_symbol, new⟩
      · exact Or.inl (Or.inr named)
  | backupFails writes file => exact Or.inl member
  | prune keep =>
    unfold step prune at member
    dsimp only at member
    split at member
    · exact Or.inl member
    · exact Or.inl (pruneSome_listed _ _ _ dir m member)
  | pruneFails keep dropped gone =>
    unfold step at member
    dsimp only at member
    split at member
    · exact Or.inl member
    · exact Or.inl (pruneSome_listed _ _ _ dir m member)
  | rename index =>
    left
    simp only [step, rename, Dir.listed, mem_append] at member ⊢
    rcases member with (early | late) | named | moved
    · exact Or.inl (mem_of_mem_take early)
    · exact Or.inl (mem_of_mem_drop late)
    · exact Or.inr named
    · exact Or.inl (mem_of_mem_drop (mem_of_mem_take moved))

/-- Every listed manifest records a file and restores to it. -/
def Restorable (hash : List α → D) (n : Nat) (dir : Dir α D) : Prop :=
  Sound hash dir.chunks ∧
    ∀ m ∈ dir.listed, ∃ file, Records hash n m file ∧ restore hash n dir m = some file

theorem step_restorable (hash : List α → D) (injective : Injective hash) (n : Nat)
    (positive : 0 < n) (dir : Dir α D) (op : Op α D) (good : Restorable hash n dir) :
    Restorable hash n (step hash n dir op) := by
  refine ⟨step_sound hash n dir op good.1, ?_⟩
  intro m member
  cases step_listed hash n dir op m member with
  | inl old =>
    obtain ⟨file, records, restores⟩ := good.2 m old
    exact ⟨file, records,
      step_keeps_restorable hash injective n positive dir op m file records restores member⟩
  | inr new =>
    obtain ⟨now, file, is_backup, some_symbol, rfl⟩ := new
    subst is_backup
    refine ⟨file, ⟨some_symbol, rfl, rfl⟩, ?_⟩
    simp only [step, if_neg some_symbol]
    exact restore_backup hash injective n positive now file some_symbol dir

def run (hash : List α → D) (n : Nat) (dir : Dir α D) (ops : List (Op α D)) : Dir α D :=
  ops.foldl (step hash n) dir

/-- After any sequence of backups, prunes and renames, some of them interrupted, every backup that
is still in the directory restores to the file that it records. -/
theorem history_restorable (hash : List α → D) (injective : Injective hash) (n : Nat)
    (positive : 0 < n) (ops : List (Op α D)) (m : Manifest D)
    (member : m ∈ (run hash n {} ops).listed) :
    ∃ file, Records hash n m file ∧ restore hash n (run hash n {} ops) m = some file := by
  have all : ∀ (ops : List (Op α D)) (dir : Dir α D), Restorable hash n dir →
      Restorable hash n (run hash n dir ops) := by
    intro ops
    induction ops with
    | nil => intro dir good; exact good
    | cons op _ ih =>
      intro dir good
      exact ih _ (step_restorable hash injective n positive dir op good)
  refine (all ops {} ⟨?_, ?_⟩).2 m member
  · intro digest chunk found; cases found
  · intro m member; cases member

/-- A chain of backups of the given files, each with the time of its clock. -/
def chain (hash : List α → D) (n : Nat) (dir : Dir α D) (files : List (Nat × List α)) : Dir α D :=
  files.foldl (fun dir file => backup hash n file.1 file.2 dir) dir

/-- In a chain base, 1, ..., N the i-th manifest restores to the i-th file. -/
theorem chain_restores (hash : List α → D) (injective : Injective hash) (n : Nat)
    (positive : 0 < n) (files : List (Nat × List α)) (some_symbols : ∀ f ∈ files, f.2 ≠ []) :
    let dir := chain hash n {} files
    dir.manifests.map (restore hash n dir) = files.map fun f => some f.2 := by
  have general : ∀ (files : List (Nat × List α)), (∀ f ∈ files, f.2 ≠ []) →
      ∀ (dir : Dir α D) (past : List (Nat × List α)), Sound hash dir.chunks →
        dir.manifests.map (restore hash n dir) = past.map (fun f => some f.2) →
        (∀ m ∈ dir.manifests, ∃ file, Records hash n m file ∧ restore hash n dir m = some file) →
        (chain hash n dir files).manifests.map (restore hash n (chain hash n dir files)) =
          (past ++ files).map fun f => some f.2 := by
    intro files
    induction files with
    | nil => intro _ dir past _ same _; simpa [chain] using same
    | cons f rest ih =>
      intro nonempty dir past sound same records
      have some_symbol := nonempty f (List.mem_cons_self _ _)
      have fresh := restore_backup hash injective n positive f.1 f.2 some_symbol dir
      have old : ∀ m ∈ dir.manifests, restore hash n (backup hash n f.1 f.2 dir) m =
          restore hash n dir m := by
        intro m member
        obtain ⟨file, recorded, restores⟩ := records m member
        have intact := (restore_iff_intact hash injective n positive dir m file recorded).mp restores
        rw [restores, restore_iff_intact hash injective n positive _ m file recorded]
        intro chunk needed
        exact storeAll_keeps hash injective chunk _ _ (intact chunk needed)
      have next := ih (fun g member => nonempty g (List.mem_cons_of_mem _ member))
        (backup hash n f.1 f.2 dir) (past ++ [f]) (storeAll_sound hash _ _ sound) ?_ ?_
      · simpa [chain] using next
      · show (dir.manifests ++ [_]).map _ = _
        rw [List.map_append, List.map_append, map_same old, same]
        exact congrArg _ (congrArg (fun r => [r]) fresh)
      · intro m member
        cases mem_append.mp member with
        | inl earlier =>
          obtain ⟨file, recorded, restores⟩ := records m earlier
          exact ⟨file, recorded, (old m earlier).trans restores⟩
        | inr new =>
          cases mem_one.mp new
          exact ⟨f.2, ⟨some_symbol, rfl, rfl⟩, fresh⟩
  have whole := general files some_symbols {} [] (by intro _ _ found; cases found) rfl
    (by intro m member; cases member)
  simpa using whole

/-- `prune` with a positive `keep` leaves the newest `keep` backups and all renamed ones. -/
theorem prune_keeps_newest (keep : Nat) (positive : keep ≠ 0) (dir : Dir α D) :
    (prune keep dir).manifests = dir.manifests.drop (dir.manifests.length - keep) ∧
      (prune keep dir).named = dir.named := by
  simp only [prune, if_neg positive, pruneSome, and_true]
  congr 1
  omega

/-- A chunk that is left after `prune` is needed by a backup that is left: nothing is leaked. -/
theorem prune_leaves_no_garbage (keep : Nat) (positive : keep ≠ 0) (dir : Dir α D) (digest : D)
    (left : get (prune keep dir).chunks digest ≠ none) :
    ∃ m ∈ (prune keep dir).listed, digest ∈ m.digests := by
  have names := prune_keeps_newest keep positive dir
  unfold Dir.listed
  rw [names.1, names.2]
  simp only [prune, if_neg positive, pruneSome] at left
  rw [if_neg (by omega), get_select] at left
  split at left
  · next kept =>
    simp only [Bool.not_true, Bool.or_false, used] at kept
    obtain ⟨m, member, needs⟩ := List.any_eq_true.mp kept
    exact ⟨m, member, List.mem_of_elem_eq_true needs⟩
  · exact absurd rfl left

/-- The names of backups sort in the order in which they were made. -/
def Ordered : List (Manifest D) → Prop
  | [] => True
  | m :: rest => (∀ later ∈ rest, m.time < later.time) ∧ Ordered rest

theorem last_newest (ms : List (Manifest D)) (ordered : Ordered ms) (newest : Manifest D)
    (last : ms.getLast? = some newest) : ∀ m ∈ ms, m.time ≤ newest.time := by
  induction ms with
  | nil => intro m member; cases member
  | cons a rest ih =>
    intro m member
    cases rest with
    | nil =>
      cases mem_one.mp member
      cases last
      exact Nat.le_refl _
    | cons b more =>
      have tail := ih ordered.2 (by simpa [List.getLast?] using last)
      cases List.mem_cons.mp member with
      | inl first =>
        rw [first]
        exact Nat.le_trans (Nat.le_of_lt (ordered.1 b (List.mem_cons_self _ _)))
          (tail b (List.mem_cons_self _ _))
      | inr later => exact tail m later

theorem ordered_append (ms : List (Manifest D)) (new : Manifest D) (ordered : Ordered ms)
    (newest : ∀ m ∈ ms, m.time < new.time) : Ordered (ms ++ [new]) := by
  induction ms with
  | nil => exact ⟨(by intro _ h; cases h), trivial⟩
  | cons a rest ih =>
    refine ⟨?_, ih ordered.2 fun m member => newest m (List.mem_cons_of_mem _ member)⟩
    intro later member
    cases mem_append.mp member with
    | inl old => exact ordered.1 later old
    | inr is_new =>
      rw [mem_one.mp is_new]
      exact newest a (List.mem_cons_self _ _)

/-- A backup sorts after all earlier ones whatever the clock says, so that `prune` never takes it for
an old one. -/
theorem backup_is_newest (hash : List α → D) (n now : Nat) (file : List α) (dir : Dir α D)
    (ordered : Ordered dir.manifests) : Ordered (backup hash n now file dir).manifests := by
  refine ordered_append _ _ ordered ?_
  intro m member
  show m.time < newTime now dir.manifests
  unfold newTime
  cases last : dir.manifests.getLast? with
  | none =>
    cases manifests : dir.manifests with
    | nil => rw [manifests] at member; cases member
    | cons a rest => rw [manifests] at last; simp [List.getLast?] at last
  | some newest =>
    have := last_newest dir.manifests ordered newest last m member
    dsimp only
    omega

theorem ordered_drop (ms : List (Manifest D)) (ordered : Ordered ms) :
    ∀ count, Ordered (ms.drop count) := by
  induction ms with
  | nil => intro count; simp [Ordered]
  | cons a rest ih =>
    intro count
    cases count with
    | zero => exact ordered
    | succ count => exact ih ordered.2 count

theorem ordered_without (ms : List (Manifest D)) (ordered : Ordered ms) :
    ∀ index, Ordered (ms.take index ++ ms.drop (index + 1)) := by
  induction ms with
  | nil => intro index; simp [Ordered]
  | cons a rest ih =>
    intro index
    cases index with
    | zero => simpa using ordered.2
    | succ index =>
      refine ⟨?_, ih ordered.2 index⟩
      intro later member
      cases mem_append.mp member with
      | inl h => exact ordered.1 later (mem_of_mem_take h)
      | inr h => exact ordered.1 later (mem_of_mem_drop h)

/-- After any sequence of commands the names of the backups sort in the order of the backups. -/
theorem history_ordered (hash : List α → D) (n : Nat) (ops : List (Op α D)) :
    Ordered (run hash n {} ops).manifests := by
  have all : ∀ (ops : List (Op α D)) (dir : Dir α D), Ordered dir.manifests →
      Ordered (run hash n dir ops).manifests := by
    intro ops
    induction ops with
    | nil => intro dir ordered; exact ordered
    | cons op _ ih =>
      intro dir ordered
      apply ih
      cases op with
      | backup now file =>
        unfold step
        dsimp only
        split
        · exact ordered
        · exact backup_is_newest hash n now file dir ordered
      | backupFails writes file => exact ordered
      | prune keep =>
        unfold step prune
        dsimp only
        split
        · exact ordered
        · exact ordered_drop _ ordered _
      | pruneFails keep dropped gone =>
        unfold step
        dsimp only
        split
        · exact ordered
        · exact ordered_drop _ ordered _
      | rename index => exact ordered_without _ ordered index
  exact all ops {} trivial

end Backup

namespace Export
variable {S V : Type} [DecidableEq S] [DecidableEq V]

/-- A namespace: its schema, metric and layout as one value, and its documents in the order of keys. -/
structure Space (S V : Type) where
  settings : S
  docs : List (Nat × V)
  deriving DecidableEq

/-- A namespace file. The first line is `none` if it is no header; a line is `none` if it is no
document. -/
structure File (S V : Type) where
  header : Option (S × Nat)
  lines : List (Option (Nat × V))
  deriving DecidableEq

/-- `dump`. -/
def dump (space : Space S V) : File S V :=
  { header := some (space.settings, space.docs.length), lines := space.docs.map some }

/-- An upsert of one document. -/
def upsert : List (Nat × V) → Nat × V → List (Nat × V)
  | [], doc => [doc]
  | old :: rest, doc =>
    if doc.1 < old.1 then doc :: old :: rest
    else if doc.1 = old.1 then doc :: rest
    else old :: upsert rest doc

/-- Does an ID occur twice? A write request with such documents is refused. -/
def repeats : List (Nat × V) → Bool
  | [] => false
  | doc :: rest => rest.any (fun other => other.1 == doc.1) || repeats rest

/-- The documents of the lines, unless one of them is malformed. -/
def parse : List (Option (Nat × V)) → Option (List (Nat × V))
  | [] => some []
  | none :: _ => none
  | some doc :: rest => (parse rest).map (doc :: ·)

/-- What `load` has written when it stops, how many documents it counts, and whether it wrote all. -/
structure Progress (V : Type) where
  docs : List (Nat × V)
  loaded : Nat
  finished : Bool

/-- The write requests of `load`, each of `rows` lines. `fuel` bounds the recursion. -/
def writes (rows : Nat) :
    Nat → List (Nat × V) → Nat → List (Option (Nat × V)) → Progress V
  | _, docs, loaded, [] => ⟨docs, loaded, true⟩
  | 0, docs, loaded, _ :: _ => ⟨docs, loaded, false⟩
  | fuel + 1, docs, loaded, line :: more =>
    match parse ((line :: more).take rows) with
    | none => ⟨docs, loaded, false⟩
    | some batch =>
      if repeats batch then ⟨docs, loaded, false⟩
      else writes rows fuel (batch.foldl upsert docs) (loaded + batch.length)
        ((line :: more).drop rows)

/-- What `load` reports. -/
inductive Outcome where
  | refused
  | failed (loaded : Nat)
  | ok (loaded : Nat)
  deriving DecidableEq, Repr

/-- `load` into a namespace that may exist: the report, and the namespace afterwards. -/
def load (rows : Nat) (file : File S V) (target : Option (Space S V)) :
    Outcome × Option (Space S V) :=
  match file.header with
  | none => (.refused, target)
  | some (settings, count) =>
    let admitted := match target with
      | none => true
      | some space => space.docs.isEmpty && decide (space.settings = settings)
    if admitted then
      let done := writes rows file.lines.length [] 0 file.lines
      if done.finished = true ∧ done.loaded = count ∧ done.docs.length = done.loaded then
        (.ok done.loaded, some ⟨settings, done.docs⟩)
      else if target.isNone && done.docs.length == done.loaded then (.failed done.loaded, none)
      else (.failed done.loaded, some ⟨settings, done.docs⟩)
    else (.refused, target)

/-- Documents in the order of their keys, each key once: what the primary key of a table gives. -/
def Sorted : List (Nat × V) → Prop
  | [] => True
  | doc :: rest => (∀ later ∈ rest, doc.1 < later.1) ∧ Sorted rest

theorem parse_some (docs : List (Nat × V)) : parse (docs.map some) = some docs := by
  induction docs with
  | nil => rfl
  | cons doc rest ih => simp [parse, ih]

theorem upsert_last (docs : List (Nat × V)) (doc : Nat × V)
    (last : ∀ old ∈ docs, old.1 < doc.1) : upsert docs doc = docs ++ [doc] := by
  induction docs with
  | nil => rfl
  | cons old rest ih =>
    have less := last old (List.mem_cons_self _ _)
    unfold upsert
    rw [if_neg (by omega), if_neg (by omega), ih fun o m => last o (List.mem_cons_of_mem _ m)]
    rfl

theorem sorted_append (xs ys : List (Nat × V)) (sorted : Sorted (xs ++ ys)) :
    Sorted ys ∧ ∀ x ∈ xs, ∀ y ∈ ys, x.1 < y.1 := by
  induction xs with
  | nil => exact ⟨sorted, by intro x h; cases h⟩
  | cons a rest ih =>
    have tail := ih sorted.2
    refine ⟨tail.1, ?_⟩
    intro x member y other
    cases List.mem_cons.mp member with
    | inl first => rw [first]; exact sorted.1 y (Backup.mem_append.mpr (Or.inr other))
    | inr later => exact tail.2 x later y other

theorem sorted_take (n : Nat) (docs : List (Nat × V)) (sorted : Sorted docs) :
    Sorted (docs.take n) := by
  induction docs generalizing n with
  | nil => simp [Sorted]
  | cons doc rest ih =>
    cases n with
    | zero => simp [Sorted]
    | succ n => exact ⟨fun later m => sorted.1 later (Backup.mem_of_mem_take m), ih n sorted.2⟩

theorem sorted_no_repeats (docs : List (Nat × V)) (sorted : Sorted docs) : repeats docs = false := by
  induction docs with
  | nil => rfl
  | cons doc rest ih =>
    simp only [repeats, ih sorted.2, Bool.or_false]
    cases found : rest.any (fun other => other.1 == doc.1) with
    | false => rfl
    | true =>
      obtain ⟨other, member, same⟩ := List.any_eq_true.mp found
      have less := sorted.1 other member
      have equal : other.1 = doc.1 := by simpa using same
      omega

theorem foldl_upsert (docs past : List (Nat × V)) (sorted : Sorted (past ++ docs)) :
    docs.foldl upsert past = past ++ docs := by
  induction docs generalizing past with
  | nil => simp
  | cons doc rest ih =>
    have order := (sorted_append past (doc :: rest) sorted).2
    rw [List.foldl_cons, upsert_last past doc fun old m => order old m doc (List.mem_cons_self _ _)]
    have whole : past ++ [doc] ++ rest = past ++ doc :: rest := by simp
    rw [ih (past ++ [doc]) (by rw [whole]; exact sorted), whole]

theorem writes_sorted (rows : Nat) (positive : 0 < rows) :
    ∀ fuel (docs past : List (Nat × V)), docs.length ≤ fuel → Sorted (past ++ docs) →
      writes rows fuel past past.length (docs.map some) =
        ⟨past ++ docs, (past ++ docs).length, true⟩ := by
  intro fuel
  induction fuel with
  | zero =>
    intro docs past short _
    cases docs with
    | nil => simp [writes]
    | cons doc rest => simp at short
  | succ fuel ih =>
    intro docs past short sorted
    cases docs with
    | nil => simp [writes]
    | cons doc rest =>
      have parts := List.take_append_drop rows (doc :: rest)
      have shorter : ((doc :: rest).drop rows).length ≤ fuel := by
        rw [List.length_drop]; simp only [List.length_cons] at short ⊢; omega
      have batch : parse (((doc :: rest).map some).take rows) = some ((doc :: rest).take rows) := by
        rw [Backup.map_take]; exact parse_some _
      have clean := sorted_no_repeats _
        (sorted_take rows _ (sorted_append past (doc :: rest) sorted).1)
      have order : Sorted (past ++ (doc :: rest).take rows ++ (doc :: rest).drop rows) := by
        rw [List.append_assoc, parts]; exact sorted
      have prefix_order : Sorted (past ++ (doc :: rest).take rows) := by
        have := sorted_take (past ++ (doc :: rest).take rows).length _ order
        rwa [Backup.take_left] at this
      show writes rows (fuel + 1) past past.length (some doc :: rest.map some) = _
      unfold writes
      simp only [List.map_cons] at batch
      rw [batch]
      simp only [clean, Bool.false_eq_true, if_false]
      rw [foldl_upsert _ _ prefix_order, ← List.length_append, ← List.map_cons, Backup.map_drop,
        ih _ _ shorter order, List.append_assoc, parts]

/-- Loading a dump into a namespace that does not exist gives the same namespace, however its lines
are divided into write requests. -/
theorem load_dump (rows : Nat) (positive : 0 < rows) (space : Space S V)
    (sorted : Sorted space.docs) :
    load rows (dump space) none = (.ok space.docs.length, some space) := by
  have all := writes_sorted rows positive space.docs.length space.docs [] (Nat.le_refl _) sorted
  simp only [List.length_nil, List.nil_append] at all
  simp [load, dump, all]

/-- So does loading it into an existing namespace with the same settings and no documents. -/
theorem load_dump_into_empty (rows : Nat) (positive : 0 < rows) (space : Space S V)
    (sorted : Sorted space.docs) :
    load rows (dump space) (some ⟨space.settings, []⟩) = (.ok space.docs.length, some space) := by
  have all := writes_sorted rows positive space.docs.length space.docs [] (Nat.le_refl _) sorted
  simp only [List.length_nil, List.nil_append] at all
  have empty : ([] : List (Nat × V)).isEmpty = true := rfl
  simp [load, dump, all, empty]

/-- A namespace with documents is never changed by a load. -/
theorem load_never_overwrites (rows : Nat) (file : File S V) (space : Space S V)
    (occupied : space.docs ≠ []) : load rows file (some space) = (.refused, some space) := by
  have not_empty : space.docs.isEmpty = false := by
    cases docs : space.docs with
    | nil => exact absurd docs occupied
    | cons _ _ => rfl
  unfold load
  split <;> simp [not_empty]

/-- A dump that lost lines at its end is refused, and the namespace created for it is gone. -/
theorem truncated_load_leaves_nothing (rows : Nat) (positive : 0 < rows) (space : Space S V)
    (sorted : Sorted space.docs) (left : Nat) (short : left < space.docs.length) :
    load rows { dump space with lines := (dump space).lines.take left } none =
      (.failed left, none) := by
  have all := writes_sorted rows positive (space.docs.take left).length (space.docs.take left) []
    (Nat.le_refl _) (sorted_take left _ sorted)
  have size : (space.docs.take left).length = left := by rw [Backup.length_take]; omega
  have different : ¬ left = space.docs.length := by omega
  simp only [List.length_nil, List.nil_append, size] at all
  simp only [load, dump, Backup.map_take, List.length_map, size, all]
  simp [size, different]

theorem parse_length (lines : List (Option (Nat × V))) (docs : List (Nat × V))
    (parsed : parse lines = some docs) : lines = docs.map some := by
  induction lines generalizing docs with
  | nil => cases parsed; rfl
  | cons line rest ih =>
    cases line with
    | none => cases parsed
    | some doc =>
      cases tail : parse rest with
      | none => simp [parse, tail] at parsed
      | some others =>
        simp [parse, tail] at parsed
        rw [← parsed, ih others tail]
        rfl

theorem writes_finished (rows : Nat) :
    ∀ fuel (docs : List (Nat × V)) (loaded : Nat) (lines : List (Option (Nat × V))),
      (writes rows fuel docs loaded lines).finished = true →
      (writes rows fuel docs loaded lines).loaded = loaded + lines.length ∧
        ∀ line ∈ lines, line ≠ none := by
  intro fuel
  induction fuel with
  | zero =>
    intro docs loaded lines finished
    cases lines with
    | nil => exact ⟨rfl, by intro l h; cases h⟩
    | cons line rest => simp [writes] at finished
  | succ fuel ih =>
    intro docs loaded lines finished
    cases lines with
    | nil => exact ⟨rfl, by intro l h; cases h⟩
    | cons line rest =>
      unfold writes at finished ⊢
      split at finished
      · cases finished
      · next batch parsed =>
        split at finished
        · cases finished
        · next clean =>
          rw [if_neg clean]
          have front := parse_length _ _ parsed
          have parts := List.take_append_drop rows (line :: rest)
          obtain ⟨count, fine⟩ := ih _ _ _ finished
          constructor
          · rw [count]
            conv => rhs; rw [← parts, List.length_append, front, List.length_map]
            omega
          · intro l member
            rw [← parts, front] at member
            cases Backup.mem_append.mp member with
            | inl early =>
              obtain ⟨doc, _, same⟩ := List.mem_map.mp early
              rw [← same]; simp
            | inr late => exact fine l late

/-- A load that succeeds has read as many lines as the header says, and all of them were documents.
A file with a malformed line, a missing one or an additional one is never accepted. -/
theorem accepted_is_complete (rows : Nat) (file : File S V) (target after : Option (Space S V))
    (loaded : Nat) (accepted : load rows file target = (.ok loaded, after)) :
    ∃ settings, file.header = some (settings, file.lines.length) ∧ loaded = file.lines.length ∧
      ∀ line ∈ file.lines, line ≠ none := by
  unfold load at accepted
  split at accepted
  · cases accepted
  · next settings count header =>
    dsimp only at accepted
    generalize admitted : (match target with
      | none => true
      | some space => space.docs.isEmpty && decide (space.settings = settings)) = admits at accepted
    cases admits with
    | false => simp at accepted
    | true =>
      simp only [if_true] at accepted
      split at accepted
      · next whole =>
        obtain ⟨total, fine⟩ := writes_finished rows _ _ _ _ whole.1
        have same : _ = loaded := Outcome.ok.inj (congrArg Prod.fst accepted)
        rw [Nat.zero_add] at total
        exact ⟨settings, by rw [header, ← whole.2.1, total], by rw [← same, total], fine⟩
      · split at accepted <;> cases accepted

/-- The documents of the well-formed lines. -/
def documents : List (Option (Nat × V)) → List (Nat × V)
  | [] => []
  | none :: rest => documents rest
  | some doc :: rest => doc :: documents rest

theorem documents_append (xs ys : List (Option (Nat × V))) :
    documents (xs ++ ys) = documents xs ++ documents ys := by
  induction xs with
  | nil => rfl
  | cons line rest ih => cases line <;> simp [documents, ih]

theorem documents_some (docs : List (Nat × V)) : documents (docs.map some) = docs := by
  induction docs with
  | nil => rfl
  | cons doc rest ih => simp [documents, ih]

theorem repeats_append (xs ys : List (Nat × V)) (distinct : repeats (xs ++ ys) = false) :
    repeats ys = false ∧ ∀ x ∈ xs, ∀ y ∈ ys, x.1 ≠ y.1 := by
  induction xs with
  | nil => exact ⟨distinct, by intro x h; cases h⟩
  | cons a rest ih =>
    simp only [List.cons_append, repeats, Bool.or_eq_false_iff] at distinct
    have tail := ih distinct.2
    refine ⟨tail.1, ?_⟩
    intro x member y other same
    cases List.mem_cons.mp member with
    | inl first =>
      have found : (rest ++ ys).any (fun o => o.1 == a.1) = true :=
        List.any_eq_true.mpr ⟨y, Backup.mem_append.mpr (Or.inr other), by simp [← same, first]⟩
      exact absurd (found.symm.trans distinct.1) (by decide)
    | inr later => exact tail.2 x later y other same

theorem upsert_new (docs : List (Nat × V)) (doc : Nat × V) (new : ∀ old ∈ docs, old.1 ≠ doc.1) :
    (upsert docs doc).length = docs.length + 1 ∧
      ∀ other ∈ upsert docs doc, other = doc ∨ other ∈ docs := by
  induction docs with
  | nil => simp [upsert]
  | cons old rest ih =>
    have differs := new old (List.mem_cons_self _ _)
    have tail := ih fun o m => new o (List.mem_cons_of_mem _ m)
    unfold upsert
    split
    · exact ⟨rfl, fun other m => List.mem_cons.mp m⟩
    · rw [if_neg fun same => differs same.symm]
      refine ⟨by simp [tail.1], ?_⟩
      intro other member
      cases List.mem_cons.mp member with
      | inl first => exact Or.inr (by rw [first]; exact List.mem_cons_self _ _)
      | inr later =>
        cases tail.2 other later with
        | inl same => exact Or.inl same
        | inr h => exact Or.inr (List.mem_cons_of_mem _ h)

theorem foldl_new :
    ∀ (batch docs : List (Nat × V)), repeats batch = false →
      (∀ x ∈ docs, ∀ y ∈ batch, x.1 ≠ y.1) →
      (batch.foldl upsert docs).length = docs.length + batch.length ∧
        ∀ other ∈ batch.foldl upsert docs, other ∈ batch ∨ other ∈ docs := by
  intro batch
  induction batch with
  | nil => intro docs _ _; exact ⟨rfl, fun other m => Or.inr m⟩
  | cons doc rest ih =>
    intro docs clean new
    have one := upsert_new docs doc fun old m => new old m doc (List.mem_cons_self _ _)
    have apart := repeats_append [doc] rest clean
    have more := ih (upsert docs doc) apart.1 (by
      intro x member y later
      cases one.2 x member with
      | inl same => exact apart.2 x (by simp [same]) y later
      | inr old => exact new x old y (List.mem_cons_of_mem _ later))
    refine ⟨by rw [List.foldl_cons, more.1, one.1, List.length_cons]; omega, ?_⟩
    intro other member
    cases more.2 other member with
    | inl h => exact Or.inl (List.mem_cons_of_mem _ h)
    | inr h =>
      cases one.2 other h with
      | inl same => exact Or.inl (by simp [same])
      | inr old => exact Or.inr old

theorem writes_counts (rows : Nat) :
    ∀ fuel (docs : List (Nat × V)) (lines : List (Option (Nat × V))),
      repeats (documents lines) = false →
      (∀ x ∈ docs, ∀ y ∈ documents lines, x.1 ≠ y.1) →
      (writes rows fuel docs docs.length lines).docs.length =
        (writes rows fuel docs docs.length lines).loaded := by
  intro fuel
  induction fuel with
  | zero => intro docs lines _ _; cases lines <;> rfl
  | succ fuel ih =>
    intro docs lines distinct apart
    cases lines with
    | nil => rfl
    | cons line rest =>
      unfold writes
      split
      · rfl
      · next batch parsed =>
        split
        · rfl
        · next clean =>
          have front := parse_length _ _ parsed
          have whole : documents (line :: rest) = batch ++ documents ((line :: rest).drop rows) := by
            conv => lhs; rw [← List.take_append_drop rows (line :: rest), documents_append, front,
              documents_some]
          rw [whole] at distinct apart
          have after := repeats_append _ _ distinct
          have fold := foldl_new batch docs (by simpa using clean)
            fun x m y h => apart x m y (Backup.mem_append.mpr (Or.inl h))
          rw [← fold.1]
          apply ih _ _ after.1
          intro x member y later
          cases fold.2 x member with
          | inl fresh => exact after.2 x fresh y later
          | inr old => exact apart x old y (Backup.mem_append.mpr (Or.inr later))

/-- If a load that created its namespace fails, whatever the file holds, the namespace is gone again,
provided that no ID occurs twice in the file. -/
theorem failed_load_leaves_nothing (rows : Nat) (file : File S V) (after : Option (Space S V))
    (loaded : Nat) (distinct : repeats (documents file.lines) = false)
    (failed : load rows file none = (.failed loaded, after)) : after = none := by
  have counts := writes_counts rows file.lines.length [] file.lines distinct
    (by intro x h; cases h)
  unfold load at failed
  split at failed
  · cases failed
  · simp only [List.length_nil] at counts
    simp only [if_true] at failed
    split at failed
    · cases failed
    · simp [counts] at failed
      exact failed.2.symm

theorem upsert_self (docs : List (Nat × V)) (doc : Nat × V) : doc ∈ upsert docs doc := by
  induction docs with
  | nil => simp [upsert]
  | cons old rest ih =>
    unfold upsert
    split
    · exact List.mem_cons_self _ _
    · split
      · exact List.mem_cons_self _ _
      · exact List.mem_cons_of_mem _ ih

/-- An upsert adds one document and keeps all others, or replaces one and adds none. -/
theorem upsert_grows (docs : List (Nat × V)) (doc : Nat × V) :
    ((upsert docs doc).length = docs.length + 1 ∧ ∀ x ∈ docs, x ∈ upsert docs doc) ∨
      (upsert docs doc).length = docs.length := by
  induction docs with
  | nil => exact Or.inl ⟨rfl, by intro x h; cases h⟩
  | cons old rest ih =>
    unfold upsert
    split
    · exact Or.inl ⟨rfl, fun x m => List.mem_cons_of_mem _ m⟩
    · split
      · exact Or.inr rfl
      · cases ih with
        | inl more =>
          refine Or.inl ⟨by simp [more.1], ?_⟩
          intro x member
          cases List.mem_cons.mp member with
          | inl first => rw [first]; exact List.mem_cons_self _ _
          | inr later => exact List.mem_cons_of_mem _ (more.2 x later)
        | inr same => exact Or.inr (by simp [same])

theorem foldl_grows :
    ∀ (batch docs : List (Nat × V)),
      (batch.foldl upsert docs).length ≤ docs.length + batch.length ∧
        ((batch.foldl upsert docs).length = docs.length + batch.length →
          (∀ x ∈ docs, x ∈ batch.foldl upsert docs) ∧ ∀ x ∈ batch, x ∈ batch.foldl upsert docs) := by
  intro batch
  induction batch with
  | nil => intro docs; exact ⟨Nat.le_refl _, fun _ => ⟨fun x m => m, by intro x h; cases h⟩⟩
  | cons doc rest ih =>
    intro docs
    obtain ⟨most, all⟩ := ih (upsert docs doc)
    simp only [List.foldl_cons, List.length_cons]
    cases upsert_grows docs doc with
    | inr same => exact ⟨by omega, fun full => by omega⟩
    | inl more =>
      refine ⟨by omega, fun full => ?_⟩
      obtain ⟨kept, added⟩ := all (by omega)
      refine ⟨fun x m => kept x (more.2 x m), ?_⟩
      intro x member
      cases List.mem_cons.mp member with
      | inl first => rw [first]; exact kept doc (upsert_self docs doc)
      | inr later => exact added x later

theorem writes_grows (rows : Nat) :
    ∀ fuel (docs : List (Nat × V)) (loaded : Nat) (lines : List (Option (Nat × V))),
      (writes rows fuel docs loaded lines).docs.length + loaded ≤
          docs.length + (writes rows fuel docs loaded lines).loaded ∧
        ((writes rows fuel docs loaded lines).finished = true →
          (writes rows fuel docs loaded lines).docs.length + loaded =
            docs.length + (writes rows fuel docs loaded lines).loaded →
          (∀ x ∈ docs, x ∈ (writes rows fuel docs loaded lines).docs) ∧
            ∀ x, some x ∈ lines → x ∈ (writes rows fuel docs loaded lines).docs) := by
  intro fuel
  induction fuel with
  | zero =>
    intro docs loaded lines
    cases lines with
    | nil => exact ⟨Nat.le_refl _, fun _ _ => ⟨fun x m => m, by intro x h; cases h⟩⟩
    | cons line rest => exact ⟨Nat.le_refl _, fun finished => by simp [writes] at finished⟩
  | succ fuel ih =>
    intro docs loaded lines
    cases lines with
    | nil => exact ⟨Nat.le_refl _, fun _ _ => ⟨fun x m => m, by intro x h; cases h⟩⟩
    | cons line rest =>
      unfold writes
      split
      · exact ⟨Nat.le_refl _, fun finished => by cases finished⟩
      · next batch parsed =>
        split
        · exact ⟨Nat.le_refl _, fun finished => by cases finished⟩
        · obtain ⟨most, all⟩ := foldl_grows batch docs
          obtain ⟨more, rest_all⟩ :=
            ih (batch.foldl upsert docs) (loaded + batch.length) ((line :: rest).drop rows)
          refine ⟨by omega, fun finished full => ?_⟩
          obtain ⟨kept, added⟩ := rest_all finished (by omega)
          obtain ⟨old, new⟩ := all (by omega)
          refine ⟨fun x m => kept x (old x m), ?_⟩
          intro x member
          rw [← List.take_append_drop rows (line :: rest), parse_length _ _ parsed] at member
          cases Backup.mem_append.mp member with
          | inl early =>
            obtain ⟨doc, inside, same⟩ := List.mem_map.mp early
            rw [← Option.some.inj same]
            exact kept doc (new doc inside)
          | inr late => exact added x late

/-- A load that succeeds has lost nothing: the namespace has the settings of the file, as many
documents as the header says, and every document of the file is among them. -/
theorem accepted_loses_nothing (rows : Nat) (file : File S V) (target after : Option (Space S V))
    (loaded : Nat) (accepted : load rows file target = (.ok loaded, after)) :
    ∃ settings docs, file.header = some (settings, file.lines.length) ∧
      after = some ⟨settings, docs⟩ ∧ docs.length = file.lines.length ∧
        ∀ doc, some doc ∈ file.lines → doc ∈ docs := by
  obtain ⟨settings, header, total, _⟩ := accepted_is_complete rows file target after loaded accepted
  unfold load at accepted
  rw [header] at accepted
  dsimp only at accepted
  split at accepted
  · split at accepted
    · next whole =>
      obtain ⟨_, all⟩ := writes_grows rows file.lines.length [] 0 file.lines
      refine ⟨settings, _, header, (congrArg Prod.snd accepted).symm, whole.2.2.trans whole.2.1, ?_⟩
      exact (all whole.1 (by simpa using whole.2.2)).2
    · split at accepted <;> cases accepted
  · cases accepted

/-- A file that lost a document and has another one twice, in two write requests, is refused. -/
theorem repeated_line_refused :
    load 1 (⟨some ((), 2), [some (0, 7), some (0, 7)]⟩ : File Unit Nat) none =
      (.failed 2, some ⟨(), [(0, 7)]⟩) := by decide

/-- A limit of the product: after such a load the namespace that it created stays, since it does not
hold as many documents as were counted. -/
theorem repeated_line_leaves_namespace :
    load 1 (⟨some ((), 3), [some (0, 7), some (0, 7)]⟩ : File Unit Nat) none =
      (.failed 2, some ⟨(), [(0, 7)]⟩) := by decide

end Export

/-- Numbers separated by commas; `.` stands for none. -/
def numbers (text : String) : List Nat :=
  if text = "." then [] else (text.splitOn ",").map String.toNat!

def shown (xs : List Nat) : String :=
  if xs.isEmpty then "." else String.intercalate "," (xs.map toString)

def joined (parts : List String) : String :=
  if parts.isEmpty then "." else String.intercalate "/" parts

namespace Backup

/-- The hash of the executable model is the identity: a digest is written as its content. -/
abbrev Model := Dir Nat (List Nat)

def showManifest (m : Manifest (List Nat)) : String :=
  s!"{m.time}:{m.size}:{String.intercalate ";" (m.digests.map shown)}"

def insertText (x : String) : List String → List String
  | [] => [x]
  | y :: ys => if x < y then x :: y :: ys else y :: insertText x ys

def showDir (dir : Model) : String :=
  let files := dir.chunks.map fun (digest, chunk) => s!"{shown digest}={shown chunk}"
  s!"{joined (dir.manifests.map showManifest)} {joined (dir.named.map showManifest)} {
    joined (files.foldl (fun sorted x => insertText x sorted) [])}"

/-- One line of a trace: the directory afterwards and what the command shows. -/
def act (n : Nat) (dir : Model) (words : List String) : Model × String :=
  let recover (m : Option (Manifest (List Nat))) := match m.bind (restore id n dir) with
    | some file => shown file
    | none => "refused"
  match words with
  | ["backup", now, file] => (step id n dir (.backup now.toNat! (numbers file)), "ok")
  | ["backup-fails", count, file] =>
    (step id n dir (.backupFails count.toNat! (numbers file)), "failed")
  | ["prune", keep] =>
    (step id n dir (.prune keep.toNat!), if keep.toNat! = 0 then "refused" else "ok")
  | ["prune-fails", keep, dropped, gone] =>
    let names := (gone.splitOn "/").map numbers
    (step id n dir (.pruneFails keep.toNat! dropped.toNat! fun d => names.contains d), "failed")
  | ["rename", index] => (step id n dir (.rename index.toNat!), "ok")
  | ["damage", digest, content] =>
    (damage (numbers digest) (if content = "-" then none else some (numbers content)) dir, "ok")
  | ["restore", index] => (dir, recover (dir.manifests.drop index.toNat!).head?)
  | ["restore-named", index] => (dir, recover (dir.named.drop index.toNat!).head?)
  | _ => (dir, "unknown command")

end Backup

namespace Export

def readDoc (text : String) : Option (Nat × Nat) :=
  match text.splitOn ":" with
  | [key, value] => some (key.toNat!, value.toNat!)
  | _ => none

def readList (text : String) : List String := if text = "." then [] else text.splitOn ","

def showSpace : Option (Space Nat Nat) → String
  | none => "absent"
  | some space =>
    let docs := space.docs.map fun (key, value) => s!"{key}:{value}"
    s!"{space.settings} {if docs.isEmpty then "." else String.intercalate "," docs}"

def showFile (file : File Nat Nat) : String :=
  let header := match file.header with | some (s, count) => s!"{s}:{count}" | none => "-"
  let lines := file.lines.map fun | some (key, value) => s!"{key}:{value}" | none => "-"
  s!"{header} {if lines.isEmpty then "." else String.intercalate "," lines}"

/-- `write` upserts and deletes, `dump` shows the file, `load` loads one. The state is one target. -/
def act (space : Option (Space Nat Nat)) (words : List String) : Option (Space Nat Nat) × String :=
  match words with
  | ["space", "absent"] => (none, "ok")
  | ["space", settings, docs] =>
    let docs := (readList docs).filterMap readDoc
    (some ⟨settings.toNat!, docs.foldl upsert []⟩, "ok")
  | ["dump"] => (space, match space with | some s => showFile (dump s) | none => "absent")
  | ["load", rows, header, lines] =>
    let file : File Nat Nat := ⟨readDoc header, (readList lines).map readDoc⟩
    let (outcome, after) := load rows.toNat! file space
    (after, match outcome with
      | .refused => "refused"
      | .failed loaded => s!"failed {loaded}"
      | .ok loaded => s!"ok {loaded}")
  | _ => (space, "unknown command")

end Export

/-- Read traces of scripts/refine_backup.py from standard input; print one line for each of its lines:
the result of the command and the state after it. -/
def main : IO Unit := do
  let input ← IO.getStdin
  let mut size := 1
  let mut dir : Backup.Model := {}
  let mut space : Option (Export.Space Nat Nat) := none
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    match line.trimRight.splitOn " " with
    | ["directory", n] =>
      size := n.toNat!
      dir := {}
      IO.println "new"
    | "file" :: words =>
      let (after, outcome) := Export.act space words
      space := after
      IO.println s!"{outcome} | {Export.showSpace after}"
    | words =>
      let (after, outcome) := Backup.act size dir words
      dir := after
      IO.println s!"{outcome} | {Backup.showDir after}"
