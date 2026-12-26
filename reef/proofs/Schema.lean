import Lean

namespace SchemaEvolution

inductive Scalar where
  | string | int | uint | float | uuid | datetime | bool | bytes
  deriving DecidableEq, Repr

inductive Width where
  | f32 | f16 | i8
  deriving DecidableEq, Repr

inductive Kind where
  | scalar (s : Scalar)
  | array (s : Scalar)
  | sparse
  | dense (multi : Bool) (dims : Nat) (width : Width)
  deriving DecidableEq, Repr

inductive Metric where
  | cosine | euclidean | dot
  deriving DecidableEq, Repr

/-- A JSON number: `mantissa / 10 ^ exponent`, and whether Python reads it as a float. -/
structure Num where
  float : Bool
  mantissa : Int
  exponent : Nat
  deriving DecidableEq, Repr

inductive Tokenizer where
  | word (version : Nat)
  | cjk (index : Nat)
  | whitespace
  | pretokenized
  deriving DecidableEq, Repr

/-- A full-text language, by whether Reef has a stopword list for it. -/
inductive Language where
  | stopwords (index : Nat)
  | bare (index : Nat)
  deriving DecidableEq, Repr

/-- The settings object of `full_text_search`: `none` is an absent key, `some none` a null value. -/
structure Text where
  tokenizer : Option Tokenizer := none
  language : Option (Option Language) := none
  longest : Option (Option Num) := none
  caseSensitive : Option Bool := none
  stemming : Option Bool := none
  removeStopwords : Option Bool := none
  asciiFolding : Option Bool := none
  k1 : Option Num := none
  b : Option Num := none
  k3 : Option Num := none
  deriving DecidableEq, Repr

inductive Search where
  | off
  | on
  | config (text : Text)
  deriving DecidableEq, Repr

/-- The `ann` setting; `late` is the presence of `late_interaction: true`. -/
inductive Ann where
  | off
  | on
  | config (metric : Option Metric) (late : Bool)
  deriving DecidableEq, Repr

/-- What a schema request says about one attribute, once the keys that count as absent are gone. -/
structure Settings where
  kind : Option Kind := none
  ann : Option Ann := none
  filterable : Option Bool := none
  regex : Option Bool := none
  glob : Option Bool := none
  fuzzy : Option Bool := none
  search : Option Search := none
  sparse : Bool := false
  deriving DecidableEq, Repr

/-- What the namespace stores about one attribute. -/
structure Entry where
  kind : Kind
  ann : Option Ann := none
  filterable : Option Bool := none
  regex : Option Bool := none
  glob : Option Bool := none
  fuzzy : Option Bool := none
  search : Option Search := none
  sparse : Bool := false
  deriving DecidableEq, Repr

inductive Update where
  | drop
  | set (settings : Settings)
  deriving DecidableEq, Repr

abbrev Schema := List (String × Entry)

def find (s : Schema) (n : String) : Option Entry :=
  match s with
  | [] => none
  | (m, e) :: rest => if m = n then some e else find rest n

def put (s : Schema) (n : String) (e : Entry) : Schema :=
  match s with
  | [] => [(n, e)]
  | (m, old) :: rest => if m = n then (n, e) :: rest else (m, old) :: put rest n e

def erase (s : Schema) (n : String) : Schema := s.filter (fun p => p.1 != n)

def Kind.isVector : Kind → Bool
  | .sparse | .dense .. => true
  | _ => false

/-- Whether attributes of a type can have a filter index. -/
def Kind.filters : Kind → Bool
  | .scalar .bytes | .sparse | .dense .. => false
  | _ => true

def Kind.isText (k : Kind) : Bool := k == .scalar .string || k == .array .string

def on (setting : Option Bool) : Bool := setting == some true

def Num.positive (n : Num) : Bool := 0 < n.mantissa
def Num.unit (n : Num) : Bool := 0 ≤ n.mantissa && n.mantissa ≤ 10 ^ n.exponent
def Num.tokenLength (n : Num) : Bool := !n.float && 1 ≤ n.mantissa && n.mantissa ≤ 254

def Tokenizer.isCjk : Tokenizer → Bool
  | .cjk _ => true
  | _ => false

def Tokenizer.languageFree : Tokenizer → Bool
  | .cjk _ | .pretokenized => true
  | _ => false

def Tokenizer.unnormalized : Tokenizer → Bool
  | .whitespace | .pretokenized => true
  | _ => false

def Language.hasStopwords : Language → Bool
  | .stopwords _ => true
  | .bare _ => false

def Text.tokens (t : Text) : Tokenizer := t.tokenizer.getD (.word 4)

/-- `_full_text` for a settings object. -/
def Text.valid (t : Text) (k : Kind) : Bool :=
  (match t.language with
    | none => true
    | some none => t.tokens.languageFree
    | some (some _) => !t.tokens.languageFree) &&
  (match t.longest with
    | none => true
    | some none => t.tokens == .pretokenized
    | some (some n) => n.tokenLength) &&
  t.k1.all Num.positive && t.k3.all Num.positive && t.b.all Num.unit &&
  !(t.tokens.isCjk &&
    (on t.caseSensitive || on t.stemming || on t.removeStopwords || on t.asciiFolding)) &&
  !(t.tokens == .pretokenized && (k != .array .string || t.caseSensitive == some false)) &&
  !((t.tokens.unnormalized || on t.caseSensitive) && (on t.stemming || on t.removeStopwords)) &&
  !(on t.removeStopwords &&
    (match t.language with
      | some (some l) => !l.hasStopwords
      | _ => false))

def Search.valid (k : Kind) : Search → Bool
  | .off => true
  | .on => k.isText
  | .config t => k.isText && t.valid k

/-- The setting that is stored for a requested one: an empty object is `true` (`_explicit_ann`). -/
def Ann.explicit : Ann → Ann
  | .config none false => .on
  | ann => ann

/-- `ann` for a type when the metric of the namespace, if it is known yet, is `metric`. -/
def Ann.valid (metric : Option Metric) (k : Kind) (ann : Option Ann) : Bool :=
  match k with
  | .dense multi dims width =>
    1 ≤ dims && dims ≤ 10752 && (!multi || width == .f32) &&
    (match ann with
      | none => false
      | some .off => multi
      | some .on => !multi
      | some (.config own late) =>
        (own.isSome || metric.isSome) && late == multi && (own.isSome || late))
  | _ => ann.isNone

def defaultAnn : Kind → Option Ann
  | .dense true .. => some (.config none true)
  | .dense false .. => some .on
  | _ => none

/-- The metric and form that an `ann` setting stands for (`_canonical_ann`). -/
def Ann.meaning (metric : Option Metric) : Ann → Option (Option Metric × Bool)
  | .off => none
  | .on => some (metric, false)
  | .config own late => some (own.orElse (fun _ => metric), late)

def Entry.hasTextIndex (e : Entry) : Bool :=
  on e.regex || on e.glob || on e.fuzzy || (e.search != none && e.search != some .off)

/-- The conditions on a single attribute that do not concern its past. -/
def Entry.valid (metric : Option Metric) (n : String) (e : Entry) : Bool :=
  (n != "id" || e.kind == .scalar .string || e.kind == .scalar .uint || e.kind == .scalar .uuid) &&
  (!on e.regex || e.kind == .scalar .string) &&
  (!(on e.glob || on e.fuzzy) || e.kind.isText) &&
  e.search.all (Search.valid e.kind) &&
  (!e.sparse || e.kind == .sparse) &&
  Ann.valid metric e.kind e.ann &&
  (!on e.filterable || e.kind.filters) &&
  (n != "id" || on e.filterable) &&
  (e.filterable.isSome || (n == "vector" && !e.kind.filters))

/-- The settings of an attribute of type `kind` after `u`, with everything that `u` leaves out. -/
def overlay (n : String) (prior : Option Entry) (u : Settings) (kind : Kind) : Entry :=
  let was {α : Type} (new : Option α) (old : Entry → Option α) : Option α :=
    new.orElse (fun _ => prior.bind old)
  let bare : Entry := {
    kind
    ann := ((was u.ann Entry.ann).map Ann.explicit).orElse (fun _ => defaultAnn kind)
    regex := was u.regex Entry.regex
    glob := was u.glob Entry.glob
    fuzzy := was u.fuzzy Entry.fuzzy
    search := was u.search Entry.search
    sparse := u.sparse || (prior.map Entry.sparse).getD false }
  let given := was u.filterable Entry.filterable
  { bare with
    filterable := if kind.filters || given.isSome || n != "vector"
      then some (given.getD (kind.filters && (n == "id" || !(bare.hasTextIndex || bare.sparse)))) else none }

/-- Whether settings leave the type and the vector index of an attribute as they were. -/
def keeps (metric : Option Metric) (old spec : Entry) : Bool :=
  spec.kind == old.kind && spec.sparse == old.sparse &&
    spec.ann.map (Ann.meaning metric) == old.ann.map (Ann.meaning metric)

def defaults : Text := {
  tokenizer := some (.word 4), language := some (some (.stopwords 0))
  longest := some (some ⟨false, 39, 0⟩), caseSensitive := some false, stemming := some false
  removeStopwords := some false, asciiFolding := some false
  k1 := some ⟨true, 12, 1⟩, b := some ⟨true, 75, 2⟩, k3 := some ⟨true, 80, 1⟩ }

/-- The settings that a response shows for `full_text_search`. -/
def Text.shown (t : Text) : Text :=
  let given {α : Type} (new old : Option α) : Option α := new.orElse (fun _ => old)
  let full : Text := {
    tokenizer := some t.tokens
    language := if t.tokens.languageFree then some none else given t.language defaults.language
    longest := if t.tokens == .pretokenized then some none else given t.longest defaults.longest
    caseSensitive := if t.tokens == .pretokenized then some true
      else given t.caseSensitive defaults.caseSensitive
    stemming := given t.stemming defaults.stemming
    removeStopwords := given t.removeStopwords defaults.removeStopwords
    asciiFolding := given t.asciiFolding defaults.asciiFolding
    k1 := given t.k1 defaults.k1
    b := given t.b defaults.b
    k3 := given t.k3 defaults.k3 }
  full

def Search.shown : Option Search → Option Search
  | none | some .off => none
  | some .on => some (.config defaults)
  | some (.config t) => some (.config t.shown)

def Num.same (a b : Num) : Bool := a.mantissa * 10 ^ b.exponent == b.mantissa * 10 ^ a.exponent

def sameNum (a b : Option Num) : Bool :=
  match a, b with
  | none, none => true
  | some a, some b => a.same b
  | _, _ => false

/-- Whether two settings objects are equal when 8 and 8.0 are the same number. -/
def Text.same (a b : Text) : Bool :=
  { a with k1 := none, b := none, k3 := none } == { b with k1 := none, b := none, k3 := none } &&
    sameNum a.k1 b.k1 && sameNum a.b b.b && sameNum a.k3 b.k3

/-- The full-text setting to store: the old one if the new one stands for the same options. -/
def Search.kept (new old : Option Search) : Option Search :=
  match Search.shown new, Search.shown old with
  | some (.config a), some (.config b) => if a.same b then old else new
  | _, _ => new

/-- One iteration of the loop of `merge_schema`, for an attribute that is not dropped. -/
def mergeEntry (metric : Option Metric) (n : String) (prior : Option Entry) (u : Settings) :
    Option Entry :=
  match u.kind.orElse (fun _ => prior.map Entry.kind) with
  | none => none
  | some kind =>
    let spec := overlay n prior u kind
    if spec.valid metric n then
      match prior with
      | none => some spec
      | some old => if keeps metric old spec then some {
          spec with ann := old.ann, search := Search.kept spec.search old.search } else none
    else none

def validName (n : String) : Bool :=
  !n.data.isEmpty && n.data.head? != some '$' && n.utf8ByteSize ≤ 128

def merge (metric : Option Metric) (s : Schema) : List (String × Update) → Option Schema
  | [] => some s
  | (n, u) :: rest =>
    if validName n then
      match u with
      | .drop =>
        if n == "id" || (find s n).any (fun e => e.kind.isVector) then none
        else merge metric (erase s n) rest
      | .set settings =>
        match mergeEntry metric n (find s n) settings with
        | none => none
        | some e => merge metric (put s n e) rest
    else none

inductive Value where
  | null
  | bool (b : Bool)
  | num (n : Num)
  | str (s : String)
  | list (items : List Value)
  | object (fields : List (String × Value))
  deriving Inhabited

/-- What the Python standard library makes of a string. The theorems hold for every reading. -/
structure Reading where
  uuid : String → Bool
  datetime : String → Bool
  bytes : String → Bool
  floats : String → Option (List Num)

def Num.below (n : Num) (bound : Nat) : Bool := n.mantissa.natAbs < bound * 10 ^ n.exponent

/-- Whether an integer or float has a finite double. -/
def Num.finite (n : Num) : Bool := n.below (2 ^ 1024 - 2 ^ 970)

def Num.integer (n : Num) (low high : Int) : Bool :=
  !n.float && low ≤ n.mantissa && n.mantissa ≤ high

/-- `_precision`: whether a coordinate fits a vector type. -/
def Num.fits (n : Num) : Width → Bool
  | .f32 => n.below (2 ^ 128 - 2 ^ 103)
  | .f16 => n.below 65520
  | .i8 => n.mantissa % (10 ^ n.exponent : Nat) == 0 &&
      -128 * 10 ^ n.exponent ≤ n.mantissa && n.mantissa ≤ 127 * 10 ^ n.exponent

/-- `_scalar`: whether a value conforms to a scalar type. -/
def scalarFits (env : Reading) (k : Scalar) (filterable : Bool) (v : Value) : Bool :=
  match k, v with
  | .string, .str s => s.utf8ByteSize ≤ (if filterable then 4096 else 8388608)
  | .bool, .bool _ => true
  | .int, .num n => n.integer (-(2 ^ 63)) (2 ^ 63 - 1)
  | .uint, .num n => n.integer 0 (2 ^ 64 - 1)
  | .float, .num n => n.finite
  | .uuid, .str s => env.uuid s
  | .datetime, .str s => env.datetime s
  | .bytes, .str s => env.bytes s
  | _, _ => false

def coordinate (width : Width) : Value → Bool
  | .num n => n.fits width
  | _ => false

def coordinates (env : Reading) : Value → Option (List Value)
  | .str s => (env.floats s).map (List.map .num)
  | .list items => some items
  | _ => none

def vectorFits (env : Reading) (dims : Nat) (width : Width) (v : Value) : Bool :=
  match coordinates env v with
  | some items => items.length == dims && items.all (coordinate width)
  | none => false

/-- `_normalize_value` and `normalize_id`: whether a value conforms to a stored attribute. -/
def fits (env : Reading) (n : String) (e : Entry) (v : Value) : Bool :=
  (n != "id" || (match v with
    | .str s => s.utf8ByteSize ≤ 64
    | _ => true)) &&
  match e.kind, v with
  | .scalar k, v => scalarFits env k (e.filterable != some false) v
  | .array k, .list items => items.all (scalarFits env k (e.filterable != some false))
  | .dense false dims width, v => vectorFits env dims width v
  | .dense true dims width, .list items => items.all (vectorFits env dims width)
  | .sparse, .object fields => fields.length ≤ 4096 && fields.all (fun p => coordinate .f16 p.2)
  | _, _ => false

inductive Guess where
  | invalid
  | silent
  | is (e : Entry)
  deriving DecidableEq, Repr

def guessed (k : Kind) : Guess := .is { kind := k, filterable := some true }

def Value.isInt : Value → Bool
  | .num n => !n.float
  | _ => false
def Value.isNum : Value → Bool
  | .num _ => true
  | _ => false
def Value.isBool : Value → Bool
  | .bool _ => true
  | _ => false
def Value.isStr : Value → Bool
  | .str _ => true
  | _ => false
def Value.isNull : Value → Bool
  | .null => true
  | _ => false

/-- The attribute that a value alone establishes (`_inferred`, and the `id` and `vector` rules). -/
def guess (env : Reading) (n : String) (v : Value) : Guess :=
  if n = "id" then guessed (.scalar (if v.isStr then .string else .uint))
  else if v.isNull then .silent
  else if n = "vector" then
    match coordinates env v with
    | none => .invalid
    | some items =>
      if 1 ≤ items.length ∧ items.length ≤ 10752
      then .is { kind := .dense false items.length .f32, ann := some .on } else .invalid
  else match v with
    | .null => .silent
    | .bool _ => guessed (.scalar .bool)
    | .num n => guessed (.scalar (if n.float then .float else .int))
    | .str _ => guessed (.scalar .string)
    | .object _ => .invalid
    | .list items =>
      if items.isEmpty then .silent
      else if items.all Value.isInt then guessed (.array .int)
      else if items.all Value.isNum then guessed (.array .float)
      else if items.all Value.isBool then guessed (.array .bool)
      else if items.all Value.isStr then guessed (.array .string)
      else .invalid

/-- Whether a value leaves an attribute alone. An id is never left out. -/
def skips (n : String) (v : Value) : Bool := n != "id" && v.isNull

/-- What a value does to its attribute: `none` rejects, `some none` leaves it unknown. -/
def meet (env : Reading) (n : String) (known : Option Entry) (v : Value) : Option (Option Entry) :=
  match known with
  | some e => if skips n v || fits env n e v then some (some e) else none
  | none =>
    match guess env n v with
    | .invalid => none
    | .silent => some none
    | .is e => if fits env n e v then some (some e) else none

abbrev Cell := String × Value
abbrev Row := List Cell

def absorb (env : Reading) (s : Schema) : List Cell → Option Schema
  | [] => some s
  | (n, v) :: rest =>
    match meet env n (find s n) v with
    | none => none
    | some none => absorb env s rest
    | some (some e) => absorb env (put s n e) rest

def rowShape (row : Row) : Bool :=
  row.any (fun c => c.1 == "id") && row.length ≤ 1024 && row.all (fun c => validName c.1)

structure Namespace where
  metric : Option Metric
  schema : Schema
  deriving Repr

structure Request where
  create : Option Bool := none
  metric : Option Metric := none
  updates : List (String × Update) := []
  rows : List Row := []

/-- Whether every document needs the vector. -/
def Ann.active : Option Ann → Bool
  | none | some .off => false
  | _ => true

def Ann.needsMetric : Option Ann → Bool
  | some .on | some (.config none true) => true
  | _ => false

def carries (row : Row) (n : String) : Bool := row.any (fun c => c.1 == n && !c.2.isNull)

def withinLimits (s : Schema) : Bool :=
  s.length ≤ 1024 && (s.filter (fun p => p.2.kind.isVector)).length ≤ 8

/-- The conditions on the outcome of a whole request. -/
def closes (old : Option Namespace) (metric : Option Metric) (rows : List Row) (s : Schema) : Bool :=
  withinLimits s &&
  s.all (fun p =>
    (metric.isSome || !Ann.needsMetric p.2.ann) &&
    (!Ann.active p.2.ann || rows.all (fun row => carries row p.1)) &&
    (match old with
      | none => true
      | some ns => !p.2.kind.isVector || (find ns.schema p.1).any (fun e => e.kind.isVector)))

def mayExist (old : Option Namespace) (q : Request) : Bool :=
  match old with
  | some _ => true
  | none => q.create != some false && (!q.rows.isEmpty ||
      (q.create == some true && q.updates.any (fun p => p.1 == "id" && p.2 != .drop)))

def chosenMetric (old : Option Namespace) (q : Request) : Option (Option Metric) :=
  if q.metric = some .dot then none else
  match old.bind Namespace.metric, q.metric with
  | some m, some new => if new = m then some (some m) else none
  | some m, none => some (some m)
  | none, new => some new

/-- One write request: `none` rejects it. -/
def step (env : Reading) (old : Option Namespace) (q : Request) : Option Namespace :=
  if mayExist old q && q.rows.all rowShape then
    match chosenMetric old q with
    | none => none
    | some metric =>
      match merge metric ((old.map Namespace.schema).getD []) q.updates with
      | none => none
      | some merged =>
        match absorb env merged q.rows.join with
        | none => none
        | some s => if closes old metric q.rows s then some { metric, schema := s } else none
  else none

/-- The namespace after a request, which a rejected request leaves alone. -/
def commit (env : Reading) (old : Option Namespace) (q : Request) : Option Namespace :=
  (step env old q).orElse (fun _ => old)

def history (env : Reading) (old : Option Namespace) : List Request → Option Namespace
  | [] => old
  | q :: rest => history env (commit env old q) rest

def Ann.shown (metric : Option Metric) : Ann → Ann
  | .off => .off
  | .on => .config metric false
  | .config own late => .config (own.orElse (fun _ => metric)) late

/-- `public_schema` with `metadata=True`: the schema in the metadata of a namespace. -/
def metadataEntry (metric : Option Metric) (n : String) (e : Entry) : Settings := {
  kind := some e.kind
  ann := e.ann.map (Ann.shown metric)
  filterable := if n = "id" then none else e.filterable
  regex := e.regex, glob := e.glob, fuzzy := e.fuzzy
  search := Search.shown e.search
  sparse := e.sparse }

/-- `public_schema` otherwise: the answer of the schema endpoint, which leaves out `sparse_knn`. -/
def publicEntry (n : String) (e : Entry) : Settings := {
  kind := some e.kind, ann := e.ann
  filterable := if n = "id" then none else e.filterable
  regex := e.regex, glob := e.glob, fuzzy := e.fuzzy
  search := Search.shown e.search }

def metadata (metric : Option Metric) (s : Schema) : List (String × Settings) :=
  s.map (fun p => (p.1, metadataEntry metric p.1 p.2))

def published (s : Schema) : List (String × Settings) :=
  s.map (fun p => (p.1, publicEntry p.1 p.2))

def asUpdates (wire : List (String × Settings)) : List (String × Update) :=
  wire.map (fun p => (p.1, .set p.2))

theorem find_put (s : Schema) (n m : String) (e : Entry) :
    find (put s n e) m = if n = m then some e else find s m := by
  induction s with
  | nil => simp [put, find]
  | cons p rest ih =>
    obtain ⟨k, old⟩ := p
    by_cases h : k = n
    · subst h
      by_cases g : k = m <;> simp [put, find, g]
    · by_cases g : k = m
      · subst g; simp [put, find, h, Ne.symm h]
      · simp [put, find, h, g, ih]

theorem find_erase (s : Schema) (n m : String) :
    find (erase s n) m = if n = m then none else find s m := by
  induction s with
  | nil => simp [erase, find]
  | cons p rest ih =>
    obtain ⟨k, old⟩ := p
    unfold erase at ih ⊢
    by_cases h : k = n
    · subst h
      have same : (k != k) = false := by simp
      by_cases g : k = m
      · simp only [List.filter, same, ih, if_pos g]
      · simp only [List.filter, same, ih, if_neg g, find]
    · have other : (k != n) = true := by simp [bne, beq_false_of_ne h]
      by_cases g : k = m
      · subst g; simp [find, Ne.symm h, List.filter, other]
      · simp [find, g, List.filter, ih, other]

/-- The past of an attribute that survives every accepted request: its type and its vector index. -/
def SameType (a b : Entry) : Prop := b.kind = a.kind ∧ b.ann = a.ann ∧ b.sparse = a.sparse

theorem SameType.refl (a : Entry) : SameType a a := ⟨rfl, rfl, rfl⟩

theorem SameType.trans {a b c : Entry} (h : SameType a b) (g : SameType b c) : SameType a c :=
  ⟨g.1.trans h.1, g.2.1.trans h.2.1, g.2.2.trans h.2.2⟩

/-- Changing the settings of a known attribute cannot change its type, `ann` or `sparse_knn`. -/
theorem settings_keep_type {metric : Option Metric} {n : String} {old e : Entry} {u : Settings}
    (h : mergeEntry metric n (some old) u = some e) : SameType old e := by
  unfold mergeEntry at h
  split at h
  · simp at h
  · dsimp only at h
    split at h
    · split at h
      · rename_i ok
        simp only [keeps, Bool.and_eq_true, beq_iff_eq] at ok
        simp only [Option.some.injEq] at h
        subst h
        exact ⟨ok.1.1, rfl, ok.1.2⟩
      · simp at h
    · simp at h

theorem merge_keeps {metric : Option Metric} {us : List (String × Update)} {s t : Schema}
    {n : String} {e : Entry} (h : merge metric s us = some t) (known : find s n = some e)
    (kept : (n, Update.drop) ∉ us) : ∃ e', find t n = some e' ∧ SameType e e' := by
  induction us generalizing s e with
  | nil =>
    simp only [merge, Option.some.injEq] at h
    exact ⟨e, h ▸ known, SameType.refl e⟩
  | cons p rest ih =>
    obtain ⟨m, u⟩ := p
    have tail : (n, Update.drop) ∉ rest := fun g => kept (List.mem_cons_of_mem _ g)
    unfold merge at h
    split at h
    · cases u with
      | drop =>
        simp only at h
        split at h
        · simp at h
        · have other : m ≠ n := fun g => kept (g ▸ List.mem_cons_self _ _)
          exact ih h (by rw [find_erase, if_neg other]; exact known) tail
      | set settings =>
        simp only at h
        split at h
        · simp at h
        · rename_i e₁ merged
          by_cases g : m = n
          · subst g
            rw [known] at merged
            obtain ⟨e', found, same⟩ := ih h (by rw [find_put, if_pos rfl]) tail
            exact ⟨e', found, (settings_keep_type merged).trans same⟩
          · exact ih h (by rw [find_put, if_neg g]; exact known) tail
    · simp at h

/-- A vector attribute and the id cannot be dropped, so no request has to be excluded for them. -/
theorem merge_keeps_permanent {metric : Option Metric} {us : List (String × Update)} {s t : Schema}
    {n : String} {e : Entry} (h : merge metric s us = some t) (known : find s n = some e)
    (permanent : n = "id" ∨ e.kind.isVector = true) :
    ∃ e', find t n = some e' ∧ SameType e e' := by
  induction us generalizing s e with
  | nil =>
    simp only [merge, Option.some.injEq] at h
    exact ⟨e, h ▸ known, SameType.refl e⟩
  | cons p rest ih =>
    obtain ⟨m, u⟩ := p
    unfold merge at h
    split at h
    · cases u with
      | drop =>
        simp only at h
        split at h
        · simp at h
        · rename_i allowed
          have other : m ≠ n := by
            intro g
            subst g
            rw [known] at allowed
            cases permanent with
            | inl g => simp [g] at allowed
            | inr g => simp [g, Option.any] at allowed
          exact ih h (by rw [find_erase, if_neg other]; exact known) permanent
      | set settings =>
        simp only at h
        split at h
        · simp at h
        · rename_i e₁ merged
          by_cases g : m = n
          · subst g
            rw [known] at merged
            have same := settings_keep_type merged
            obtain ⟨e', found, after⟩ := ih h (by rw [find_put, if_pos rfl])
              (permanent.imp id (fun v => by rw [same.1]; exact v))
            exact ⟨e', found, same.trans after⟩
          · exact ih h (by rw [find_put, if_neg g]; exact known) permanent
    · simp at h

/-- An attribute that no update names stays precisely as it is. -/
theorem merge_frame {metric : Option Metric} {us : List (String × Update)} {s t : Schema}
    {n : String} (h : merge metric s us = some t) (unnamed : ∀ u, (n, u) ∉ us) :
    find t n = find s n := by
  induction us generalizing s with
  | nil => simp only [merge, Option.some.injEq] at h; rw [h]
  | cons p rest ih =>
    obtain ⟨m, u⟩ := p
    have other : m ≠ n := fun g => unnamed u (g ▸ List.mem_cons_self _ _)
    have tail : ∀ u, (n, u) ∉ rest := fun u g => unnamed u (List.mem_cons_of_mem _ g)
    unfold merge at h
    split at h
    · cases u with
      | drop =>
        simp only at h
        split at h
        · simp at h
        · rw [ih h tail, find_erase, if_neg other]
      | set settings =>
        simp only at h
        split at h
        · simp at h
        · rw [ih h tail, find_put, if_neg other]
    · simp at h

def column (n : String) (cells : List Cell) : List Value :=
  (cells.filter (fun c => c.1 == n)).map Prod.snd

/-- The values of one attribute, met one after the other. -/
def settle (env : Reading) (n : String) (known : Option Entry) : List Value → Option (Option Entry)
  | [] => some known
  | v :: rest => (meet env n known v).bind (fun after => settle env n after rest)

theorem meet_known {env : Reading} {n : String} {e : Entry} {v : Value} {r : Option Entry}
    (h : meet env n (some e) v = some r) : r = some e := by
  unfold meet at h
  simp only at h
  split at h <;> simp_all

/-- Attributes do not influence each other while the rows of a batch are read. -/
theorem absorb_columns {env : Reading} {cells : List Cell} {s t : Schema}
    (h : absorb env s cells = some t) (n : String) :
    settle env n (find s n) (column n cells) = some (find t n) := by
  induction cells generalizing s with
  | nil => simp only [absorb, Option.some.injEq] at h; simp [column, settle, h]
  | cons c rest ih =>
    obtain ⟨m, v⟩ := c
    unfold absorb at h
    by_cases g : m = n
    · subst g
      have shape : column m ((m, v) :: rest) = v :: column m rest := by simp [column, List.filter]
      rw [shape]
      unfold settle
      split at h
      · simp at h
      · rename_i met
        rw [met]
        have unknown : find s m = none := by
          cases f : find s m with
          | none => rfl
          | some e => rw [f] at met; have := meet_known met; simp at this
        have := ih h
        rw [unknown] at this
        exact this
      · rename_i e met
        rw [met]
        have := ih h
        rw [find_put, if_pos rfl] at this
        exact this
    · have shape : column n ((m, v) :: rest) = column n rest := by
        simp [column, List.filter, beq_false_of_ne g]
      rw [shape]
      split at h
      · simp at h
      · exact ih h
      · have := ih h
        rw [find_put, if_neg g] at this
        exact this

theorem absorb_total {env : Reading} {cells : List Cell} {s : Schema}
    (h : ∀ n, (settle env n (find s n) (column n cells)).isSome = true) :
    ∃ t, absorb env s cells = some t := by
  induction cells generalizing s with
  | nil => exact ⟨s, rfl⟩
  | cons c rest ih =>
    obtain ⟨m, v⟩ := c
    have here := h m
    have shape : column m ((m, v) :: rest) = v :: column m rest := by simp [column, List.filter]
    rw [shape] at here
    unfold settle at here
    unfold absorb
    have others : ∀ n, m ≠ n → column n ((m, v) :: rest) = column n rest := by
      intro n g; simp [column, List.filter, beq_false_of_ne g]
    split
    · rename_i met; rw [met] at here; simp at here
    · rename_i met
      rw [met] at here
      have unknown : find s m = none := by
        cases f : find s m with
        | none => rfl
        | some e => rw [f] at met; have := meet_known met; simp at this
      apply ih
      intro n
      by_cases g : m = n
      · subst g; rw [unknown]; exact here
      · have := h n; rw [others n g] at this; exact this
    · rename_i e met
      rw [met] at here
      apply ih
      intro n
      rw [find_put]
      by_cases g : m = n
      · subst g; rw [if_pos rfl]; exact here
      · have := h n; rw [others n g] at this; rw [if_neg g]; exact this

theorem settle_known {env : Reading} {n : String} {e : Entry} {vs : List Value} :
    settle env n (some e) vs =
      if vs.all (fun v => skips n v || fits env n e v) then some (some e) else none := by
  induction vs with
  | nil => simp [settle]
  | cons v rest ih =>
    unfold settle meet
    by_cases h : (skips n v || fits env n e v) = true
    · simp only [h, if_true, Option.bind, ih, List.all_cons, Bool.true_and]
    · simp only [h, if_false, Option.bind, List.all_cons, Bool.false_and]

/-- Documents never change what the namespace already knows about an attribute. -/
theorem rows_keep_known {env : Reading} {cells : List Cell} {s t : Schema} {n : String} {e : Entry}
    (h : absorb env s cells = some t) (known : find s n = some e) : find t n = some e := by
  have := absorb_columns h n
  rw [known, settle_known] at this
  split at this <;> simp_all

theorem rows_conform {env : Reading} {cells : List Cell} {s t : Schema} {n : String} {e : Entry}
    {v : Value} (h : absorb env s cells = some t) (known : find s n = some e)
    (sent : (n, v) ∈ cells) : (skips n v || fits env n e v) = true := by
  have := absorb_columns h n
  rw [known, settle_known] at this
  split at this
  · rename_i all
    exact List.all_eq_true.mp all v
      (List.mem_map.mpr ⟨(n, v), List.mem_filter.mpr ⟨sent, by simp⟩, rfl⟩)
  · simp at this
theorem meet_guess {env : Reading} {n : String} {v : Value} {e : Entry}
    (h : meet env n none v = some (some e)) : guess env n v = .is e ∧ fits env n e v = true := by
  unfold meet at h
  simp only at h
  split at h
  · simp at h
  · simp at h
  · split at h <;> simp_all

theorem settle_unknown {env : Reading} {n : String} {vs : List Value} {r : Option Entry}
    (h : settle env n none vs = some r) :
    match r with
    | none => ∀ v ∈ vs, guess env n v = .silent
    | some e => (∃ v ∈ vs, guess env n v = .is e) ∧
        ∀ v ∈ vs, guess env n v = .silent ∨ (skips n v || fits env n e v) = true := by
  induction vs with
  | nil => simp only [settle, Option.some.injEq] at h; subst h; simp
  | cons v rest ih =>
    unfold settle at h
    cases met : meet env n none v with
    | none => rw [met] at h; simp [Option.bind] at h
    | some known =>
      rw [met] at h
      simp only [Option.bind] at h
      cases known with
      | none =>
        have silent : guess env n v = .silent := by
          unfold meet at met
          simp only at met
          split at met
          · simp at met
          · assumption
          · split at met <;> simp at met
        have tail := ih h
        cases r with
        | none =>
          intro w mem
          cases mem with
          | head => exact silent
          | tail _ mem => exact tail w mem
        | some e =>
          obtain ⟨⟨w, mem, hw⟩, all⟩ := tail
          refine ⟨⟨w, List.mem_cons_of_mem _ mem, hw⟩, ?_⟩
          intro x mem
          cases mem with
          | head => exact Or.inl silent
          | tail _ mem => exact all x mem
      | some e =>
        obtain ⟨guessed, fit⟩ := meet_guess met
        rw [settle_known] at h
        split at h
        · rename_i all
          simp only [Option.some.injEq] at h
          subst h
          refine ⟨⟨v, List.mem_cons_self _ _, guessed⟩, ?_⟩
          intro x mem
          cases mem with
          | head => exact Or.inr (by simp [fit])
          | tail _ mem => exact Or.inr (List.all_eq_true.mp all x mem)
        · simp at h

theorem vector_length {env : Reading} {n dims : Nat} {name : String} {v : Value} {items : List Value}
    {e : Entry} (decoded : coordinates env v = some items) (kind : e.kind = .dense false n .f32)
    (h : fits env name e v = true) (length : items.length = dims) : dims = n := by
  have fit : vectorFits env n .f32 v = true := by
    unfold fits at h
    rw [kind] at h
    cases v <;> simp_all
  unfold vectorFits at fit
  rw [decoded] at fit
  simp only [Bool.and_eq_true, beq_iff_eq] at fit
  exact length.symm.trans fit.1

theorem guess_kinds {env : Reading} {n : String} {v : Value} {e : Entry}
    (plain : n ≠ "id") (other : n ≠ "vector") (h : guess env n v = .is e) :
    (e = { kind := .scalar .bool, filterable := some true } ∧ ∃ b, v = .bool b) ∨
    (e = { kind := .scalar .int, filterable := some true } ∧ ∃ x, v = .num x ∧ x.float = false) ∨
    (e = { kind := .scalar .float, filterable := some true } ∧ ∃ x, v = .num x ∧ x.float = true) ∨
    (e = { kind := .scalar .string, filterable := some true } ∧ ∃ s, v = .str s) ∨
    ∃ items, v = .list items ∧ items ≠ [] ∧ (
      (e = { kind := .array .int, filterable := some true } ∧ items.all Value.isInt = true) ∨
      (e = { kind := .array .float, filterable := some true } ∧ items.all Value.isInt = false ∧
        items.all Value.isNum = true) ∨
      (e = { kind := .array .bool, filterable := some true } ∧ items.all Value.isBool = true) ∨
      (e = { kind := .array .string, filterable := some true } ∧ items.all Value.isStr = true)) := by
  unfold guess at h
  rw [if_neg plain, if_neg other] at h
  cases v with
  | null => simp [Value.isNull] at h
  | bool b => simp [Value.isNull, guessed] at h; simp [← h]
  | num x =>
    cases f : x.float <;> simp [Value.isNull, guessed, f] at h <;> simp [← h, f]
  | str s => simp [Value.isNull, guessed] at h; simp [← h]
  | object fields => simp [Value.isNull] at h
  | list items =>
    simp only [Value.isNull, Bool.false_eq_true, if_false] at h
    refine Or.inr (Or.inr (Or.inr (Or.inr ⟨items, rfl, ?_⟩)))
    split at h
    · simp at h
    · rename_i some
      refine ⟨fun g => some (by rw [g]; rfl), ?_⟩
      split at h
      · rename_i g; simp only [guessed, Guess.is.injEq] at h; exact Or.inl ⟨h.symm, g⟩
      · rename_i g₁
        split at h
        · rename_i g; simp only [guessed, Guess.is.injEq] at h
          exact Or.inr (Or.inl ⟨h.symm, Bool.eq_false_iff.mpr g₁, g⟩)
        · split at h
          · rename_i g; simp only [guessed, Guess.is.injEq] at h
            exact Or.inr (Or.inr (Or.inl ⟨h.symm, g⟩))
          · split at h
            · rename_i g; simp only [guessed, Guess.is.injEq] at h
              exact Or.inr (Or.inr (Or.inr ⟨h.symm, g⟩))
            · simp at h

theorem all_mono {p q : Value → Bool} {items : List Value} (h : items.all p = true)
    (imp : ∀ v, p v = true → q v = true) : items.all q = true :=
  List.all_eq_true.mpr (fun v mem => imp v (List.all_eq_true.mp h v mem))

theorem all_clash {p q : Value → Bool} {items : List Value} (some : items ≠ [])
    (h : items.all p = true) (g : items.all q = true)
    (clash : ∀ v, p v = true → q v = true → False) : False := by
  cases items with
  | nil => exact some rfl
  | cons v rest => simp only [List.all_cons, Bool.and_eq_true] at h g; exact clash v h.1 g.1

theorem scalar_int {env : Reading} {b : Bool} (v : Value) (h : scalarFits env .int b v = true) :
    v.isInt = true := by
  cases v <;> simp_all [scalarFits, Value.isInt, Num.integer]

theorem scalar_float {env : Reading} {b : Bool} (v : Value) (h : scalarFits env .float b v = true) :
    v.isNum = true := by
  cases v <;> simp_all [scalarFits, Value.isNum]

theorem scalar_bool {env : Reading} {b : Bool} (v : Value) (h : scalarFits env .bool b v = true) :
    v.isBool = true := by
  cases v <;> simp_all [scalarFits, Value.isBool]

theorem scalar_string {env : Reading} {b : Bool} (v : Value)
    (h : scalarFits env .string b v = true) : v.isStr = true := by
  cases v <;> simp_all [scalarFits, Value.isStr]

theorem num_of_int (v : Value) (h : v.isInt = true) : v.isNum = true := by
  cases v <;> simp_all [Value.isInt, Value.isNum]

/-- Two values that each conform to the type inferred from the other infer the same type. -/
theorem guesses_agree {env : Reading} {n : String} {v w : Value} {a b : Entry}
    (hv : guess env n v = .is a) (hw : guess env n w = .is b)
    (fw : fits env n a w = true) (fv : fits env n b v = true) : a = b := by
  by_cases id : n = "id"
  · subst id
    simp only [guess, if_true, guessed, Guess.is.injEq] at hv hw
    subst hv; subst hw
    cases v <;> cases w <;> simp_all [fits, scalarFits, Value.isStr]
  · by_cases vec : n = "vector"
    · subst vec
      unfold guess at hv hw
      simp only [if_neg id, if_true] at hv hw
      split at hv
      · simp at hv
      · split at hw
        · simp at hw
        · split at hv
          · simp at hv
          · rename_i xs _
            split at hw
            · simp at hw
            · rename_i ys dy
              split at hv
              · split at hw
                · simp only [Guess.is.injEq] at hv hw
                  subst hv; subst hw
                  have := vector_length
                    (e := { kind := .dense false xs.length .f32, ann := some .on }) dy rfl fw rfl
                  rw [this]
                · simp at hw
              · simp at hv
    · have fw' := fw
      have fv' := fv
      rcases guess_kinds id vec hv with ⟨ea, b, rfl⟩ | ⟨ea, x, rfl, fx⟩ | ⟨ea, x, rfl, fx⟩ |
        ⟨ea, s, rfl⟩ | ⟨xs, rfl, _, hx⟩ <;>
      rcases guess_kinds id vec hw with ⟨eb, c, rfl⟩ | ⟨eb, y, rfl, fy⟩ | ⟨eb, y, rfl, fy⟩ |
        ⟨eb, t, rfl⟩ | ⟨ys, rfl, ny, hy⟩ <;>
      first
        | exact ea.trans eb.symm
        | (subst ea; subst eb; simp [fits, scalarFits, Num.integer, fx] at fv; done)
        | (subst ea; subst eb; simp [fits, scalarFits, Num.integer, fy] at fw; done)
        | (subst ea; simp [fits, scalarFits] at fw; done)
        | (subst eb; simp [fits, scalarFits] at fv; done)
        | skip
      rcases hx with ⟨ea, _⟩ | ⟨ea, hx', _⟩ | ⟨ea, _⟩ | ⟨ea, _⟩ <;>
      rcases hy with ⟨eb, hy⟩ | ⟨eb, hy', hy⟩ | ⟨eb, hy⟩ | ⟨eb, hy⟩ <;>
      first
        | exact ea.trans eb.symm
        | (exfalso
           subst ea; subst eb
           simp only [fits, Bool.and_eq_true] at fw fv
           have p := fw.2
           have q := fv.2
           first
             | (have := all_mono p scalar_int; rw [hy'] at this; simp at this; done)
             | (have := all_mono q scalar_int; rw [hx'] at this; simp at this; done)
             | exact all_clash ny hy (all_mono p scalar_int) (by intro v; cases v <;> simp [Value.isInt, Value.isBool, Value.isStr])
             | exact all_clash ny hy (all_mono p scalar_float) (by intro v; cases v <;> simp [Value.isNum, Value.isBool, Value.isStr])
             | exact all_clash ny hy (all_mono p scalar_bool) (by intro v; cases v <;> simp [Value.isNum, Value.isInt, Value.isBool, Value.isStr])
             | exact all_clash ny hy (all_mono p scalar_string) (by intro v; cases v <;> simp [Value.isNum, Value.isInt, Value.isBool, Value.isStr]))

/-- Two orders of the same values that are both accepted establish the same attribute. -/
theorem settled_agree {env : Reading} {n : String} {vs ws : List Value} {known a b : Option Entry}
    (same : ∀ v, v ∈ vs ↔ v ∈ ws) (h : settle env n known vs = some a)
    (g : settle env n known ws = some b) : a = b := by
  cases known with
  | some e =>
    rw [settle_known] at h g
    split at h <;> split at g <;> simp_all
  | none =>
    have hv := settle_unknown h
    have hw := settle_unknown g
    cases a with
    | none =>
      cases b with
      | none => rfl
      | some e =>
        obtain ⟨⟨w, mem, hw⟩, _⟩ := hw
        have := hv w ((same w).mpr mem)
        simp [hw] at this
    | some a =>
      obtain ⟨⟨v, vmem, gv⟩, allv⟩ := hv
      cases b with
      | none => have := hw v ((same v).mp vmem); simp [gv] at this
      | some b =>
        obtain ⟨⟨w, wmem, gw⟩, allw⟩ := hw
        have noskip : ∀ x e, guess env n x = .is e → skips n x = false := by
          intro x e gx
          cases sk : skips n x with
          | false => rfl
          | true =>
            simp only [skips, Bool.and_eq_true, bne_iff_ne] at sk
            simp [guess, sk.1, sk.2] at gx
        have fw := allv w ((same w).mpr wmem)
        have fv := allw v ((same v).mp vmem)
        simp only [gw, noskip w b gw, Bool.false_or, false_or] at fw
        simp only [gv, noskip v a gv, Bool.false_or, false_or] at fv
        rw [guesses_agree gv gw (by simpa using fw) (by simpa using fv)]

/-- If every value of a column infers the same attribute, its order cannot matter. -/
theorem uniform_settles {env : Reading} {n : String} {vs ws : List Value} {known a : Option Entry}
    (same : ∀ v, v ∈ vs ↔ v ∈ ws) (h : settle env n known vs = some a)
    (uniform : known = none → ∃ e, ∀ v ∈ vs, skips n v = true ∨ guess env n v = .is e) :
    settle env n known ws = some a := by
  cases known with
  | some e =>
    rw [settle_known] at h ⊢
    split at h
    · rename_i all
      have : ws.all (fun v => skips n v || fits env n e v) = true :=
        List.all_eq_true.mpr (fun v mem => List.all_eq_true.mp all v ((same v).mpr mem))
      rw [if_pos this]; exact h
    · simp at h
  | none =>
    obtain ⟨e, all⟩ := uniform rfl
    have hv := settle_unknown h
    have silent : ∀ v, skips n v = true → guess env n v = .silent := by
      intro v sk
      simp only [skips, Bool.and_eq_true, bne_iff_ne] at sk
      simp [guess, sk.1, sk.2]
    have total : ∃ b, settle env n none ws = some b := by
      have good : ∀ v ∈ ws, skips n v = true ∨ (guess env n v = .is e ∧ fits env n e v = true) := by
        intro v mem
        have mem := (same v).mpr mem
        cases all v mem with
        | inl sk => exact Or.inl sk
        | inr gv =>
          refine Or.inr ⟨gv, ?_⟩
          cases a with
          | none => have := hv v mem; simp [gv] at this
          | some a =>
            obtain ⟨⟨w, wmem, gw⟩, allv⟩ := hv
            have ew : a = e := by
              cases all w wmem with
              | inl sk => simp [silent w sk] at gw
              | inr g => rw [g] at gw; simpa using gw.symm
            subst ew
            have := allv v mem
            simp only [gv, false_or] at this
            cases sk : skips n v with
            | true => simp [silent v sk] at gv
            | false => simpa [sk] using this
      clear all same h hv
      induction ws with
      | nil => exact ⟨none, rfl⟩
      | cons v rest ih =>
        have tail := ih (fun v mem => good v (List.mem_cons_of_mem _ mem))
        unfold settle
        cases good v (List.mem_cons_self _ _) with
        | inl sk =>
          have : meet env n none v = some none := by simp [meet, silent v sk]
          rw [this]; exact tail
        | inr g =>
          have : meet env n none v = some (some e) := by simp [meet, g.1, g.2]
          rw [this]
          simp only [Option.bind]
          rw [settle_known, if_pos]
          · exact ⟨_, rfl⟩
          · refine List.all_eq_true.mpr (fun w mem => ?_)
            cases good w (List.mem_cons_of_mem _ mem) with
            | inl sk => simp [sk]
            | inr g => simp [g.2]
    obtain ⟨b, hb⟩ := total
    rw [hb, settled_agree same h hb]
theorem mem_joined {rows : List Row} {c : Cell} : c ∈ rows.join ↔ ∃ row ∈ rows, c ∈ row := by
  induction rows with
  | nil => simp [List.join]
  | cons row rest ih =>
    have split : ∀ xs ys : List Cell, c ∈ xs ++ ys ↔ c ∈ xs ∨ c ∈ ys := by
      intro xs ys
      induction xs with
      | nil => simp
      | cons x xs ih => simp [ih, or_assoc]
    simp only [List.join, split, ih, List.mem_cons, exists_eq_or_imp]

theorem column_same {rows rows' : List Row} (same : ∀ r, r ∈ rows ↔ r ∈ rows') (n : String)
    (v : Value) : v ∈ column n rows.join ↔ v ∈ column n rows'.join := by
  have one : ∀ a b : List Row, (∀ r, r ∈ a ↔ r ∈ b) → v ∈ column n a.join → v ∈ column n b.join := by
    intro a b same h
    obtain ⟨c, mem, eq⟩ := List.mem_map.mp h
    obtain ⟨mem, at_⟩ := List.mem_filter.mp mem
    obtain ⟨row, r, inside⟩ := mem_joined.mp mem
    exact List.mem_map.mpr
      ⟨c, List.mem_filter.mpr ⟨mem_joined.mpr ⟨row, (same row).mp r, inside⟩, at_⟩, eq⟩
  exact ⟨one _ _ same, one _ _ (fun r => (same r).symm)⟩

/-- Every attribute name occurs once in the schema. -/
def Distinct : Schema → Prop
  | [] => True
  | (n, _) :: rest => find rest n = none ∧ Distinct rest

theorem distinct_put {s : Schema} (n : String) (e : Entry) (h : Distinct s) :
    Distinct (put s n e) := by
  induction s with
  | nil => simp [put, Distinct, find]
  | cons p rest ih =>
    obtain ⟨m, old⟩ := p
    unfold put
    split
    · rename_i g; subst g; exact h
    · rename_i g
      exact ⟨by rw [find_put, if_neg (Ne.symm g)]; exact h.1, ih h.2⟩

theorem distinct_erase {s : Schema} (n : String) (h : Distinct s) : Distinct (erase s n) := by
  induction s with
  | nil => exact h
  | cons p rest ih =>
    obtain ⟨m, old⟩ := p
    have tail := ih h.2
    unfold erase at tail ⊢
    by_cases g : m = n
    · subst g; simpa [List.filter] using tail
    · have other : (m != n) = true := by simp [bne, beq_false_of_ne g]
      simp only [List.filter, other]
      refine ⟨?_, tail⟩
      have := find_erase rest n m
      unfold erase at this
      rw [this, if_neg (Ne.symm g)]; exact h.1

theorem mem_find {s : Schema} (h : Distinct s) (n : String) (e : Entry) :
    (n, e) ∈ s ↔ find s n = some e := by
  induction s with
  | nil => simp [find]
  | cons p rest ih =>
    obtain ⟨m, old⟩ := p
    unfold find
    by_cases g : m = n
    · subst g
      rw [if_pos rfl]
      constructor
      · intro mem
        cases mem with
        | head => rfl
        | tail _ mem => have := (ih h.2).mp mem; rw [h.1] at this; simp at this
      · intro eq; simp only [Option.some.injEq] at eq; subst eq; exact List.mem_cons_self _ _
    · rw [if_neg g, ← ih h.2]
      constructor
      · intro mem
        cases mem with
        | head => exact absurd rfl g
        | tail _ mem => exact mem
      · exact List.mem_cons_of_mem _

def count (p : String × Entry → Bool) (s : Schema) : Nat := (s.filter p).length

theorem erase_absent {s : Schema} {n : String} (h : find s n = none) : erase s n = s := by
  induction s with
  | nil => rfl
  | cons q rest ih =>
    obtain ⟨m, old⟩ := q
    unfold find at h
    split at h
    · simp at h
    · rename_i g
      have other : (m != n) = true := by simp [bne, beq_false_of_ne g]
      have := ih h
      unfold erase at this ⊢
      simp only [List.filter, other, this]

theorem count_erase {p : String × Entry → Bool} {s : Schema} {n : String} {e : Entry}
    (h : Distinct s) (known : find s n = some e) :
    count p s = count p (erase s n) + (if p (n, e) then 1 else 0) := by
  induction s with
  | nil => simp [find] at known
  | cons q rest ih =>
    obtain ⟨m, old⟩ := q
    unfold find at known
    by_cases g : m = n
    · subst g
      simp only [if_true, Option.some.injEq] at known
      subst known
      have same : (m != m) = false := by simp
      have gone := erase_absent h.1
      unfold erase at gone ⊢
      simp only [List.filter, same, gone, count]
      cases p (m, old) <;> simp
    · rw [if_neg g] at known
      have other : (m != n) = true := by simp [bne, beq_false_of_ne g]
      have := ih h.2 known
      unfold erase count at this ⊢
      simp only [List.filter, other]
      cases p (m, old)
      · simpa using this
      · simp only [List.length_cons, this]; omega

theorem count_same {p : String × Entry → Bool} {s t : Schema} (hs : Distinct s) (ht : Distinct t)
    (same : ∀ n, find s n = find t n) : count p s = count p t := by
  induction s generalizing t with
  | nil =>
    cases t with
    | nil => rfl
    | cons q rest => have := same q.1; simp [find] at this
  | cons q rest ih =>
    obtain ⟨m, e⟩ := q
    have known : find t m = some e := by rw [← same m]; simp [find]
    rw [count_erase ht known, ← ih hs.2 (distinct_erase m ht)]
    · unfold count
      cases g : p (m, e) <;> simp [List.filter, g]
    · intro n
      rw [find_erase, ← same n]
      by_cases g : m = n
      · subst g; simp [hs.1]
      · simp [find, g]

theorem closes_same {old : Option Namespace} {metric : Option Metric} {rows rows' : List Row}
    {s t : Schema} (hs : Distinct s) (ht : Distinct t) (same : ∀ n, find s n = find t n)
    (sameRows : ∀ r, r ∈ rows ↔ r ∈ rows') (h : closes old metric rows s = true) :
    closes old metric rows' t = true := by
  have total : s.length = t.length := by
    have := count_same (p := fun _ => true) hs ht same
    have all : ∀ u : Schema, count (fun _ => true) u = u.length := by
      intro u; induction u with
      | nil => rfl
      | cons _ _ ih => unfold count at ih ⊢; simp [List.filter, ih]
    rwa [all, all] at this
  have vectors := count_same (p := fun p => p.2.kind.isVector) hs ht same
  unfold count at vectors
  unfold closes withinLimits at h ⊢
  rw [total, vectors] at h
  simp only [Bool.and_eq_true] at h ⊢
  refine ⟨h.1, List.all_eq_true.mpr ?_⟩
  intro p mem
  obtain ⟨n, e⟩ := p
  have mem := (mem_find ht n e).mp mem
  rw [← same n] at mem
  have kept := List.all_eq_true.mp h.2 (n, e) ((mem_find hs n e).mpr mem)
  simp only [Bool.and_eq_true, Bool.or_eq_true] at kept ⊢
  refine ⟨⟨kept.1.1, kept.1.2.imp id ?_⟩, kept.2⟩
  intro all
  exact List.all_eq_true.mpr (fun row r => List.all_eq_true.mp all row ((sameRows row).mpr r))

theorem absorb_distinct {env : Reading} {cells : List Cell} {s t : Schema}
    (h : absorb env s cells = some t) (d : Distinct s) : Distinct t := by
  induction cells generalizing s with
  | nil => simp only [absorb, Option.some.injEq] at h; exact h ▸ d
  | cons c rest ih =>
    unfold absorb at h
    split at h
    · simp at h
    · exact ih h d
    · exact ih h (distinct_put _ _ d)

theorem merge_distinct {metric : Option Metric} {us : List (String × Update)} {s t : Schema}
    (h : merge metric s us = some t) (d : Distinct s) : Distinct t := by
  induction us generalizing s with
  | nil => simp only [merge, Option.some.injEq] at h; exact h ▸ d
  | cons p rest ih =>
    obtain ⟨m, u⟩ := p
    unfold merge at h
    split at h
    · cases u with
      | drop =>
        simp only at h
        split at h
        · simp at h
        · exact ih h (distinct_erase _ d)
      | set settings =>
        simp only at h
        split at h
        · simp at h
        · exact ih h (distinct_put _ _ d)
    · simp at h

/-- The parts of an accepted request. -/
theorem step_parts {env : Reading} {old : Option Namespace} {q : Request} {ns : Namespace}
    (h : step env old q = some ns) :
    (mayExist old q && q.rows.all rowShape) = true ∧ chosenMetric old q = some ns.metric ∧
    ∃ merged, merge ns.metric ((old.map Namespace.schema).getD []) q.updates = some merged ∧
      absorb env merged q.rows.join = some ns.schema ∧
      closes old ns.metric q.rows ns.schema = true := by
  unfold step at h
  split at h
  · rename_i exists_
    refine ⟨exists_, ?_⟩
    split at h
    · simp at h
    · rename_i metric chosen
      split at h
      · simp at h
      · rename_i merged m
        split at h
        · simp at h
        · rename_i s a
          split at h
          · rename_i c
            simp only [Option.some.injEq] at h
            subst h
            exact ⟨chosen, merged, m, a, c⟩
          · simp at h
  · simp at h

/-- What holds for every namespace that requests have led to. -/
structure Sound (ns : Namespace) : Prop where
  distinct : Distinct ns.schema
  valid : ∀ n e, find ns.schema n = some e → e.valid ns.metric n = true
  metric : ∀ n e, find ns.schema n = some e → ns.metric.isSome || !Ann.needsMetric e.ann
  few : withinLimits ns.schema = true
  named : ∀ n e, find ns.schema n = some e → validName n = true

def SoundOr (old : Option Namespace) : Prop := ∀ ns, old = some ns → Sound ns

theorem Ann.valid_metric {metric : Metric} {k : Kind} {ann : Option Ann}
    (h : Ann.valid none k ann = true) : Ann.valid (some metric) k ann = true := by
  unfold Ann.valid at h ⊢
  cases k <;> try exact h
  cases ann with
  | none => exact h
  | some a =>
    cases a with
    | config own late =>
      simp only [Bool.and_eq_true, Bool.or_eq_true] at h ⊢
      exact ⟨h.1, ⟨Or.inr rfl, h.2.1.2⟩, h.2.2⟩
    | _ => exact h

theorem Entry.valid_metric {metric : Option Metric} {n : String} {e : Entry} {before : Option Metric}
    (h : e.valid before n = true) (grows : before = none ∨ before = metric) :
    e.valid metric n = true := by
  cases grows with
  | inr g => exact g ▸ h
  | inl g =>
    subst g
    cases metric with
    | none => exact h
    | some m =>
      unfold Entry.valid at h ⊢
      simp only [Bool.and_eq_true] at h ⊢
      exact ⟨⟨⟨⟨h.1.1.1.1, Ann.valid_metric h.1.1.1.2⟩, h.1.1.2⟩, h.1.2⟩, h.2⟩

theorem mergeEntry_valid {metric : Option Metric} {n : String} {prior : Option Entry} {u : Settings}
    {e : Entry} (h : mergeEntry metric n prior u = some e)
    (past : ∀ old, prior = some old → old.valid metric n = true) : e.valid metric n = true := by
  unfold mergeEntry at h
  split at h
  · simp at h
  · dsimp only at h
    split at h
    · rename_i good
      cases prior with
      | none => simp only [Option.some.injEq] at h; exact h ▸ good
      | some old =>
        simp only at h
        split at h
        · rename_i kept
          simp only [Option.some.injEq] at h
          subst h
          simp only [keeps, Bool.and_eq_true, beq_iff_eq] at kept
          have before := past old rfl
          unfold Entry.valid at good before ⊢
          simp only [Bool.and_eq_true] at good before ⊢
          refine ⟨⟨⟨⟨⟨⟨good.1.1.1.1.1.1, ?_⟩, good.1.1.1.1.2⟩, ?_⟩, good.1.1.2⟩, good.1.2⟩, good.2⟩
          · unfold Search.kept
            split
            · split
              · rw [kept.1.1]; exact before.1.1.1.1.1.2
              · exact good.1.1.1.1.1.2
            · exact good.1.1.1.1.1.2
          · rw [kept.1.1]; exact before.1.1.1.2
        · simp at h
    · simp at h

theorem merge_valid {metric : Option Metric} {us : List (String × Update)} {s t : Schema}
    (h : merge metric s us = some t)
    (past : ∀ n e, find s n = some e → e.valid metric n = true) :
    ∀ n e, find t n = some e → e.valid metric n = true := by
  induction us generalizing s with
  | nil => simp only [merge, Option.some.injEq] at h; exact h ▸ past
  | cons p rest ih =>
    obtain ⟨m, u⟩ := p
    unfold merge at h
    split at h
    · cases u with
      | drop =>
        simp only at h
        split at h
        · simp at h
        · refine ih h (fun n e known => ?_)
          rw [find_erase] at known
          split at known
          · simp at known
          · exact past n e known
      | set settings =>
        simp only at h
        split at h
        · simp at h
        · rename_i e₁ merged
          refine ih h (fun n e known => ?_)
          rw [find_put] at known
          split at known
          · rename_i g
            simp only [Option.some.injEq] at known
            subst known; subst g
            exact mergeEntry_valid merged (fun old k => past _ old k)
          · exact past n e known
    · simp at h

theorem guess_valid {env : Reading} {metric : Option Metric} {n : String} {v : Value} {e : Entry}
    (h : guess env n v = .is e) : e.valid metric n = true := by
  by_cases id : n = "id"
  · subst id
    simp only [guess, if_true, guessed, Guess.is.injEq] at h
    subst h
    cases v.isStr <;>
      simp [Entry.valid, on, Kind.isText, Kind.filters, Ann.valid, Option.all]
  · by_cases vec : n = "vector"
    · subst vec
      unfold guess at h
      simp only [if_neg id, if_true] at h
      split at h
      · simp at h
      · split at h
        · simp at h
        · split at h
          · rename_i items _ dims
            simp only [Guess.is.injEq] at h
            subst h
            simp [Entry.valid, on, Kind.isText, Kind.filters, Ann.valid, Option.all, dims, id]
          · simp at h
    · rcases guess_kinds id vec h with ⟨rfl, _⟩ | ⟨rfl, _⟩ | ⟨rfl, _⟩ | ⟨rfl, _⟩ |
        ⟨_, _, _, ⟨rfl, _⟩ | ⟨rfl, _⟩ | ⟨rfl, _⟩ | ⟨rfl, _⟩⟩ <;>
      simp [Entry.valid, on, Kind.isText, Kind.filters, Ann.valid, Option.all, id]

theorem absorb_valid {env : Reading} {metric : Option Metric} {cells : List Cell} {s t : Schema}
    (h : absorb env s cells = some t)
    (past : ∀ n e, find s n = some e → e.valid metric n = true) :
    ∀ n e, find t n = some e → e.valid metric n = true := by
  intro n e known
  have col := absorb_columns h n
  rw [known] at col
  cases before : find s n with
  | some old =>
    have := rows_keep_known h before
    rw [known] at this
    simp only [Option.some.injEq] at this
    exact this ▸ past n old before
  | none =>
    rw [before] at col
    obtain ⟨⟨v, _, g⟩, _⟩ := settle_unknown col
    exact guess_valid g

theorem merge_named {metric : Option Metric} {us : List (String × Update)} {s t : Schema}
    (h : merge metric s us = some t) (past : ∀ n e, find s n = some e → validName n = true) :
    ∀ n e, find t n = some e → validName n = true := by
  induction us generalizing s with
  | nil => simp only [merge, Option.some.injEq] at h; exact h ▸ past
  | cons p rest ih =>
    obtain ⟨m, u⟩ := p
    unfold merge at h
    split at h
    · rename_i name
      cases u with
      | drop =>
        simp only at h
        split at h
        · simp at h
        · refine ih h (fun n e known => ?_)
          rw [find_erase] at known
          split at known
          · simp at known
          · exact past n e known
      | set settings =>
        simp only at h
        split at h
        · simp at h
        · refine ih h (fun n e known => ?_)
          rw [find_put] at known
          split at known
          · rename_i g; exact g ▸ name
          · exact past n e known
    · simp at h

theorem absorb_named {env : Reading} {rows : List Row} {s t : Schema}
    (h : absorb env s rows.join = some t) (shapes : rows.all rowShape = true)
    (past : ∀ n e, find s n = some e → validName n = true) :
    ∀ n e, find t n = some e → validName n = true := by
  intro n e known
  have col := absorb_columns h n
  rw [known] at col
  cases before : find s n with
  | some old => exact past n old before
  | none =>
    rw [before] at col
    obtain ⟨⟨v, mem, _⟩, _⟩ := settle_unknown col
    obtain ⟨c, mem, _⟩ := List.mem_map.mp mem
    obtain ⟨mem, name⟩ := List.mem_filter.mp mem
    obtain ⟨row, r, inside⟩ := mem_joined.mp mem
    have shape := List.all_eq_true.mp shapes row r
    simp only [rowShape, Bool.and_eq_true] at shape
    have := List.all_eq_true.mp shape.2 c inside
    rwa [eq_of_beq name] at this

theorem metric_grows {old : Option Namespace} {q : Request} {metric : Option Metric} {ns : Namespace}
    (h : chosenMetric old q = some metric) (was : old = some ns) :
    ns.metric = none ∨ ns.metric = metric := by
  subst was
  unfold chosenMetric at h
  split at h
  · simp at h
  · cases m : ns.metric with
    | none => exact Or.inl rfl
    | some known =>
      refine Or.inr ?_
      simp only [Option.bind, m] at h
      split at h <;> simp_all

/-- An accepted request leads from one sound namespace to another. -/
theorem step_sound {env : Reading} {old : Option Namespace} {q : Request} {ns : Namespace}
    (h : step env old q = some ns) (past : SoundOr old) : Sound ns := by
  obtain ⟨shape, chosen, merged, m, a, c⟩ := step_parts h
  have before : Distinct ((old.map Namespace.schema).getD []) ∧
      ∀ n e, find ((old.map Namespace.schema).getD []) n = some e → e.valid ns.metric n = true := by
    cases old with
    | none => exact ⟨trivial, fun n e k => by simp [Option.map, find] at k⟩
    | some was =>
      have s := past was rfl
      exact ⟨s.distinct, fun n e k => Entry.valid_metric (s.valid n e k) (metric_grows chosen rfl)⟩
  have d := absorb_distinct a (merge_distinct m before.1)
  unfold closes at c
  simp only [Bool.and_eq_true] at c
  have names : ∀ n e, find ((old.map Namespace.schema).getD []) n = some e →
      validName n = true := by
    cases old with
    | none => exact fun n e k => by simp [Option.map, find] at k
    | some was => exact (past was rfl).named
  simp only [Bool.and_eq_true] at shape
  refine ⟨d, absorb_valid a (merge_valid m before.2), ?_, c.1,
    absorb_named a shape.2 (merge_named m names)⟩
  intro n e known
  have := List.all_eq_true.mp c.2 (n, e) ((mem_find d n e).mpr known)
  simp only [Bool.and_eq_true] at this
  exact this.1.1

theorem commit_sound {env : Reading} {old : Option Namespace} {q : Request} (past : SoundOr old) :
    SoundOr (commit env old q) := by
  unfold commit
  cases h : step env old q with
  | none => exact past
  | some ns =>
    intro after g
    simp only [Option.orElse, Option.some.injEq] at g
    exact g ▸ step_sound h past

/-- Every namespace that any history of requests leads to is sound. -/
theorem history_sound (env : Reading) (qs : List Request) : SoundOr (history env none qs) := by
  have general : ∀ old, SoundOr old → SoundOr (history env old qs) := by
    induction qs with
    | nil => exact fun _ h => h
    | cons _ _ ih => exact fun old h => ih _ (commit_sound h)
  exact general none (fun ns h => by simp at h)

/-- Reached schemas have at most 1,024 attributes and 8 vector attributes. -/
theorem schema_is_bounded (env : Reading) (qs : List Request) {ns : Namespace}
    (h : history env none qs = some ns) :
    ns.schema.length ≤ 1024 ∧ (ns.schema.filter (fun p => p.2.kind.isVector)).length ≤ 8 := by
  have := (history_sound env qs ns h).few
  simpa [withinLimits] using this

/-- A rejected request, whatever part of it was refused, leaves the namespace as it was. -/
theorem rejected_request_changes_nothing {env : Reading} {old : Option Namespace} {q : Request}
    (h : step env old q = none) : commit env old q = old := by
  simp [commit, h, Option.orElse]

theorem absorb_append (env : Reading) (xs ys : List Cell) (s : Schema) :
    absorb env s (xs ++ ys) = (absorb env s xs).bind (fun t => absorb env t ys) := by
  induction xs generalizing s with
  | nil => rfl
  | cons _ _ ih =>
    simp only [List.cons_append, absorb]
    split
    · rfl
    · exact ih s
    · exact ih _

/-- `Reef.rollback` for schemas: one row that no schema admits undoes the rows around it and the
schema changes of its request. -/
theorem rejected_row_rolls_back {env : Reading} {old : Option Namespace} {q : Request}
    {before after : List Row} {bad : Row} (rows : q.rows = before ++ bad :: after)
    (refused : ∀ s, absorb env s bad = none) : commit env old q = old := by
  apply rejected_request_changes_nothing
  cases h : step env old q with
  | none => rfl
  | some ns =>
    obtain ⟨_, _, merged, _, a, _⟩ := step_parts h
    have joined : q.rows.join = before.join ++ (bad ++ after.join) := by
      rw [rows]; clear rows; induction before with
      | nil => rfl
      | cons _ _ ih => simp [List.join, ih]
    rw [joined, absorb_append] at a
    cases g : absorb env merged before.join with
    | none => rw [g] at a; simp [Option.bind] at a
    | some t =>
      rw [g] at a
      simp [Option.bind, absorb_append, refused t] at a

/-- A value that conflicts with the type a namespace has stored rejects the whole request, whichever
row it is in, unless the request drops the attribute. -/
theorem conflicting_value_rolls_back {env : Reading} {ns : Namespace} {q : Request} {n : String}
    {e : Entry} {row : Row} {v : Value} (known : find ns.schema n = some e)
    (unnamed : ∀ u, (n, u) ∉ q.updates) (sent : row ∈ q.rows) (value : (n, v) ∈ row)
    (conflict : (skips n v || fits env n e v) = false) : commit env (some ns) q = some ns := by
  apply rejected_request_changes_nothing
  cases h : step env (some ns) q with
  | none => rfl
  | some after =>
    obtain ⟨_, _, merged, m, a, _⟩ := step_parts h
    have still : find merged n = some e := (merge_frame m unnamed).trans known
    have := rows_conform a still (mem_joined.mpr ⟨row, sent, value⟩)
    rw [conflict] at this
    simp at this

/-- An accepted request that does not drop an attribute keeps its type, `ann` and `sparse_knn`. -/
theorem type_never_changes {env : Reading} {ns after : Namespace} {q : Request} {n : String}
    {e : Entry} (h : step env (some ns) q = some after) (known : find ns.schema n = some e)
    (kept : (n, Update.drop) ∉ q.updates) :
    ∃ e', find after.schema n = some e' ∧ SameType e e' := by
  obtain ⟨_, _, merged, m, a, _⟩ := step_parts h
  obtain ⟨e', found, same⟩ := merge_keeps m known kept
  exact ⟨e', rows_keep_known a found, same⟩

/-- Over any history without a drop of an attribute, accepted or not, its type stays. -/
theorem type_is_stable {env : Reading} {qs : List Request} {ns : Namespace} {n : String} {e : Entry}
    (known : find ns.schema n = some e) (kept : ∀ q ∈ qs, (n, Update.drop) ∉ q.updates) :
    ∃ after e', history env (some ns) qs = some after ∧ find after.schema n = some e' ∧
      SameType e e' := by
  induction qs generalizing ns e with
  | nil => exact ⟨ns, e, rfl, known, SameType.refl e⟩
  | cons q rest ih =>
    have tail : ∀ r ∈ rest, (n, Update.drop) ∉ r.updates :=
      fun r mem => kept r (List.mem_cons_of_mem _ mem)
    unfold history commit
    cases h : step env (some ns) q with
    | none => exact ih known tail
    | some next =>
      obtain ⟨e₁, found, same⟩ := type_never_changes h known (kept q (List.mem_cons_self _ _))
      obtain ⟨after, e', g, found', same'⟩ := ih found tail
      exact ⟨after, e', g, found', same.trans same'⟩

/-- The id and the vector attributes outlive every history: no request can drop or retype them. -/
theorem id_and_vectors_are_permanent {env : Reading} {qs : List Request} {ns : Namespace}
    {n : String} {e : Entry} (known : find ns.schema n = some e)
    (permanent : n = "id" ∨ e.kind.isVector = true) :
    ∃ after e', history env (some ns) qs = some after ∧ find after.schema n = some e' ∧
      SameType e e' := by
  induction qs generalizing ns e with
  | nil => exact ⟨ns, e, rfl, known, SameType.refl e⟩
  | cons q rest ih =>
    unfold history commit
    cases h : step env (some ns) q with
    | none => exact ih known permanent
    | some next =>
      obtain ⟨_, _, merged, m, a, _⟩ := step_parts h
      obtain ⟨e₁, found, same⟩ := merge_keeps_permanent m known permanent
      obtain ⟨after, e', g, found', same'⟩ := ih (rows_keep_known a found)
        (permanent.imp id (fun v => by rw [same.1]; exact v))
      exact ⟨after, e', g, found', same.trans same'⟩

/-- An attribute that the schema of a request does not name keeps all of its settings: documents
cannot change them, whatever values they hold. -/
theorem documents_change_no_settings {env : Reading} {ns after : Namespace} {q : Request}
    {n : String} {e : Entry} (h : step env (some ns) q = some after)
    (known : find ns.schema n = some e) (unnamed : ∀ u, (n, u) ∉ q.updates) :
    find after.schema n = some e := by
  obtain ⟨_, _, merged, m, a, _⟩ := step_parts h
  exact rows_keep_known a ((merge_frame m unnamed).trans known)

/-- An existing namespace gains no vector attribute. -/
theorem vectors_are_fixed_at_creation {env : Reading} {ns after : Namespace} {q : Request}
    {n : String} {e : Entry} (h : step env (some ns) q = some after) (sound : Sound ns)
    (known : find after.schema n = some e) (vector : e.kind.isVector = true) :
    ∃ old, find ns.schema n = some old ∧ old.kind.isVector = true := by
  have d := (step_sound h (fun _ g => by simp only [Option.some.injEq] at g; exact g ▸ sound)).distinct
  obtain ⟨_, _, _, _, _, c⟩ := step_parts h
  unfold closes at c
  simp only [Bool.and_eq_true] at c
  have := List.all_eq_true.mp c.2 (n, e) ((mem_find d n e).mpr known)
  simp only [Bool.and_eq_true, vector, Bool.not_true, Bool.false_or] at this
  cases f : find ns.schema n with
  | none => rw [f] at this; simp [Option.any] at this
  | some old => rw [f] at this; exact ⟨old, rfl, by simpa [Option.any] using this.2⟩

/-- A distance metric never changes once a namespace has one. -/
theorem metric_never_changes {env : Reading} {ns after : Namespace} {q : Request} {m : Metric}
    (h : step env (some ns) q = some after) (known : ns.metric = some m) : after.metric = some m := by
  obtain ⟨_, chosen, _⟩ := step_parts h
  cases metric_grows chosen rfl with
  | inl g => rw [known] at g; simp at g
  | inr g => exact g ▸ known

theorem sound_start {metric : Option Metric} {us : List (String × Update)} {old : Option Namespace}
    {merged : Schema} (sound : SoundOr old)
    (m : merge metric ((old.map Namespace.schema).getD []) us = some merged) : Distinct merged := by
  apply merge_distinct m
  cases old with
  | none => exact trivial
  | some ns => exact (sound ns rfl).distinct

/-- If two orders of the documents of a batch are both accepted, they lead to the same schema. -/
theorem accepted_orders_agree {env : Reading} {old : Option Namespace} {q : Request}
    {rows : List Row} {x y : Namespace} (same : ∀ r, r ∈ q.rows ↔ r ∈ rows)
    (h : step env old q = some x) (g : step env old { q with rows } = some y) :
    x.metric = y.metric ∧ ∀ n, find x.schema n = find y.schema n := by
  obtain ⟨_, cx, mx, hx, ax, _⟩ := step_parts h
  obtain ⟨_, cy, my, hy, ay, _⟩ := step_parts g
  have metric : x.metric = y.metric := by
    have : chosenMetric old { q with rows } = chosenMetric old q := rfl
    rw [this, cx] at cy
    simpa using cy
  refine ⟨metric, fun n => ?_⟩
  rw [metric] at hx
  simp only at hy
  rw [hx, Option.some.injEq] at hy
  subst hy
  exact settled_agree (column_same same n) (absorb_columns ax n) (absorb_columns ay n)

/-- The documents of a batch agree on every attribute that the request leaves to inference: each
value of it that is not null infers the same type. -/
def Uniform (env : Reading) (old : Option Namespace) (q : Request) : Prop :=
  ∀ metric merged n, merge metric ((old.map Namespace.schema).getD []) q.updates = some merged →
    find merged n = none →
    ∃ e, ∀ v ∈ column n q.rows.join, skips n v = true ∨ guess env n v = .is e

/-- For a uniform batch the order of the documents matters neither for acceptance nor for the
schema. -/
theorem uniform_batch_any_order {env : Reading} {old : Option Namespace} {q : Request}
    {rows : List Row} {x : Namespace} (sound : SoundOr old) (same : ∀ r, r ∈ q.rows ↔ r ∈ rows)
    (uniform : Uniform env old q) (h : step env old q = some x) :
    ∃ y, step env old { q with rows } = some y ∧ x.metric = y.metric ∧
      ∀ n, find x.schema n = find y.schema n := by
  obtain ⟨shape, chosen, merged, m, a, c⟩ := step_parts h
  have settled : ∀ n, settle env n (find merged n) (column n rows.join) = some (find x.schema n) :=
    fun n => uniform_settles (column_same same n) (absorb_columns a n) (uniform _ _ n m)
  obtain ⟨t, at_⟩ := absorb_total (env := env) (cells := rows.join) (s := merged)
    (fun n => by rw [settled n]; rfl)
  have lookups : ∀ n, find x.schema n = find t n := by
    intro n
    have := absorb_columns at_ n
    rw [settled n] at this
    simpa using this
  have d := sound_start sound m
  have c' := closes_same (absorb_distinct a d) (absorb_distinct at_ d) lookups same c
  have shape' : (mayExist old { q with rows } && rows.all rowShape) = true := by
    simp only [Bool.and_eq_true] at shape ⊢
    refine ⟨?_, List.all_eq_true.mpr (fun r mem => List.all_eq_true.mp shape.2 r ((same r).mpr mem))⟩
    have empty : rows.isEmpty = q.rows.isEmpty := by
      cases p : q.rows with
      | nil => cases rows with
        | nil => rfl
        | cons r _ => have := (same r).mpr (List.mem_cons_self _ _); simp [p] at this
      | cons r _ => cases rows with
        | nil => have := (same r).mp (by rw [p]; exact List.mem_cons_self _ _); simp at this
        | cons _ _ => rfl
    have first := shape.1
    unfold mayExist at first ⊢
    simp only [empty]
    exact first
  refine ⟨{ metric := x.metric, schema := t }, ?_, rfl, lookups⟩
  have chosen' : chosenMetric old { q with rows } = some x.metric := chosen
  unfold step
  simp only [shape', if_true, chosen', m, at_, c']
theorem Kind.isText_cases {k : Kind} (h : k.isText = true) :
    k = .scalar .string ∨ k = .array .string := by
  simpa [Kind.isText] using h

theorem defaults_valid {k : Kind} : defaults.valid k = true := by
  simp [Text.valid, defaults, Text.tokens, Tokenizer.languageFree, Num.tokenLength, Num.positive,
    Num.unit, Tokenizer.isCjk, Tokenizer.unnormalized, on, Language.hasStopwords, Option.all]

theorem defaults_shown : defaults.shown = defaults := by decide

theorem Text.shown_shown (t : Text) : t.shown.shown = t.shown := by
  have again : ∀ {α : Type} (x : Option α) (d : α),
      ((x.orElse fun _ => some d).orElse fun _ => some d) = x.orElse fun _ => some d := by
    intro α x d; cases x <;> rfl
  have tokens : t.shown.tokens = t.tokens := rfl
  rw [Text.shown, tokens]
  unfold Text.shown
  simp only [defaults, again]
  congr 1 <;> split <;> simp_all

/-- The full-text settings that a response shows are settings that a request may send. -/
theorem Text.shown_valid {t : Text} {k : Kind} (h : t.valid k = true) : t.shown.valid k = true := by
  have tokens : t.shown.tokens = t.tokens := rfl
  unfold Text.valid at h ⊢
  rw [tokens]
  unfold Text.shown
  dsimp only
  generalize t.tokens = tok at h ⊢
  obtain ⟨_, lang, len, a, b, c, d, k1, kb, k3⟩ := t
  simp only [Bool.and_eq_true] at h ⊢
  obtain ⟨⟨⟨⟨⟨⟨⟨⟨hlang, hlen⟩, hk1⟩, hk3⟩, hb⟩, hcjk⟩, hpre⟩, hcase⟩, hstop⟩ := h
  have off : ∀ x : Option Bool, on (x.orElse fun _ => some false) = on x := by
    intro x; cases x <;> rfl
  refine ⟨⟨⟨⟨⟨⟨⟨⟨?_, ?_⟩, ?_⟩, ?_⟩, ?_⟩, ?_⟩, ?_⟩, ?_⟩, ?_⟩
  · rcases lang with _ | _ | l <;> cases tok <;> simp_all [defaults, Tokenizer.languageFree, Option.orElse]
  · rcases len with _ | _ | l <;> cases tok <;> simp_all [defaults, Num.tokenLength, Option.orElse]
  · cases k1 <;> first | exact hk1 | decide
  · cases k3 <;> first | exact hk3 | decide
  · cases kb <;> first | exact hb | decide
  · simp only [defaults, off]
    cases tok <;> simp_all [Tokenizer.isCjk]
  · cases tok <;> simp_all [Option.orElse]
  · simp only [defaults, off]
    cases tok <;> simp_all [Tokenizer.unnormalized, on]
  · simp only [defaults, off]
    rcases lang with _ | _ | l <;> cases tok <;>
      simp_all [Tokenizer.languageFree, Language.hasStopwords, Option.orElse]

theorem search_shown {k : Kind} {search : Option Search} (h : search.all (Search.valid k) = true) :
    (Search.shown search).all (Search.valid k) = true ∧
    Search.shown (Search.shown search) = Search.shown search ∧
    ((Search.shown search != none && Search.shown search != some .off) =
      (search != none && search != some .off)) := by
  rcases search with _ | _ | _ | t
  · exact ⟨rfl, rfl, rfl⟩
  · exact ⟨rfl, rfl, rfl⟩
  · simp only [Option.all, Search.valid] at h
    refine ⟨?_, ?_, rfl⟩
    · simp [Search.shown, Option.all, Search.valid, h, defaults_valid]
    · simp [Search.shown, defaults_shown]
  · simp only [Option.all, Search.valid, Bool.and_eq_true] at h
    refine ⟨?_, ?_, rfl⟩
    · simp [Search.shown, Option.all, Search.valid, h.1, Text.shown_valid h.2]
    · simp [Search.shown, Text.shown_shown]

theorem ann_shown {metric : Option Metric} {k : Kind} {ann : Option Ann}
    (h : Ann.valid metric k ann = true) (known : (metric.isSome || !Ann.needsMetric ann) = true) :
    Ann.valid metric k
      (((ann.map (Ann.shown metric)).map Ann.explicit).orElse fun _ => defaultAnn k) = true ∧
    (((ann.map (Ann.shown metric)).map Ann.explicit).orElse fun _ => defaultAnn k).map (Ann.shown metric) =
      ann.map (Ann.shown metric) := by
  cases k with
  | dense multi dims width =>
    rcases ann with _ | _ | _ | ⟨own, late⟩
    · simp [Ann.valid] at h
    · exact ⟨h, rfl⟩
    · cases metric <;> cases multi <;>
        simp_all [Ann.valid, Ann.shown, Ann.explicit, Ann.needsMetric, Option.orElse, Option.map]
    · cases multi <;> cases metric <;> cases own <;> cases late <;>
        simp_all [Ann.valid, Ann.shown, Ann.explicit, Ann.needsMetric, Option.orElse, Option.map]
  | _ =>
    cases ann with
    | none => exact ⟨rfl, rfl⟩
    | some a => simp [Ann.valid] at h

theorem ann_default {metric : Option Metric} {k : Kind} {ann : Option Ann}
    (h : Ann.valid metric k ann = true) : ((ann.map Ann.explicit).orElse fun _ => defaultAnn k) = ann := by
  cases k <;> rcases ann with _ | _ | _ | ⟨_ | _, _ | _⟩ <;>
    simp_all [Ann.valid, Ann.explicit, defaultAnn, Option.orElse]

/-- The entry `e` with the vector index and the full-text settings of `u`. -/
def imported (u : Settings) (e : Entry) : Entry :=
  { e with
    ann := (u.ann.map Ann.explicit).orElse (fun _ => defaultAnn e.kind), search := u.search }

/-- Importing what a response shows: with the same settings otherwise, an entry is valid and has the
same filter setting, provided its `ann` and full-text settings came through. -/
theorem overlay_import {metric : Option Metric} {n : String} {e : Entry} {u : Settings}
    (valid : e.valid metric n = true)
    (filterable : u.filterable = if n = "id" then none else e.filterable)
    (regex : u.regex = e.regex) (glob : u.glob = e.glob) (fuzzy : u.fuzzy = e.fuzzy)
    (search : u.search.all (Search.valid e.kind) = true)
    (sparse : u.sparse = e.sparse)
    (ann : Ann.valid metric e.kind ((u.ann.map Ann.explicit).orElse fun _ => defaultAnn e.kind) = true) :
    (overlay n none u e.kind).valid metric n = true ∧
    overlay n none u e.kind = imported u e := by
  have same : overlay n none u e.kind = imported u e := by
    have bind : ∀ {α : Type} (x : Option α) (f : Entry → Option α),
        (x.orElse fun _ => (none : Option Entry).bind f) = x := by
      intro α x f; cases x <;> rfl
    unfold overlay imported
    simp only [bind, regex, glob, fuzzy, sparse, filterable, Option.map, Option.getD, Bool.or_false]
    congr 1
    unfold Entry.valid at valid
    simp only [Bool.and_eq_true, Bool.or_eq_true, bne_iff_ne] at valid
    by_cases id : n = "id"
    · subst id
      have stored : e.filterable = some true := by simpa [on] using valid.1.2
      have filters : e.kind.filters = true := by simpa [stored, on] using valid.1.1.2
      simp [filters, stored]
    · simp only [if_neg id]
      cases f : e.filterable with
      | some b => simp
      | none =>
        have := valid.2
        simp only [f, Option.isSome, Bool.false_eq_true, false_or, beq_iff_eq, Bool.not_eq_true']
          at this
        simp [this.1, this.2]
  refine ⟨?_, same⟩
  rw [same]
  unfold imported
  unfold Entry.valid at valid ⊢
  simp only [Bool.and_eq_true] at valid ⊢
  exact ⟨⟨⟨⟨⟨⟨⟨⟨valid.1.1.1.1.1.1.1.1, valid.1.1.1.1.1.1.1.2⟩, valid.1.1.1.1.1.1.2⟩, search⟩,
    valid.1.1.1.1.2⟩, ann⟩, valid.1.1.2⟩, valid.1.2⟩, valid.2⟩

/-- Importing the metadata of an attribute gives an attribute with the same metadata. -/
theorem metadata_entry_roundtrip {metric : Option Metric} {n : String} {e : Entry}
    (valid : e.valid metric n = true) (known : (metric.isSome || !Ann.needsMetric e.ann) = true) :
    ∃ e', mergeEntry metric n none (metadataEntry metric n e) = some e' ∧
      metadataEntry metric n e' = metadataEntry metric n e := by
  have parts := valid
  unfold Entry.valid at parts
  simp only [Bool.and_eq_true] at parts
  have s := search_shown parts.1.1.1.1.1.2
  have a := ann_shown parts.1.1.1.2 known
  obtain ⟨good, same⟩ := overlay_import (u := metadataEntry metric n e) valid rfl rfl rfl
    rfl s.1 rfl a.1
  refine ⟨overlay n none (metadataEntry metric n e) e.kind, ?_, ?_⟩
  · exact (if_pos good : (if (overlay n none (metadataEntry metric n e) e.kind).valid metric n = true
      then some (overlay n none (metadataEntry metric n e) e.kind) else none) = _)
  · rw [same]
    simp only [imported, metadataEntry, s.2.1, a.2]

/-- Importing what the schema endpoint answers gives an attribute with the same answer. The answer
leaves out `sparse_knn`, so this holds for attributes without it. -/
theorem published_entry_roundtrip {metric : Option Metric} {n : String} {e : Entry}
    (valid : e.valid metric n = true) (dense : e.sparse = false) :
    ∃ e', mergeEntry metric n none (publicEntry n e) = some e' ∧
      publicEntry n e' = publicEntry n e := by
  have parts := valid
  unfold Entry.valid at parts
  simp only [Bool.and_eq_true] at parts
  have s := search_shown parts.1.1.1.1.1.2
  have a := parts.1.1.1.2
  have d := ann_default a
  obtain ⟨good, same⟩ := overlay_import (u := publicEntry n e) valid rfl rfl rfl
    rfl s.1 dense.symm (by simp only [publicEntry]; rw [d]; exact a)
  refine ⟨overlay n none (publicEntry n e) e.kind, ?_, ?_⟩
  · exact (if_pos good : (if (overlay n none (publicEntry n e) e.kind).valid metric n = true
      then some (overlay n none (publicEntry n e) e.kind) else none) = _)
  · rw [same]
    simp only [imported, publicEntry, s.2.1, d]

theorem put_absent {s : Schema} {n : String} (e : Entry) (h : find s n = none) :
    put s n e = s ++ [(n, e)] := by
  induction s with
  | nil => rfl
  | cons q rest ih =>
    obtain ⟨m, old⟩ := q
    unfold find at h
    split at h
    · simp at h
    · rename_i g; simp only [put, if_neg g, ih h, List.cons_append]

/-- Importing a list of attributes one by one is importing each of them. -/
theorem merge_imports {metric : Option Metric} {wire : String → Entry → Settings} {s : Schema}
    (distinct : Distinct s)
    (each : ∀ n e, (n, e) ∈ s → validName n = true ∧
      ∃ e', mergeEntry metric n none (wire n e) = some e' ∧ wire n e' = wire n e) :
    ∀ done : Schema, (∀ n e, (n, e) ∈ s → find done n = none) →
    ∃ t, merge metric done (s.map fun p => (p.1, .set (wire p.1 p.2))) = some (done ++ t) ∧
      t.map (fun p => (p.1, wire p.1 p.2)) = s.map (fun p => (p.1, wire p.1 p.2)) := by
  induction s with
  | nil => exact fun done _ => ⟨[], by simp [merge], rfl⟩
  | cons p rest ih =>
    obtain ⟨n, e⟩ := p
    intro done fresh
    obtain ⟨name, e', merged, same⟩ := each n e (List.mem_cons_self _ _)
    have absent := fresh n e (List.mem_cons_self _ _)
    obtain ⟨t, h, g⟩ := ih distinct.2 (fun m f mem => each m f (List.mem_cons_of_mem _ mem))
      (put done n e') (fun m f mem => by
        rw [find_put]
        split
        · rename_i eq
          subst eq
          have := (mem_find distinct.2 n f).mp mem
          rw [distinct.1] at this
          simp at this
        · exact fresh m f (List.mem_cons_of_mem _ mem))
    refine ⟨(n, e') :: t, ?_, ?_⟩
    · simp only [List.map, merge, name, if_true, absent, merged]
      rw [h, put_absent e' absent]
      simp
    · simp only [List.map, same, g]

theorem put_known {s : Schema} {n : String} {e : Entry} (h : find s n = some e) : put s n e = s := by
  induction s with
  | nil => simp [find] at h
  | cons q rest ih =>
    obtain ⟨m, old⟩ := q
    unfold find at h
    split at h
    · rename_i g; simp only [Option.some.injEq] at h; simp [put, g, h]
    · rename_i g; simp only [put, if_neg g, ih h]

theorem sameNum_self (a : Option Num) : sameNum a a = true := by
  cases a <;> simp [sameNum, Num.same]

theorem Text.same_self (t : Text) : t.same t = true := by
  simp [Text.same, sameNum_self]

/-- The full-text setting stays as it is stored when the options that it stands for are sent. -/
theorem search_resent (search : Option Search) :
    Search.kept ((Search.shown search).orElse fun _ => search) search = search := by
  rcases search with _ | _ | _ | t
  · rfl
  · rfl
  · simp [Search.kept, Search.shown, Option.orElse, defaults_shown, Text.same_self]
  · simp [Search.kept, Search.shown, Option.orElse, Text.shown_shown, Text.same_self]

theorem ann_resent {metric : Option Metric} {k : Kind} {ann : Option Ann} {sent : Option Ann}
    (h : Ann.valid metric k ann = true) (known : (metric.isSome || !Ann.needsMetric ann) = true)
    (same : sent = ann ∨ sent = ann.map (Ann.shown metric)) :
    let spec := ((sent.orElse fun _ => ann).map Ann.explicit).orElse fun _ => defaultAnn k
    Ann.valid metric k spec = true ∧
      (spec.map (Ann.meaning metric) == ann.map (Ann.meaning metric)) = true := by
  cases k with
  | dense multi dims width =>
    rcases ann with _ | _ | _ | ⟨_ | own, _ | _⟩ <;> rcases same with rfl | rfl <;>
      cases metric <;> cases multi <;>
      simp_all [Ann.valid, Ann.shown, Ann.explicit, Ann.needsMetric, Ann.meaning, Option.orElse]
  | _ =>
    cases ann with
    | none => rcases same with rfl | rfl <;> exact ⟨rfl, rfl⟩
    | some a => simp [Ann.valid] at h

/-- Sending an attribute back as a response shows it leaves the stored attribute as it is. -/
theorem entry_resent {metric : Option Metric} {n : String} {e : Entry} {u : Settings}
    (valid : e.valid metric n = true) (known : (metric.isSome || !Ann.needsMetric e.ann) = true)
    (kind : u.kind = some e.kind)
    (ann : u.ann = e.ann ∨ u.ann = e.ann.map (Ann.shown metric))
    (filterable : u.filterable = if n = "id" then none else e.filterable)
    (regex : u.regex = e.regex) (glob : u.glob = e.glob) (fuzzy : u.fuzzy = e.fuzzy)
    (search : u.search = Search.shown e.search) (sparse : u.sparse = e.sparse ∨ u.sparse = false) :
    mergeEntry metric n (some e) u = some e := by
  have parts := valid
  unfold Entry.valid at parts
  simp only [Bool.and_eq_true] at parts
  have again : ∀ {α : Type} (x : Option α), (x.orElse fun _ => x) = x := by
    intro α x; cases x <;> rfl
  have whole : ∀ {α : Type} (x : Option α) (f : Entry → Option α),
      (x.orElse fun _ => (some e).bind f) = x.orElse fun _ => f e := by intros; rfl
  have a := ann_resent parts.1.1.1.2 known ann
  have s := search_shown parts.1.1.1.1.1.2
  have spec : overlay n (some e) u e.kind = { e with
      ann := ((u.ann.orElse fun _ => e.ann).map Ann.explicit).orElse fun _ => defaultAnn e.kind
      search := u.search.orElse fun _ => e.search } := by
    unfold overlay
    simp only [whole, regex, glob, fuzzy, again, filterable]
    have f : ((if n = "id" then none else e.filterable).orElse fun _ => e.filterable) =
        e.filterable := by
      split
      · rfl
      · exact again _
    rw [f]
    congr 1
    · cases g : e.filterable with
      | some b => simp
      | none =>
        have := parts.2
        simp only [g, Option.isSome, Bool.false_or, Bool.and_eq_true, beq_iff_eq,
          Bool.not_eq_true'] at this
        simp [this.1, this.2]
    · rcases sparse with h | h <;> rw [h] <;> simp [Option.map, Option.getD]
  have searchable : (u.search.orElse fun _ => e.search).all (Search.valid e.kind) = true := by
    rw [search]
    cases shown : Search.shown e.search with
    | none => exact parts.1.1.1.1.1.2
    | some x => rw [shown] at s; exact s.1
  have good : (overlay n (some e) u e.kind).valid metric n = true := by
    rw [spec]
    unfold Entry.valid
    simp only [Bool.and_eq_true]
    exact ⟨⟨⟨⟨⟨⟨parts.1.1.1.1.1.1, searchable⟩, parts.1.1.1.1.2⟩, a.1⟩, parts.1.1.2⟩, parts.1.2⟩,
      parts.2⟩
  have kept : keeps metric e (overlay n (some e) u e.kind) = true := by
    rw [spec]
    simp only [keeps, beq_self_eq_true, Bool.true_and]
    exact a.2
  unfold mergeEntry
  simp only [kind, Option.orElse, good, kept, if_true]
  rw [spec, search]
  simp only [search_resent]

theorem merge_resent {metric : Option Metric} {wire : String → Entry → Settings} {s : Schema}
    (each : ∀ n e, find s n = some e → validName n = true ∧
      mergeEntry metric n (some e) (wire n e) = some e) :
    ∀ sent : Schema, (∀ n e, (n, e) ∈ sent → find s n = some e) →
      merge metric s (sent.map fun p => (p.1, .set (wire p.1 p.2))) = some s := by
  intro sent
  induction sent with
  | nil => intro _; rfl
  | cons p rest ih =>
    obtain ⟨n, e⟩ := p
    intro known
    have here := known n e (List.mem_cons_self _ _)
    obtain ⟨name, merged⟩ := each n e here
    simp only [List.map, merge, name, if_true, here, merged, put_known here]
    exact ih (fun m f mem => known m f (List.mem_cons_of_mem _ mem))

/-- Sending the schema in the metadata back to the same namespace changes nothing. -/
theorem metadata_sent_back_changes_nothing {env : Reading} {qs : List Request} {ns : Namespace}
    (reached : history env none qs = some ns) :
    merge ns.metric ns.schema (asUpdates (metadata ns.metric ns.schema)) = some ns.schema := by
  have sound := history_sound env qs ns reached
  have := merge_resent (wire := metadataEntry ns.metric) (metric := ns.metric) (s := ns.schema)
    (fun n e known => ⟨sound.named n e known, entry_resent (sound.valid n e known)
      (sound.metric n e known) rfl (Or.inr rfl) rfl rfl rfl rfl rfl (Or.inl rfl)⟩)
    ns.schema (fun n e mem => (mem_find sound.distinct n e).mp mem)
  simpa [asUpdates, metadata, Function.comp] using this

/-- Nor does the answer of the schema endpoint, also if there are attributes with `sparse_knn`. -/
theorem published_sent_back_changes_nothing {env : Reading} {qs : List Request} {ns : Namespace}
    (reached : history env none qs = some ns) :
    merge ns.metric ns.schema (asUpdates (published ns.schema)) = some ns.schema := by
  have sound := history_sound env qs ns reached
  have := merge_resent (wire := publicEntry) (metric := ns.metric) (s := ns.schema)
    (fun n e known => ⟨sound.named n e known, entry_resent (sound.valid n e known)
      (sound.metric n e known) rfl (Or.inl rfl) rfl rfl rfl rfl rfl (Or.inr rfl)⟩)
    ns.schema (fun n e mem => (mem_find sound.distinct n e).mp mem)
  simpa [asUpdates, published, Function.comp] using this

/-- The schema in the metadata of any reached namespace can be sent back to create one with the same
metadata. -/
theorem metadata_roundtrip {env : Reading} {qs : List Request} {ns : Namespace}
    (reached : history env none qs = some ns) :
    ∃ t, merge ns.metric [] (asUpdates (metadata ns.metric ns.schema)) = some t ∧
      metadata ns.metric t = metadata ns.metric ns.schema := by
  have sound := history_sound env qs ns reached
  have := merge_imports (wire := metadataEntry ns.metric) (metric := ns.metric) sound.distinct
    (fun n e mem => by
      have known := (mem_find sound.distinct n e).mp mem
      exact ⟨sound.named n e known, metadata_entry_roundtrip (sound.valid n e known)
        (sound.metric n e known)⟩) [] (fun _ _ _ => rfl)
  simpa [asUpdates, metadata, Function.comp] using this

/-- The same for the answer of the schema endpoint, for schemas without `sparse_knn`. -/
theorem published_roundtrip {env : Reading} {qs : List Request} {ns : Namespace}
    (reached : history env none qs = some ns)
    (dense : ∀ n e, find ns.schema n = some e → e.sparse = false) :
    ∃ t, merge ns.metric [] (asUpdates (published ns.schema)) = some t ∧
      published t = published ns.schema := by
  have sound := history_sound env qs ns reached
  have := merge_imports (wire := publicEntry) (metric := ns.metric) sound.distinct
    (fun n e mem => by
      have known := (mem_find sound.distinct n e).mp mem
      exact ⟨sound.named n e known, published_entry_roundtrip (sound.valid n e known)
        (dense n e known)⟩) [] (fun _ _ _ => rfl)
  simpa [asUpdates, published, Function.comp] using this

def noStrings : Reading := ⟨fun _ => false, fun _ => false, fun _ => false, fun _ => none⟩

def row (id : Int) (n : String) (v : Value) : Row := [("id", .num ⟨false, id, 0⟩), (n, v)]

def one : Value := .num ⟨false, 1, 0⟩
def half : Value := .num ⟨true, 5, 1⟩

/-- Acceptance does depend on the order of a batch that mixes integers and floats: a float first
makes the attribute a float, which takes integers, and an integer first makes it an int, which
rejects floats. -/
theorem order_decides_mixed_numbers :
    (step noStrings none { rows := [row 1 "x" half, row 2 "x" one] }).isSome = true ∧
    (step noStrings none { rows := [row 1 "x" one, row 2 "x" half] }).isSome = false := by decide

/-- An empty list is taken for a missing value only until a document has fixed the type. -/
theorem order_decides_empty_lists :
    (step noStrings none { rows := [row 1 "x" (.list []), row 2 "x" one] }).isSome = true ∧
    (step noStrings none { rows := [row 1 "x" one, row 2 "x" (.list [])] }).isSome = false := by
  decide

/-- The id is filterable by default, also with a text index, so an answer may leave that out. -/
theorem searchable_id_roundtrips :
    let stored : Entry := {
      kind := .scalar .string, filterable := some true, glob := some true }
    mergeEntry none "id" none (metadataEntry none "id" stored) = some stored ∧
      mergeEntry none "id" none (publicEntry "id" stored) = some stored := by decide

/-- `ann: {}` in a request has the same outcome as `ann: true`. -/
theorem empty_ann_means_on (metric : Option Metric) (n : String) (prior : Option Entry)
    (u : Settings) :
    mergeEntry metric n prior { u with ann := some (.config none false) } =
      mergeEntry metric n prior { u with ann := some .on } := rfl

/-- No reached namespace stores `ann: {}`. -/
theorem empty_ann_is_never_stored {env : Reading} {qs : List Request} {ns : Namespace}
    (reached : history env none qs = some ns) {n : String} {e : Entry}
    (known : find ns.schema n = some e) : e.ann ≠ some (.config none false) := by
  intro empty
  have valid := (history_sound env qs ns reached).valid n e known
  unfold Entry.valid at valid
  simp only [Bool.and_eq_true] at valid
  have ann := valid.1.1.1.2
  rw [empty] at ann
  unfold Ann.valid at ann
  cases kind : e.kind <;> simp [kind] at ann

/-- A drop is the only way to another type, also within one request. -/
theorem drop_frees_the_type :
    ((step noStrings (some ⟨none, [("id", ⟨.scalar .uint, none, some true, none, none, none, none,
        false⟩), ("x", ⟨.scalar .string, none, some true, none, none, none, none, false⟩)]⟩)
      { updates := [("x", .drop)], rows := [row 1 "x" one] }).bind
        (fun ns => find ns.schema "x")).map Entry.kind = some (.scalar .int) := by decide

end SchemaEvolution

open Lean SchemaEvolution

namespace Wire

def scalars : List (String × Scalar) :=
  [("string", .string), ("int", .int), ("uint", .uint), ("float", .float), ("uuid", .uuid),
   ("datetime", .datetime), ("bool", .bool), ("bytes", .bytes)]
def widths : List (String × Width) := [("f32", .f32), ("f16", .f16), ("i8", .i8)]
def metrics : List (String × Metric) :=
  [("cosine_distance", .cosine), ("euclidean_squared", .euclidean), ("dot_product", .dot)]
def number (names : List String) (make : Nat → α) : List (String × α) :=
  names.enum.map (fun p => (p.2, make p.1))
def tokenizers : List (String × Tokenizer) :=
  number ["word_v0", "word_v1", "word_v2", "word_v3", "word_v4"] .word ++
  number ["smartcn", "kuromoji", "nori"] .cjk ++
  [("whitespace", .whitespace), ("pre_tokenized_array", .pretokenized)]
def languages : List (String × Language) :=
  number ["english", "danish", "dutch", "finnish", "french", "german", "hungarian", "italian",
    "norwegian", "portuguese", "russian", "spanish", "swedish"] .stopwords ++
  number ["arabic", "greek", "romanian", "tamil", "turkish"] .bare

def named [BEq α] (table : List (String × α)) (value : α) : String :=
  ((table.find? (fun p => p.2 == value)).map Prod.fst).getD "?"

def kind (text : String) : Option Kind :=
  if text == "{}f16" then some .sparse else
  match scalars.lookup text with
  | some k => some (.scalar k)
  | none =>
    let array := if text.startsWith "[]" then scalars.lookup (text.drop 2) else none
    match array with
    | some .bytes => none
    | some k => some (.array k)
    | none =>
      let multi := text.startsWith "[]["
      let rest := if multi then text.drop 2 else text
      match (rest.drop 1).splitOn "]" with
      | [dims, width] =>
        if rest.startsWith "[" && !dims.isEmpty && dims.length ≤ 5 && dims.all Char.isDigit
          && !dims.startsWith "0"
        then (widths.lookup width).map (.dense multi dims.toNat!) else none
      | _ => none

def showKind : Kind → String
  | .scalar k => named scalars k
  | .array k => "[]" ++ named scalars k
  | .sparse => "{}f16"
  | .dense multi dims width => s!"{if multi then "[]" else ""}[{dims}]{named widths width}"

def fields : Json → Option (List (String × Json))
  | .obj map => some (map.fold (fun all k v => (k, v) :: all) []).reverse
  | _ => none

def num (n : JsonNumber) : Num := ⟨n.exponent != 0, n.mantissa, n.exponent⟩

def flag : Json → Option Bool
  | .bool b => some b
  | _ => none

def amount : Json → Option Num
  | .num n => some (num n)
  | _ => none

def text (settings : List (String × Json)) : Option Text :=
  settings.foldlM (init := ({} : Text)) fun t (key, v) =>
    match key, v with
    | "tokenizer", .str s => (tokenizers.lookup s).map (fun x => { t with tokenizer := some x })
    | "language", .null => some { t with language := some none }
    | "language", .str s => (languages.lookup s).map (fun x => { t with language := some (some x) })
    | "max_token_length", .null => some { t with longest := some none }
    | "max_token_length", v => (amount v).map (fun x => { t with longest := some (some x) })
    | "case_sensitive", v => (flag v).map (fun x => { t with caseSensitive := some x })
    | "stemming", v => (flag v).map (fun x => { t with stemming := some x })
    | "remove_stopwords", v => (flag v).map (fun x => { t with removeStopwords := some x })
    | "ascii_folding", v => (flag v).map (fun x => { t with asciiFolding := some x })
    | "k1", v => (amount v).map (fun x => { t with k1 := some x })
    | "b", v => (amount v).map (fun x => { t with b := some x })
    | "k3", v => (amount v).map (fun x => { t with k3 := some x })
    | _, _ => none

def ann : Json → Option Ann
  | .bool b => some (if b then .on else .off)
  | v => do
    (← fields v).foldlM (init := Ann.config none false) fun a (key, v) =>
      match a, key, v with
      | .config own _, "late_interaction", .bool true => some (.config own true)
      | .config _ late, "distance_metric", .str s =>
        (metrics.lookup s).map (fun m => .config (some m) late)
      | _, _, _ => none

def setting (u : Settings) (key : String) (v : Json) : Option Settings :=
  match key, v with
  | "filterable", .null | "full_text_search", .null => some u
  | "type", .str s => (kind s).map (fun k => { u with kind := some k })
  | "ann", v => (ann v).map (fun a => { u with ann := some a })
  | "filterable", v => (flag v).map (fun b => { u with filterable := some b })
  | "regex", v => (flag v).map (fun b => { u with regex := some b })
  | "glob", v => (flag v).map (fun b => { u with glob := some b })
  | "fuzzy", v => (flag v).map (fun b => { u with fuzzy := some b })
  | "full_text_search", .bool b => some { u with search := some (if b then .on else .off) }
  | "full_text_search", v => do some { u with search := some (.config (← text (← fields v))) }
  | "sparse_knn", v => do
    match ← fields v with
    | [("distance_metric", .str "dot_product")] => some { u with sparse := true }
    | _ => none
  | _, _ => none

def update (v : Json) : Option Update := do
  match v with
  | .str s => some (.set { kind := some (← kind s) })
  | v =>
    match ← fields v with
    | [("drop", .bool true)] => some .drop
    | all => some (.set (← all.foldlM (fun u p => setting u p.1 p.2) {}))

partial def value : Json → Value
  | .null => .null
  | .bool b => .bool b
  | .num n => .num (num n)
  | .str s => .str s
  | .arr items => .list (items.toList.map value)
  | .obj map => .object ((map.fold (fun all k v => (k, value v) :: all) []).reverse)

def request (body : Json) : Option Request := do
  (← fields body).foldlM (init := ({} : Request)) fun q (key, v) =>
    match key, v with
    | "create_namespace", v => (flag v).map (fun b => { q with create := some b })
    | "distance_metric", .str s => (metrics.lookup s).map (fun m => { q with metric := some m })
    | "schema", v => do
      some { q with updates := ← (← fields v).mapM (fun p => do some (p.1, ← update p.2)) }
    | "upsert_rows", .arr rows => do
      some { q with rows := ← rows.toList.mapM (fun r => do
        some ((← fields r).map (fun p => (p.1, value p.2)))) }
    | _, _ => none

def optional (key : String) (v : Option Json) : List (String × Json) :=
  (v.map (fun x => (key, x))).toList

def flagged (key : String) (v : Option Bool) : List (String × Json) := optional key (v.map .bool)

def showNum (n : Num) : Json := .num ⟨n.mantissa, n.exponent⟩

def showText (t : Text) : Json := Json.mkObj (
  optional "tokenizer" (t.tokenizer.map (fun x => .str (named tokenizers x))) ++
  optional "language" (t.language.map (fun x =>
    (x.map (fun l => Json.str (named languages l))).getD .null)) ++
  optional "max_token_length" (t.longest.map (fun x => (x.map showNum).getD .null)) ++
  flagged "case_sensitive" t.caseSensitive ++ flagged "stemming" t.stemming ++
  flagged "remove_stopwords" t.removeStopwords ++ flagged "ascii_folding" t.asciiFolding ++
  optional "k1" (t.k1.map showNum) ++ optional "b" (t.b.map showNum) ++
  optional "k3" (t.k3.map showNum))

def showAnn : Ann → Json
  | .off => .bool false
  | .on => .bool true
  | .config own late => Json.mkObj (
    optional "distance_metric" (own.map (fun m => .str (named metrics m))) ++
    if late then [("late_interaction", .bool true)] else [])

def showSettings (nulls : Bool) (u : Settings) : Json :=
  let rest := fun (key : String) (v : Option Json) =>
    if nulls then [(key, v.getD .null)] else optional key v
  Json.mkObj (
    optional "type" (u.kind.map (fun k => .str (showKind k))) ++
    optional "ann" (u.ann.map showAnn) ++
    rest "filterable" (u.filterable.map .bool) ++
    flagged "regex" u.regex ++ flagged "glob" u.glob ++ flagged "fuzzy" u.fuzzy ++
    rest "full_text_search" (u.search.map (fun
      | .off => .bool false
      | .on => .bool true
      | .config t => showText t)) ++
    if u.sparse then [("sparse_knn", Json.mkObj [("distance_metric", .str "dot_product")])] else [])

def asStored (e : Entry) : Settings :=
  { e with kind := some e.kind }

def showAll (nulls : Bool) (wire : List (String × Settings)) : Json :=
  Json.mkObj (wire.map (fun p => (p.1, showSettings nulls p.2)))

def observe (accepted : Bool) : Option Namespace → Json
  | none => Json.mkObj [("accepted", .bool accepted), ("schema", .null)]
  | some ns => Json.mkObj [
    ("accepted", .bool accepted),
    ("metric", (ns.metric.map (fun m => Json.str (named metrics m))).getD .null),
    ("schema", showAll false (ns.schema.map (fun p => (p.1, asStored p.2)))),
    ("metadata", showAll false (metadata ns.metric ns.schema)),
    ("published", showAll true (published ns.schema)),
    ("metadata_again", match merge ns.metric [] (asUpdates (metadata ns.metric ns.schema)) with
      | none => .null
      | some s => showAll false (metadata ns.metric s)),
    ("published_again", match merge ns.metric [] (asUpdates (published ns.schema)) with
      | none => .null
      | some s => showAll true (published s))]

def reading (v : Json) : Reading :=
  let all (key : String) : List String := ((v.getObjValD key).getArr?.toOption.getD #[]).toList.map
    (fun x => (x.getStr?.toOption).getD "")
  let uuids := all "uuid"; let datetimes := all "datetime"; let bytes := all "bytes"
  let floats := (fields (v.getObjValD "floats")).getD []
  { uuid := uuids.contains, datetime := datetimes.contains, bytes := bytes.contains
    floats := fun s => do
      let items ← ((← floats.lookup s).getArr?).toOption
      items.toList.mapM amount }

def replay (line : String) : Except String Json := do
  let case ← Json.parse line
  let env := reading (case.getObjValD "strings")
  let requests ← (case.getObjValD "requests").getArr?
  let (_, shown) := requests.foldl (init := ((none : Option Namespace), #[])) fun (old, shown) body =>
    match (request body).bind (step env old) with
    | none => (old, shown.push (observe false old))
    | some ns => (some ns, shown.push (observe true (some ns)))
  return .arr shown

end Wire

partial def main : IO Unit := do
  let input ← IO.getStdin
  let output ← IO.getStdout
  let rec loop : IO Unit := do
    let line ← input.getLine
    if line.isEmpty then return
    match Wire.replay line with
    | .ok shown => output.putStrLn shown.compress
    | .error problem => throw (IO.userError problem)
    loop
  loop
