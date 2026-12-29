import Lean

namespace Access

/-- Text as a list of characters, so that prefixes and path segments can be reasoned about. -/
abbrev Str := List Char

inductive Permission where
  | list | read | write | admin | metrics
  deriving DecidableEq

/-- `names` are namespaces by their whole name, `prefixes` are beginnings of names. -/
structure Grant where
  names : List Str
  prefixes : List Str
  permissions : List Permission
  deriving DecidableEq

/-- `Grant.everywhere`: the empty prefix begins every name. -/
def Grant.everywhere (g : Grant) : Bool := decide ([] ∈ g.prefixes)

/-- `Grant.covers`: a namespace is one of the names or starts with one of the prefixes. -/
def Grant.covers (g : Grant) (ns : Str) : Bool :=
  decide (ns ∈ g.names) || g.prefixes.any fun p => p.isPrefixOf ns

/-- `Grant.allows`: admin stands for every permission. -/
def Grant.allows (g : Grant) (p : Permission) : Bool :=
  decide (.admin ∈ g.permissions) || decide (p ∈ g.permissions)

/-- The value of a JSON field, as far as the access check tells values apart. -/
inductive Value where
  | absent | null | no | zero | text (s : Str) | other
  deriving DecidableEq

/-- `copy_from_namespace` or `branch_from_namespace`: missing, not an object, or an object. -/
inductive Source where
  | absent
  | plain (name : Value)
  | object (key region name : Value)
  deriving DecidableEq

/-- `inspecting` holds the values of the write fields that evaluate filters or report documents. -/
structure Body where
  inspecting : List Value
  copy : Source
  branch : Source
  deriving DecidableEq

structure Request where
  method : Str
  path : Str
  authorization : Str
  body : Body

/-- The configured keys with their grants, in the order of the lookup. -/
abbrev Grants := List (Str × Grant)

inductive Verdict (α : Type) where
  | ok (value : α) | forbidden | invalid
  deriving DecidableEq

def Verdict.bind : Verdict α → (α → Verdict β) → Verdict β
  | .ok a, f => f a
  | .forbidden, _ => .forbidden
  | .invalid, _ => .invalid

/-- The text before and after the first slash. -/
def cut : Str → Option (Str × Str)
  | [] => none
  | c :: cs => if c = '/' then some ([], cs) else (cut cs).map fun (a, b) => (c :: a, b)

/-- Python's `text.split("/", n)`. -/
def split : Nat → Str → List Str
  | 0, s => [s]
  | n+1, s =>
    match cut s with
    | none => [s]
    | some (a, rest) => a :: split n rest

inductive Version where
  | v1 | v2
  deriving DecidableEq

def Version.text : Version → Str
  | .v1 => "v1".toList
  | .v2 => "v2".toList

/-- The API version, the namespace and the text below it of a path that names a namespace. -/
def target (path : Str) : Option (Version × Str × Option Str) :=
  match split 4 path with
  | _ :: v :: n :: ns :: rest =>
    if n = "namespaces".toList then
      if v = "v1".toList then some (.v1, ns, rest.head?)
      else if v = "v2".toList then some (.v2, ns, rest.head?)
      else none
    else none
  | _ => none

def get : Str := "GET".toList
def post : Str := "POST".toList
def delete : Str := "DELETE".toList
def patch : Str := "PATCH".toList
def head : Str := "HEAD".toList
def warmHint : Str := "hint_cache_warm".toList

def readTails : List Str :=
  ["query".toList, "explain_query".toList, "_debug/recall".toList]

def writeRoutes : List (Str × Str) :=
  [(post, []), (post, "schema".toList), (post, "async".toList), (delete, []),
   (patch, "metadata".toList)]

/-- The permissions of which one suffices for a request below a namespace. -/
def accepted (method tail : Str) : List Permission :=
  if tail = warmHint then [.read, .write]
  else if method = get ∨ method = head ∨ (method = post ∧ tail ∈ readTails) then [.read]
  else if (method, tail) ∈ writeRoutes then [.write]
  else [.admin]

/-- `Grant.authorize`: false stands for `Forbidden`. -/
def authorize (g : Grant) (method path : Str) : Bool :=
  if g.everywhere = true ∧ g.allows .admin = true then true
  else if path = "/v1/namespaces".toList then g.allows .list
  else if path = "/".toList ∧ g.allows .read = true then true
  else if path = "/metrics".toList then
    g.everywhere && (g.allows .metrics || g.allows .read)
  else
    match target path with
    | none => false
    | some (_, ns, tail) =>
      g.covers ns && (accepted method (tail.getD [])).any g.allows

def printable (c : Char) : Bool := 32 ≤ c.toNat && c.toNat ≤ 126

/-- A token that fits a bearer header: printable ASCII without a space at either end. -/
def validToken (k : Str) : Bool :=
  !k.isEmpty && k.all printable && k.head? != some ' ' && k.getLast? != some ' '

def bearer (k : Str) : Str := "Bearer ".toList ++ k

/-- `_lookup`: the grant whose key the header carries. -/
def lookup (gs : Grants) (authorization : Str) : Option Grant :=
  (gs.find? fun e => decide (bearer e.1 = authorization)).map (·.2)

/-- The characters that Python's `str.strip` removes. -/
def isSpace (c : Char) : Bool :=
  let n := c.toNat
  (9 ≤ n && n ≤ 13) || (28 ≤ n && n ≤ 32) || (0x2000 ≤ n && n ≤ 0x200a)
    || n ∈ [0x85, 0xa0, 0x1680, 0x2028, 0x2029, 0x202f, 0x205f, 0x3000]

/-- The grant that must cover the source of a copy: that of `source_api_key` or the caller's. -/
def sourceGrant (caller : Grant) (gs : Grants) : Value → Verdict Grant
  | .absent => .ok caller
  | .text k =>
    if validToken k then
      match lookup gs (bearer k) with
      | some g => .ok g
      | none => .forbidden
    else .invalid
  | _ => .invalid

def checkRegion (region : Option Str) : Value → Verdict Unit
  | .absent => .ok ()
  | .text r => if r.all isSpace = false ∧ some r = region then .ok () else .invalid
  | _ => .invalid

/-- Let `out` pass if the grant may read the namespace that the value names. Only text is a name. -/
def permit (g : Grant) (out : Source) : Value → Verdict Source
  | .text s => if g.allows .read && g.covers s then .ok out else .forbidden
  | _ => .invalid

def checkCopy (caller : Grant) (gs : Grants) (region : Option Str) : Source → Verdict Source
  | .absent => .ok .absent
  | .plain n => permit caller (.plain n) n
  | .object k r n =>
    (sourceGrant caller gs k).bind fun g =>
      (checkRegion region r).bind fun _ => permit g (.object .absent .absent n) n

def checkBranch (caller : Grant) : Source → Verdict Source
  | .absent => .ok .absent
  | .plain n => permit caller (.plain n) n
  | .object k r n => permit caller (.object k r n) n

/-- Whether a write field that reads documents is in use. -/
def Value.used : Value → Bool
  | .text _ | .other => true
  | _ => false

/-- `Grant.check_sources`: the body that is passed on, or the refusal. -/
def checkBody (caller : Grant) (gs : Grants) (region : Option Str) (b : Body) : Verdict Body :=
  if caller.allows .read = false ∧ b.inspecting.any Value.used = true then .forbidden
  else
    (checkCopy caller gs region b.copy).bind fun copy =>
      (checkBranch caller b.branch).bind fun branch =>
        .ok { b with copy := copy, branch := branch }

/-- The routes whose body can name another namespace. -/
def writesBody (method path : Str) : Bool :=
  decide (method = post) &&
    match target path with
    | some (_, _ :: _, none) => true
    | some (.v2, _ :: _, some tail) => decide (tail = "async".toList)
    | _ => false

inductive Decision where
  | unauthenticated | forbidden | invalid
  | allowed (body : Body)
  deriving DecidableEq

def Verdict.decision : Verdict Body → Decision
  | .ok b => .allowed b
  | .forbidden => .forbidden
  | .invalid => .invalid

/-- What the server does with a request before it runs it. -/
def decide (gs : Grants) (region : Option Str) (r : Request) : Decision :=
  if r.path = "/healthz".toList then .allowed r.body
  else
    match lookup gs r.authorization with
    | none => .unauthenticated
    | some g =>
      if authorize g r.method r.path = false then .forbidden
      else if writesBody r.method r.path then (checkBody g gs region r.body).decision
      else .allowed r.body

/-- The part of a prefix that a listing by the asked prefix has to look at. -/
def narrow (asked own : Str) : Option Str :=
  if asked.isPrefixOf own then some own
  else if own.isPrefixOf asked then some asked
  else none

/-- `Grant.below` and `names_below`: the names that start with a narrowed prefix, and those of the
exact names that start with the asked prefix. -/
def visible (g : Grant) (asked : Str) (names : List Str) : List Str :=
  names.filter fun n =>
    g.prefixes.any (fun own => (narrow asked own).any fun p => p.isPrefixOf n) ||
      (Decidable.decide (n ∈ g.names) && asked.isPrefixOf n)

/-- `Grant.change_answer`: the answer to a change of metadata or schema. -/
def changeAnswer (g : Grant) (stored changed : α) : α :=
  if g.allows .read then stored else changed

/-- An entry of the access file. A scope field that the entry does not have is none. -/
structure Entry where
  key : Str
  pre : Option Str
  prefixes : Option (List Str)
  names : Option (List Str)
  permissions : List Str

def permission (name : Str) : Option Permission :=
  if name = "list".toList then some .list
  else if name = "read".toList then some .read
  else if name = "write".toList then some .write
  else if name = "admin".toList then some .admin
  else if name = "metrics".toList then some .metrics
  else none

def nameChar (c : Char) : Bool :=
  ('a' ≤ c && c ≤ 'z') || ('A' ≤ c && c ≤ 'Z') || ('0' ≤ c && c ≤ '9') || c ∈ ['_', '.', '-']

def validName (n : Str) : Bool := !n.isEmpty && (Decidable.decide (n.length ≤ 128) && n.all nameChar)

/-- `_scope`: at least one field, no empty list, and only names or beginnings of names. -/
def Entry.validScope (e : Entry) : Bool :=
  (e.pre.isSome || e.prefixes.isSome || e.names.isSome) &&
    e.pre.all (fun p => p.isEmpty || validName p) &&
    e.prefixes.all (fun ps => !ps.isEmpty && ps.all fun p => p.isEmpty || validName p) &&
    e.names.all (fun ns => !ns.isEmpty && ns.all validName)

def Entry.valid (e : Entry) : Bool :=
  validToken e.key && e.validScope
    && !e.permissions.isEmpty && e.permissions.all fun p => (permission p).isSome

def Entry.grant (e : Entry) : Str × Grant :=
  (e.key, { names := e.names.getD [], prefixes := e.pre.toList ++ e.prefixes.getD []
            permissions := e.permissions.filterMap permission })

def distinct : List Str → Bool
  | [] => true
  | k :: ks => Decidable.decide (k ∉ ks) && distinct ks

def adminEntry (admin : Str) : Entry := ⟨admin, some [], none, none, ["admin".toList]⟩

def readerEntries (reader : Str) : List Entry :=
  if reader = [] then [] else [⟨reader, some [], none, none, ["read".toList]⟩]

/-- `access.load`: none if the server refuses to start. An empty reader key is an unset one. -/
def load (admin reader : Str) (file : List Entry) : Option Grants :=
  let entries := adminEntry admin :: (readerEntries reader ++ file)
  if entries.all Entry.valid && distinct (entries.map Entry.key) then some (entries.map Entry.grant)
  else none

inductive Endpoint where
  | healthz | root | metrics | listing
  | writeV1 | writeV2 | async | operation | deleteV1 | deleteV2
  | metadataV1 | metadataV2 | deleteIndex | patchMetadata | schema | updateSchema | warm
  | queryV1 | queryV2 | explain | recall | recallLegacy | exportV1 | headV1
  deriving DecidableEq

def Endpoint.method : Endpoint → Str
  | .healthz | .root | .metrics | .listing | .operation | .metadataV1 | .metadataV2 | .schema
  | .warm | .recallLegacy | .exportV1 => get
  | .headV1 => head
  | .deleteV1 | .deleteV2 | .deleteIndex => delete
  | .patchMetadata => patch
  | _ => post

/-- The version and the text below the namespace; `token` names an operation. -/
def Endpoint.below (token : Str) : Endpoint → Option (Version × Option Str)
  | .healthz | .root | .metrics | .listing => none
  | .writeV1 | .deleteV1 | .exportV1 | .headV1 => some (.v1, none)
  | .writeV2 | .deleteV2 => some (.v2, none)
  | .async => some (.v2, some "async".toList)
  | .operation => some (.v1, some ("operations/".toList ++ token))
  | .metadataV1 | .patchMetadata => some (.v1, some "metadata".toList)
  | .metadataV2 => some (.v2, some "metadata".toList)
  | .deleteIndex => some (.v1, some "index".toList)
  | .schema | .updateSchema => some (.v1, some "schema".toList)
  | .warm => some (.v1, some warmHint)
  | .queryV1 => some (.v1, some "query".toList)
  | .queryV2 => some (.v2, some "query".toList)
  | .explain => some (.v2, some "explain_query".toList)
  | .recall | .recallLegacy => some (.v1, some "_debug/recall".toList)

def namespacePath (v : Version) (ns : Str) : Option Str → Str
  | none => '/' :: (v.text ++ '/' :: ("namespaces".toList ++ '/' :: ns))
  | some tail =>
    '/' :: (v.text ++ '/' :: ("namespaces".toList ++ '/' :: (ns ++ '/' :: tail)))

def Endpoint.path (e : Endpoint) (ns token : Str) : Str :=
  match e.below token with
  | some (v, tail) => namespacePath v ns tail
  | none =>
    match e with
    | .healthz => "/healthz".toList
    | .metrics => "/metrics".toList
    | .listing => "/v1/namespaces".toList
    | _ => "/".toList

/-- The endpoints that change stored state: documents, schema, index, metadata or the namespace. -/
def Endpoint.mutates : Endpoint → Bool
  | .writeV1 | .writeV2 | .async | .deleteV1 | .deleteV2 | .deleteIndex | .patchMetadata
  | .updateSchema => true
  | _ => false

/-- The endpoints whose answer holds stored content whatever the request says. -/
def Endpoint.reveals : Endpoint → Bool
  | .operation | .metadataV1 | .metadataV2 | .schema | .queryV1 | .queryV2
  | .explain | .recall | .recallLegacy | .exportV1 | .headV1 => true
  | _ => false

/-- The endpoints that answer with the state after a change, by `Grant.change_answer`. -/
def Endpoint.answersChange : Endpoint → Bool
  | .patchMetadata | .updateSchema => true
  | _ => false

/-- What an allowed request is answered with, given the stored content and the request. -/
def Endpoint.answer (e : Endpoint) (g : Grant) (stored request : α) : α :=
  if e.reveals then stored else if e.answersChange then changeAnswer g stored request else request

/-- One request to an endpoint, with the namespace in its path. -/
structure Call where
  endpoint : Endpoint
  ns : Str
  token : Str
  body : Body

def Call.request (c : Call) (authorization : Str) : Request :=
  { method := c.endpoint.method, path := c.endpoint.path c.ns c.token, authorization, body := c.body }

/-- The router matches a namespace parameter only without a slash. -/
def Call.routed (c : Call) : Prop := '/' ∉ c.ns

theorem prefix_append : ∀ (a b : Str), a.isPrefixOf (a ++ b) = true
  | [], _ => by simp
  | c :: cs, b => by simp [List.isPrefixOf, prefix_append cs b]

theorem prefix_trans : ∀ (a b c : Str),
    a.isPrefixOf b = true → b.isPrefixOf c = true → a.isPrefixOf c = true
  | [], _, _, _, _ => by simp
  | _ :: _, [], _, h, _ => by simp [List.isPrefixOf] at h
  | _ :: _, _ :: _, [], _, h => by simp [List.isPrefixOf] at h
  | x :: xs, y :: ys, z :: zs, h, k => by
    simp [List.isPrefixOf] at h k ⊢
    exact ⟨h.1.trans k.1, prefix_trans xs ys zs h.2 k.2⟩

theorem prefix_comparable : ∀ (a b c : Str), a.isPrefixOf c = true → b.isPrefixOf c = true →
    a.isPrefixOf b = true ∨ b.isPrefixOf a = true
  | [], _, _, _, _ => by simp
  | _ :: _, [], _, _, _ => by simp
  | _ :: _, _ :: _, [], h, _ => by simp [List.isPrefixOf] at h
  | x :: xs, y :: ys, z :: zs, h, k => by
    simp [List.isPrefixOf] at h k ⊢
    have := prefix_comparable xs ys zs h.2 k.2
    simp [h.1, k.1, this]

theorem prefix_nil : ∀ (a : Str), a.isPrefixOf [] = true → a = []
  | [], _ => rfl
  | _ :: _, h => by simp [List.isPrefixOf] at h

theorem covers_iff (g : Grant) (n : Str) :
    g.covers n = true ↔ n ∈ g.names ∨ ∃ p, p ∈ g.prefixes ∧ p.isPrefixOf n = true := by
  simp [Grant.covers]

theorem everywhere_covers (g : Grant) (n : Str) (all : g.everywhere = true) :
    g.covers n = true :=
  (covers_iff g n).mpr (.inr ⟨[], by simpa [Grant.everywhere] using all, by simp⟩)

/-- A grant that has names only covers a namespace if and only if it is one of the names, so a key
for `tenant-1` does not reach `tenant-10`. -/
theorem names_cover_themselves_only (g : Grant) (n : Str) (exact : g.prefixes = []) :
    g.covers n = true ↔ n ∈ g.names := by
  simp [Grant.covers, exact]

theorem cut_append : ∀ (a rest : Str), '/' ∉ a → cut (a ++ '/' :: rest) = some (a, rest)
  | [], _, _ => by simp [cut]
  | c :: cs, rest, h => by
    simp at h
    have hc : c ≠ '/' := fun e => h.1 e.symm
    simp [cut, hc, cut_append cs rest h.2]

theorem cut_none : ∀ (a : Str), '/' ∉ a → cut a = none
  | [], _ => by simp [cut]
  | c :: cs, h => by
    simp at h
    have hc : c ≠ '/' := fun e => h.1 e.symm
    simp [cut, hc, cut_none cs h.2]

theorem split_append (n : Nat) (a rest : Str) (h : '/' ∉ a) :
    split (n + 1) (a ++ '/' :: rest) = a :: split n rest := by
  simp [split, cut_append a rest h]

theorem split_slash (n : Nat) (rest : Str) : split (n + 1) ('/' :: rest) = [] :: split n rest :=
  split_append n [] rest (List.not_mem_nil _)

theorem split_last (n : Nat) (a : Str) (h : '/' ∉ a) : split n a = [a] := by
  cases n <;> simp [split, cut_none a h]

theorem split_namespace (v : Version) (ns : Str) (tail : Option Str) (h : '/' ∉ ns) :
    split 4 (namespacePath v ns tail) =
      [] :: v.text :: "namespaces".toList :: ns :: tail.toList := by
  have hv : '/' ∉ v.text := by cases v <;> decide
  have hn : '/' ∉ "namespaces".toList := by decide
  cases tail with
  | none =>
    show split 4 ('/' :: _) = _
    rw [split_slash, split_append 2 _ _ hv, split_append 1 _ _ hn,
      split_last _ _ h]
    rfl
  | some t =>
    show split 4 ('/' :: _) = _
    rw [split_slash, split_append 2 _ _ hv, split_append 1 _ _ hn,
      split_append 0 _ _ h]
    rfl

/-- The namespace that the access check reads from a path is the one that the router serves. -/
theorem target_is_routed_namespace (v : Version) (ns : Str) (tail : Option Str) (h : '/' ∉ ns) :
    target (namespacePath v ns tail) = some (v, ns, tail) := by
  have different : ¬ "v2".toList = "v1".toList := by decide
  unfold target
  rw [split_namespace v ns tail h]
  cases v <;> cases tail <;> simp [Version.text, different]

theorem target_health : target "/healthz".toList = none := by decide
theorem target_listing : target "/v1/namespaces".toList = none := by decide
theorem target_root : target "/".toList = none := by decide
theorem target_metrics : target "/metrics".toList = none := by decide

theorem authorize_namespace (g : Grant) (method path : Str) (v : Version) (ns : Str)
    (tail : Option Str) (h : target path = some (v, ns, tail)) :
    authorize g method path = true ↔
      (g.everywhere = true ∧ g.allows .admin = true) ∨
        (g.covers ns = true ∧
          ∃ p, p ∈ accepted method (tail.getD []) ∧ g.allows p = true) := by
  have n1 : path ≠ "/v1/namespaces".toList := by
    intro e; subst e; simp only [target_listing] at h
  have n2 : path ≠ "/".toList := by
    intro e; subst e; simp only [target_root] at h
  have n3 : path ≠ "/metrics".toList := by
    intro e; subst e; simp only [target_metrics] at h
  unfold authorize
  by_cases root : g.everywhere = true ∧ g.allows .admin = true
  · simp [root]
  · rw [if_neg root, if_neg n1, if_neg (fun e => n2 e.1), if_neg n3, h]
    simp [root]

theorem allows_admin (g : Grant) (p : Permission) (h : g.allows .admin = true) :
    g.allows p = true := by
  simp [Grant.allows] at h ⊢
  exact .inl h

theorem found_spec {α : Type} (p : α → Bool) : ∀ (l : List α) (e : α),
    l.find? p = some e → p e = true ∧ e ∈ l
  | [], _, h => by simp at h
  | x :: xs, e, h => by
    cases c : p x with
    | true => simp [List.find?, c] at h; subst h; simp [c]
    | false =>
      simp [List.find?, c] at h
      have := found_spec p xs e h
      simp [this]

theorem lookup_configured (gs : Grants) (authorization : Str) (g : Grant)
    (h : lookup gs authorization = some g) :
    ∃ k, (k, g) ∈ gs ∧ authorization = bearer k := by
  unfold lookup at h
  cases found : gs.find? (fun e => Decidable.decide (bearer e.1 = authorization)) with
  | none => simp [found] at h
  | some e =>
    simp [found] at h
    obtain ⟨key, member⟩ := found_spec _ gs e found
    simp at key
    exact ⟨e.1, h ▸ member, key.symm⟩

/-- What an allowed request has passed: a known key, its grant and the check of the body. -/
theorem allowed_facts (gs : Grants) (region : Option Str) (r : Request) (b : Body)
    (h : decide gs region r = .allowed b) (health : r.path ≠ "/healthz".toList) :
    ∃ g, lookup gs r.authorization = some g ∧ authorize g r.method r.path = true ∧
      (writesBody r.method r.path = true → checkBody g gs region r.body = .ok b) ∧
      (writesBody r.method r.path = false → b = r.body) := by
  unfold decide at h
  rw [if_neg health] at h
  cases found : lookup gs r.authorization with
  | none => simp [found] at h
  | some g =>
    refine ⟨g, rfl, ?_⟩
    simp only [found] at h
    cases ok : authorize g r.method r.path with
    | false => simp [ok] at h
    | true =>
      cases body : writesBody r.method r.path with
      | false => simp [ok, body] at h; simp [h]
      | true =>
        cases checked : checkBody g gs region r.body <;>
          simp [ok, body, checked, Verdict.decision] at h
        simp [h]

/-- Without a configured key in its header a request reaches only the health probe. -/
theorem allowed_needs_a_configured_key (gs : Grants) (region : Option Str) (r : Request) (b : Body)
    (h : decide gs region r = .allowed b) :
    r.path = "/healthz".toList ∨ ∃ k g, (k, g) ∈ gs ∧ r.authorization = bearer k := by
  by_cases health : r.path = "/healthz".toList
  · exact .inl health
  · obtain ⟨g, found, _⟩ := allowed_facts gs region r b h health
    obtain ⟨k, member, same⟩ := lookup_configured gs _ g found
    exact .inr ⟨k, g, member, same⟩

/-- A grant that can neither write nor administer. -/
def Grant.readOnly (g : Grant) : Prop := g.allows .write = false

theorem readOnly_not_admin (g : Grant) (h : g.readOnly) : g.allows .admin = false := by
  cases a : g.allows .admin with
  | false => rfl
  | true => rw [Grant.readOnly, allows_admin g .write a] at h; exact h

/-- For any path at all: without write and admin only methods that read pass below a namespace. -/
theorem read_only_methods (g : Grant) (method path : Str) (v : Version) (ns : Str)
    (tail : Option Str) (ro : g.readOnly) (h : target path = some (v, ns, tail))
    (ok : authorize g method path = true) :
    method = get ∨ method = head ∨ (method = post ∧ tail.getD [] ∈ readTails) ∨
      tail = some warmHint := by
  have na := readOnly_not_admin g ro
  rcases (authorize_namespace g method path v ns tail h).mp ok with ⟨_, admin⟩ | ⟨_, p, mem, has⟩
  · simp [na] at admin
  · unfold accepted at mem
    split at mem
    · rename_i hint
      cases tail with
      | none => exact absurd hint (by decide)
      | some t => simp at hint; simp [hint]
    · split at mem
      · rename_i reads
        rcases reads with a | a | a
        · exact .inl a
        · exact .inr (.inl a)
        · exact .inr (.inr (.inl a))
      · split at mem
        · simp at mem; subst mem; rw [Grant.readOnly] at ro; simp [ro] at has
        · simp at mem; subst mem; simp [na] at has

theorem below_target (c : Call) (h : c.routed) (v : Version) (tail : Option Str)
    (below : c.endpoint.below c.token = some (v, tail)) :
    target (c.endpoint.path c.ns c.token) = some (v, c.ns, tail) := by
  simp only [Endpoint.path, below]
  exact target_is_routed_namespace v c.ns tail h

theorem mutates_below (e : Endpoint) (token : Str) (h : e.mutates = true) :
    ∃ v tail, e.below token = some (v, tail) := by
  cases e <;> simp_all [Endpoint.mutates, Endpoint.below]

/-- A key without write and admin is refused by every endpoint that changes stored state. -/
theorem read_only_key_never_mutates (g : Grant) (c : Call) (ro : g.readOnly) (routed : c.routed)
    (ok : authorize g c.endpoint.method (c.endpoint.path c.ns c.token) = true) :
    c.endpoint.mutates = false := by
  cases m : c.endpoint.mutates with
  | false => rfl
  | true =>
    exfalso
    obtain ⟨v, tail, below⟩ := mutates_below _ c.token m
    have := read_only_methods g _ _ v c.ns tail ro (below_target c routed v tail below) ok
    revert m below this
    cases c.endpoint <;> simp only [Endpoint.mutates, Endpoint.below, Endpoint.method] <;>
      intro m below <;> simp at m below <;> obtain ⟨_, rfl⟩ := below <;> decide

/-- A key reaches only namespaces that its grant covers, whatever the endpoint and the method. -/
theorem scoped_key_confined_to_grant (g : Grant) (method path : Str) (v : Version) (ns : Str)
    (tail : Option Str) (h : target path = some (v, ns, tail))
    (ok : authorize g method path = true) : g.covers ns = true := by
  rcases (authorize_namespace g method path v ns tail h).mp ok with ⟨all, _⟩ | ⟨within, _⟩
  · exact everywhere_covers g ns all
  · exact within

/-- The namespace that a body passed on names as its source. -/
def Source.named : Source → Option Str
  | .plain (.text s) => some s
  | .object _ _ (.text s) => some s
  | _ => none

/-- Whether a source still holds a key or a region. -/
def Source.clean : Source → Prop
  | .object k r _ => k = .absent ∧ r = .absent
  | _ => True

theorem permit_ok (g : Grant) (out passed : Source) (n : Value) (h : permit g out n = .ok passed) :
    passed = out ∧ ∃ s, n = .text s ∧ g.allows .read = true ∧ g.covers s = true := by
  unfold permit at h
  cases n <;> simp at h
  rename_i s
  split at h
  · rename_i both
    simp at h both
    exact ⟨h.symm, s, rfl, both⟩
  · simp at h

theorem copy_ok (caller : Grant) (gs : Grants) (region : Option Str) (asked passed : Source)
    (h : checkCopy caller gs region asked = .ok passed) :
    passed.clean ∧ passed.named = asked.named ∧ (passed = .absent ↔ asked = .absent) ∧
      (asked = .absent ∨ ∃ s g, passed.named = some s ∧ g.allows .read = true ∧
        g.covers s = true ∧
        (g = caller ∨ ∃ k r, asked = .object (.text k) r (.text s) ∧ (k, g) ∈ gs)) := by
  cases asked with
  | absent => simp [checkCopy] at h; subst h; simp [Source.clean, Source.named]
  | plain n =>
    obtain ⟨rfl, s, rfl, reads, within⟩ := permit_ok _ _ _ _ h
    exact ⟨trivial, rfl, by simp, .inr ⟨s, caller, rfl, reads, within, .inl rfl⟩⟩
  | object k r n =>
    simp only [checkCopy] at h
    cases key : sourceGrant caller gs k with
    | forbidden => simp [key, Verdict.bind] at h
    | invalid => simp [key, Verdict.bind] at h
    | ok g =>
      cases reg : checkRegion region r with
      | forbidden => simp [key, reg, Verdict.bind] at h
      | invalid => simp [key, reg, Verdict.bind] at h
      | ok _ =>
        simp only [key, reg, Verdict.bind] at h
        obtain ⟨rfl, s, rfl, reads, within⟩ := permit_ok _ _ _ _ h
        refine ⟨⟨rfl, rfl⟩, rfl, by simp, .inr ⟨s, g, rfl, reads, within, ?_⟩⟩
        cases k <;> simp [sourceGrant] at key
        · exact .inl key.symm
        · rename_i k
          split at key
          · cases found : lookup gs (bearer k) with
            | none => simp [found] at key
            | some g' =>
              simp [found] at key
              subst key
              obtain ⟨k', member, same⟩ := lookup_configured gs _ _ found
              have : k = k' := List.append_cancel_left same
              subst this
              exact .inr ⟨k, r, rfl, member⟩
          · simp at key

theorem branch_ok (caller : Grant) (asked passed : Source)
    (h : checkBranch caller asked = .ok passed) :
    passed = asked ∧ passed.named = asked.named ∧ (passed = .absent ↔ asked = .absent) ∧
      (asked = .absent ∨ ∃ s, passed.named = some s ∧ caller.allows .read = true ∧
        caller.covers s = true) := by
  cases asked with
  | absent => simp [checkBranch] at h; subst h; simp [Source.named]
  | plain n =>
    obtain ⟨rfl, s, rfl, reads, within⟩ := permit_ok _ _ _ _ h
    simp [Source.named, reads, within]
  | object k r n =>
    obtain ⟨rfl, s, rfl, reads, within⟩ := permit_ok _ _ _ _ h
    simp [Source.named, reads, within]

theorem checkBody_ok (g : Grant) (gs : Grants) (region : Option Str) (b passed : Body)
    (h : checkBody g gs region b = .ok passed) :
    (g.allows .read = true ∨ b.inspecting.any Value.used = false) ∧
      checkCopy g gs region b.copy = .ok passed.copy ∧
      checkBranch g b.branch = .ok passed.branch ∧ passed.inspecting = b.inspecting := by
  unfold checkBody at h
  split at h
  · simp at h
  · rename_i reads
    cases c : checkCopy g gs region b.copy <;> simp [c, Verdict.bind] at h
    cases d : checkBranch g b.branch <;> simp [d, Verdict.bind] at h
    subst h
    refine ⟨?_, rfl, rfl, rfl⟩
    cases r : g.allows .read with
    | true => exact .inl rfl
    | false =>
      cases u : b.inspecting.any Value.used with
      | false => exact .inr rfl
      | true => exact absurd ⟨r, u⟩ reads

/-- A copy that passes names a source that the caller may read, or that the key given for the
source may read. The namespace checked is the one that is passed on. -/
theorem copy_source_is_readable (g : Grant) (gs : Grants) (region : Option Str) (b passed : Body)
    (h : checkBody g gs region b = .ok passed) (copies : b.copy ≠ .absent) :
    ∃ s by', passed.copy.named = some s ∧ b.copy.named = some s ∧ by'.allows .read = true ∧
      by'.covers s = true ∧
      (by' = g ∨ ∃ k r, b.copy = .object (.text k) r (.text s) ∧ (k, by') ∈ gs) := by
  obtain ⟨_, copy, _, _⟩ := checkBody_ok g gs region b passed h
  obtain ⟨_, same, _, missing | ⟨s, by', name, rest⟩⟩ := copy_ok g gs region _ _ copy
  · exact absurd missing copies
  · exact ⟨s, by', name, same ▸ name, rest⟩

/-- A branch that passes names a source that the grant of the caller covers, who may read it: a key
given for the source does not help. -/
theorem branch_source_is_readable_by_caller (g : Grant) (gs : Grants) (region : Option Str)
    (b passed : Body) (h : checkBody g gs region b = .ok passed) (branches : b.branch ≠ .absent) :
    ∃ s, passed.branch.named = some s ∧ g.allows .read = true ∧
      g.covers s = true := by
  obtain ⟨_, _, branch, _⟩ := checkBody_ok g gs region b passed h
  obtain ⟨_, _, _, missing | found⟩ := branch_ok g _ _ branch
  · exact absurd missing branches
  · exact found

/-- Without a key for the source, no copy or branch leaves the grant of the caller. -/
theorem scoped_key_never_reads_outside_its_grant (g : Grant) (gs : Grants) (region : Option Str)
    (b passed : Body) (h : checkBody g gs region b = .ok passed)
    (own : ∀ k r n, b.copy = .object k r n → k = .absent) (s : Str)
    (named : passed.copy.named = some s ∨ passed.branch.named = some s) :
    g.covers s = true := by
  obtain ⟨_, copy, branch, _⟩ := checkBody_ok g gs region b passed h
  rcases named with name | name
  · obtain ⟨_, _, both, missing | ⟨s', by', name', _, within, who⟩⟩ := copy_ok g gs region _ _ copy
    · rw [both.mpr missing] at name; simp [Source.named] at name
    · rw [name] at name'; simp at name'; subst name'
      rcases who with rfl | ⟨k, r, e, _⟩
      · exact within
      · exact absurd (own _ _ _ e) (by simp)
  · obtain ⟨_, _, both, missing | ⟨s', name', _, within⟩⟩ := branch_ok g _ _ branch
    · rw [both.mpr missing] at name; simp [Source.named] at name
    · rw [name] at name'; simp at name'; subst name'; exact within

/-- The copy source passed on holds no key and no region, so neither can be stored with it. -/
theorem source_key_is_removed (g : Grant) (gs : Grants) (region : Option Str) (b passed : Body)
    (h : checkBody g gs region b = .ok passed) : passed.copy.clean := by
  obtain ⟨_, copy, _, _⟩ := checkBody_ok g gs region b passed h
  exact (copy_ok g gs region _ _ copy).1

/-- Without read, a write that evaluates a filter over documents or reports them is refused. -/
theorem without_read_no_inspecting_write (g : Grant) (gs : Grants) (region : Option Str)
    (b passed : Body) (h : checkBody g gs region b = .ok passed) (blind : g.allows .read = false) :
    ∀ v, v ∈ b.inspecting → v.used = false := by
  obtain ⟨reads | none, _⟩ := checkBody_ok g gs region b passed h
  · simp [blind] at reads
  · intro v m
    cases u : v.used with
    | false => rfl
    | true => rw [List.any_eq_true.mpr ⟨v, m, u⟩] at none; contradiction

/-- Without read, no endpoint that passes answers with stored content whatever the request says. -/
theorem without_read_nothing_reveals (g : Grant) (c : Call) (routed : c.routed)
    (blind : g.allows .read = false)
    (ok : authorize g c.endpoint.method (c.endpoint.path c.ns c.token) = true) :
    c.endpoint.reveals = false := by
  have na : g.allows .admin = false := by
    cases a : g.allows .admin with
    | false => rfl
    | true => rw [allows_admin g .read a] at blind; exact blind
  have reach : ∀ v tail, c.endpoint.below c.token = some (v, tail) →
      ∃ p, p ∈ accepted c.endpoint.method (tail.getD []) ∧ g.allows p = true := by
    intro v tail below
    rcases (authorize_namespace g _ _ v c.ns tail (below_target c routed v tail below)).mp ok with
      ⟨_, admin⟩ | ⟨_, some⟩
    · simp [na] at admin
    · exact some
  have operation : accepted get ("operations/".toList ++ c.token) = [.read] := by
    unfold accepted
    have other : "operations/".toList ++ c.token ≠ warmHint := by
      intro e
      have := congrArg List.head? e
      revert this
      show some 'o' ≠ some 'h'
      decide
    rw [if_neg other, if_pos (.inl rfl)]
  revert reach
  cases c.endpoint <;> simp only [Endpoint.reveals, Endpoint.below, Endpoint.method] <;>
    intro reach <;>
    first
    | contradiction
    | trivial
    | (obtain ⟨p, mem, has⟩ := reach _ _ rfl
       have : p = .read := by
         first
         | (change p ∈ accepted get ("operations/".toList ++ c.token) at mem
            rw [operation] at mem; simpa using mem)
         | (change p ∈ [Permission.read] at mem; simpa using mem)
       rw [this, blind] at has
       contradiction)

/-- Without read, the answer to a change of metadata or schema does not depend on what is stored. -/
theorem change_answer_without_read (g : Grant) (stored other changed : α)
    (blind : g.allows .read = false) :
    changeAnswer g stored changed = changeAnswer g other changed := by
  simp [changeAnswer, blind]

/-- Without read, no answer of any endpoint that passes depends on what is stored. -/
theorem without_read_answers_ignore_storage (g : Grant) (c : Call) (routed : c.routed)
    (blind : g.allows .read = false)
    (ok : authorize g c.endpoint.method (c.endpoint.path c.ns c.token) = true)
    (stored other request : α) :
    c.endpoint.answer g stored request = c.endpoint.answer g other request := by
  simp [Endpoint.answer, without_read_nothing_reveals g c routed blind ok, changeAnswer, blind]

/-- A key with only write does reach the change of the schema, so the theorem above says something. -/
theorem schema_change_passes_without_read :
    ∃ (g : Grant) (c : Call), g.allows .read = false ∧ c.endpoint.answersChange = true ∧
      authorize g c.endpoint.method (c.endpoint.path c.ns c.token) = true :=
  ⟨⟨[], [[]], [.write]⟩, ⟨.updateSchema, ['n'], [], ⟨[], .absent, .absent⟩⟩, by decide⟩

theorem narrow_spec (asked own n : Str) :
    ((narrow asked own).any fun p => p.isPrefixOf n) = true ↔
      own.isPrefixOf n = true ∧ asked.isPrefixOf n = true := by
  unfold narrow
  split
  · rename_i wider
    simp only [Option.any]
    exact ⟨fun h => ⟨h, prefix_trans _ _ _ wider h⟩, fun h => h.1⟩
  · rename_i a
    split
    · rename_i narrower
      simp only [Option.any]
      exact ⟨fun h => ⟨prefix_trans _ _ _ narrower h, h⟩, fun h => h.2⟩
    · rename_i b
      constructor
      · intro h; simp [Option.any] at h
      · intro ⟨h, k⟩
        rcases prefix_comparable _ _ n h k with e | e
        · exact absurd e b
        · exact absurd e a

/-- A listing shows a name if and only if it exists, the grant of the key covers it and it starts
with the prefix that was asked for. -/
theorem listing_is_confined (g : Grant) (asked n : Str) (names : List Str) :
    n ∈ visible g asked names ↔
      n ∈ names ∧ g.covers n = true ∧ asked.isPrefixOf n = true := by
  simp only [visible, List.mem_filter, Bool.or_eq_true, List.any_eq_true, Bool.and_eq_true,
    decide_eq_true_eq, covers_iff, narrow_spec]
  constructor
  · rintro ⟨a, ⟨p, member, starts, c⟩ | ⟨b, c⟩⟩
    · exact ⟨a, .inr ⟨p, member, starts⟩, c⟩
    · exact ⟨a, .inl b, c⟩
  · rintro ⟨a, b | ⟨p, member, starts⟩, c⟩
    · exact ⟨a, .inr ⟨b, c⟩⟩
    · exact ⟨a, .inl ⟨p, member, starts, c⟩⟩

/-- A grant with admin on every namespace passes for every method and path. -/
theorem admin_authorizes_everything (g : Grant) (method path : Str) (all : g.everywhere = true)
    (admin : g.allows .admin = true) : authorize g method path = true := by
  simp [authorize, all, admin]

/-- A source that names a namespace and brings no key, with a region that fits if it has one. -/
def Source.ownNamed (region : Option Str) : Source → Prop
  | .absent => True
  | .plain n => ∃ s, n = .text s
  | .object k r n => k = .absent ∧ checkRegion region r = .ok () ∧ ∃ s, n = .text s

theorem permit_all (g : Grant) (out : Source) (s : Str) (all : g.everywhere = true)
    (admin : g.allows .admin = true) : permit g out (.text s) = .ok out := by
  simp [permit, everywhere_covers g s all, allows_admin g .read admin]

theorem load_spec (admin reader : Str) (file : List Entry) (gs : Grants)
    (h : load admin reader file = some gs) :
    gs = (adminEntry admin :: (readerEntries reader ++ file)).map Entry.grant ∧
      (adminEntry admin :: (readerEntries reader ++ file)).all Entry.valid = true ∧
      distinct ((adminEntry admin :: (readerEntries reader ++ file)).map Entry.key) = true := by
  unfold load at h
  simp only at h
  split at h
  · rename_i good
    simp only [Bool.and_eq_true] at good
    exact ⟨by simpa using h.symm, good⟩
  · contradiction

theorem admin_grant (admin : Str) : (adminEntry admin).grant = (admin, ⟨[], [[]], [.admin]⟩) := by
  have : [("admin".toList : Str)].filterMap permission = [.admin] := by decide
  simp only [adminEntry, Entry.grant, this]
  rfl

/-- The admin key is never refused: every request passes, unless its body names a source
wrongly or brings another key for it. -/
theorem admin_key_is_never_refused (admin reader : Str) (file : List Entry) (gs : Grants)
    (region : Option Str) (r : Request) (loaded : load admin reader file = some gs)
    (key : r.authorization = bearer admin) (copy : r.body.copy.ownNamed region)
    (branch : r.body.branch.ownNamed region) : ∃ b, decide gs region r = .allowed b := by
  unfold decide
  split
  · exact ⟨_, rfl⟩
  · have found : lookup gs r.authorization = some ⟨[], [[]], [.admin]⟩ := by
      rw [(load_spec _ _ _ _ loaded).1, key]
      simp only [List.map, admin_grant]
      simp [lookup, List.find?]
    have ok := fun m p => admin_authorizes_everything ⟨[], [[]], [.admin]⟩ m p (by decide) (by decide)
    simp only [found, ok]
    simp only [Bool.true_eq_false, if_false]
    split
    · have named := fun out s => permit_all ⟨[], [[]], [.admin]⟩ out s (by decide) (by decide)
      have reads : Grant.allows ⟨[], [[]], [.admin]⟩ .read = true := by decide
      unfold checkBody
      rw [if_neg (by simp [reads])]
      cases c : r.body.copy <;> cases d : r.body.branch <;>
        simp only [c, d, Source.ownNamed] at copy branch <;>
        (try obtain ⟨rfl, fits, _, rfl⟩ := copy) <;> (try obtain ⟨_, rfl⟩ := copy) <;>
        (try obtain ⟨rfl, _, _, rfl⟩ := branch) <;> (try obtain ⟨_, rfl⟩ := branch) <;>
        simp_all [checkCopy, checkBranch, sourceGrant, Verdict.bind, Verdict.decision]
    · exact ⟨_, rfl⟩

/-- `h` is as wide as `g`: it covers each name of `g`, begins each prefix of `g` with one of its own
and has every permission of `g`. -/
def Grant.le (g h : Grant) : Prop :=
  ((∀ n, n ∈ g.names → h.covers n = true) ∧
      ∀ p, p ∈ g.prefixes → ∃ q, q ∈ h.prefixes ∧ q.isPrefixOf p = true) ∧
    ∀ p, p ∈ g.permissions → p ∈ h.permissions

theorem prefix_refl (a : Str) : a.isPrefixOf a = true := by
  have := prefix_append a []
  simpa using this

theorem Grant.le_refl (g : Grant) : g.le g :=
  ⟨⟨fun n h => (covers_iff g n).mpr (.inl h), fun p h => ⟨p, h, prefix_refl p⟩⟩, fun _ h => h⟩

theorem covers_mono (g h : Grant) (le : g.le h) (n : Str) (ok : g.covers n = true) :
    h.covers n = true := by
  rcases (covers_iff g n).mp ok with name | ⟨p, member, starts⟩
  · exact le.1.1 n name
  · obtain ⟨q, member', shorter⟩ := le.1.2 p member
    exact (covers_iff h n).mpr (.inr ⟨q, member', prefix_trans _ _ _ shorter starts⟩)

theorem everywhere_mono (g h : Grant) (le : g.le h) (ok : g.everywhere = true) :
    h.everywhere = true := by
  simp only [Grant.everywhere, decide_eq_true_eq] at ok ⊢
  obtain ⟨q, member, shorter⟩ := le.1.2 [] ok
  exact prefix_nil q shorter ▸ member

theorem allows_mono (g h : Grant) (le : g.le h) (p : Permission) (ok : g.allows p = true) :
    h.allows p = true := by
  simp [Grant.allows] at ok ⊢
  exact ok.imp (le.2 _) (le.2 _)

/-- A wider grant passes wherever the narrower one does. -/
theorem authorize_mono (g h : Grant) (le : g.le h) (method path : Str)
    (ok : authorize g method path = true) : authorize h method path = true := by
  have wider := allows_mono g h le
  have all := everywhere_mono g h le
  unfold authorize at ok ⊢
  split
  · rfl
  · rename_i nh
    rw [if_neg (fun e => nh ⟨all e.1, wider _ e.2⟩)] at ok
    split
    · rename_i p1; rw [if_pos p1] at ok; exact wider _ ok
    · rename_i p1
      rw [if_neg p1] at ok
      split
      · rfl
      · rename_i p2
        rw [if_neg (fun e => p2 ⟨e.1, wider _ e.2⟩)] at ok
        split
        · rename_i p3
          rw [if_pos p3] at ok
          simp at ok ⊢
          exact ⟨all ok.1, ok.2.imp (wider _) (wider _)⟩
        · rename_i p3
          rw [if_neg p3] at ok
          cases t : target path with
          | none => simp [t] at ok
          | some found =>
            obtain ⟨v, ns, tail⟩ := found
            simp [t] at ok ⊢
            exact ⟨covers_mono g h le ns ok.1, ok.2.imp fun p e => ⟨e.1, wider _ e.2⟩⟩

/-- Every header that `gs` accepts is accepted by `hs` with a grant that covers the old one. -/
def Grants.le (gs hs : Grants) : Prop :=
  ∀ a g, lookup gs a = some g → ∃ h, lookup hs a = some h ∧ g.le h

theorem permit_mono (g h : Grant) (le : g.le h) (out passed : Source) (n : Value)
    (ok : permit g out n = .ok passed) : permit h out n = .ok passed := by
  obtain ⟨rfl, s, rfl, reads, within⟩ := permit_ok _ _ _ _ ok
  simp [permit, allows_mono g h le _ reads, covers_mono g h le s within]

theorem checkBody_mono (g h : Grant) (gs hs : Grants) (region : Option Str) (b passed : Body)
    (le : g.le h) (les : Grants.le gs hs) (ok : checkBody g gs region b = .ok passed) :
    checkBody h hs region b = .ok passed := by
  obtain ⟨reads, copy, branch, same⟩ := checkBody_ok g gs region b passed ok
  have copies : checkCopy h hs region b.copy = .ok passed.copy := by
    cases c : b.copy with
    | absent => rw [c] at copy; exact copy
    | plain n => rw [c] at copy; exact permit_mono g h le _ _ _ copy
    | object k r n =>
      rw [c] at copy
      simp only [checkCopy] at copy ⊢
      cases key : sourceGrant g gs k with
      | forbidden => simp [key, Verdict.bind] at copy
      | invalid => simp [key, Verdict.bind] at copy
      | ok g' =>
        have : ∃ h', sourceGrant h hs k = .ok h' ∧ g'.le h' := by
          cases k <;> simp [sourceGrant] at key ⊢
          · exact key ▸ le
          · rename_i k
            split at key
            · rename_i valid
              cases found : lookup gs (bearer k) with
              | none => simp [found] at key
              | some g'' =>
                simp [found] at key
                subst key
                obtain ⟨h', found', le'⟩ := les _ _ found
                exact ⟨h', by simp [valid, found'], le'⟩
            · simp at key
        obtain ⟨h', key', le'⟩ := this
        cases reg : checkRegion region r with
        | forbidden => simp [key, reg, Verdict.bind] at copy
        | invalid => simp [key, reg, Verdict.bind] at copy
        | ok _ =>
          simp only [key, key', reg, Verdict.bind] at copy ⊢
          exact permit_mono g' h' le' _ _ _ copy
  have branches : checkBranch h b.branch = .ok passed.branch := by
    cases c : b.branch <;> rw [c] at branch
    · exact branch
    · exact permit_mono g h le _ _ _ branch
    · exact permit_mono g h le _ _ _ branch
  unfold checkBody
  have free : ¬ (h.allows .read = false ∧ b.inspecting.any Value.used = true) := by
    intro ⟨blind, used⟩
    rcases reads with reads | none
    · rw [allows_mono g h le _ reads] at blind; contradiction
    · rw [none] at used; contradiction
  rw [if_neg free, copies, branches]
  simp only [Verdict.bind]
  rw [← same]

/-- Whatever is allowed stays allowed, with the same body, when the grants become wider. -/
theorem decide_mono (gs hs : Grants) (les : Grants.le gs hs) (region : Option Str) (r : Request)
    (b : Body) (ok : decide gs region r = .allowed b) : decide hs region r = .allowed b := by
  by_cases health : r.path = "/healthz".toList
  · unfold decide at ok ⊢; rw [if_pos health] at ok ⊢; exact ok
  · obtain ⟨g, found, passes, checked, same⟩ := allowed_facts gs region r b ok health
    obtain ⟨h, found', le⟩ := les _ _ found
    unfold decide
    rw [if_neg health]
    simp only [found', authorize_mono g h le _ _ passes]
    cases w : writesBody r.method r.path with
    | false => simp [same w]
    | true => simp [checkBody_mono g h gs hs region _ _ le les (checked w), Verdict.decision]

/-- One more key, at any place in the file, changes no lookup that succeeded before. -/
theorem lookup_insert (x : Str × Grant) (after : Grants) : ∀ (before : Grants),
    (∀ e, e ∈ before ++ after → e.1 ≠ x.1) → Grants.le (before ++ after) (before ++ x :: after)
  | [], fresh, a, g, h => by
    refine ⟨g, ?_, g.le_refl⟩
    obtain ⟨k, member, same⟩ := lookup_configured _ _ _ h
    have : ¬ bearer x.1 = a := by
      intro e
      exact fresh _ member (List.append_cancel_left (same.symm.trans e.symm))
    simp only [List.nil_append] at h ⊢
    unfold lookup at h ⊢
    simp [List.find?, this, h]
  | y :: ys, fresh, a, g, h => by
    have rest := lookup_insert x after ys (fun e m => fresh e (by simp at m ⊢; exact .inr m)) a g
    unfold lookup at h rest ⊢
    by_cases c : bearer y.1 = a
    · simp [List.find?, c] at h ⊢; exact h ▸ g.le_refl
    · simp [List.find?, c] at h rest ⊢
      obtain ⟨e, found, same⟩ := h
      exact rest e found same

theorem member_append {α : Type} (x : α) (bs : List α) : ∀ as : List α,
    x ∈ as ++ bs ↔ x ∈ as ∨ x ∈ bs
  | [] => by simp
  | a :: as => by simp [member_append x bs as, or_assoc]

theorem distinct_insert (k : Str) (after : List Str) : ∀ (before : List Str),
    distinct (before ++ k :: after) = true →
      distinct (before ++ after) = true ∧ ∀ e, e ∈ before ++ after → e ≠ k
  | [], h => by
    simp [distinct] at h ⊢
    exact ⟨h.2, fun e m same => h.1 (same ▸ m)⟩
  | y :: ys, h => by
    change distinct (y :: (ys ++ k :: after)) = true at h
    change distinct (y :: (ys ++ after)) = true ∧ ∀ e, e ∈ y :: (ys ++ after) → e ≠ k
    simp only [distinct, Bool.and_eq_true, decide_eq_true_eq] at h ⊢
    obtain ⟨apart, rest⟩ := h
    have := distinct_insert k after ys rest
    simp only [member_append, List.mem_cons] at apart this ⊢
    refine ⟨⟨fun m => apart (m.imp id .inr), this.1⟩, fun e m => ?_⟩
    rcases m with rfl | m | m
    · exact fun same => apart (.inr (.inl same))
    · exact this.2 e (.inl m)
    · exact this.2 e (.inr m)

/-- A server that starts with one more entry in the access file also starts without it, and
allows with it everything that it allows without it. -/
theorem adding_a_grant_never_removes_access (admin reader : Str) (before after : List Entry)
    (e : Entry) (hs : Grants) (loaded : load admin reader (before ++ e :: after) = some hs) :
    ∃ gs, load admin reader (before ++ after) = some gs ∧
      ∀ region r b, decide gs region r = .allowed b → decide hs region r = .allowed b := by
  obtain ⟨content, valid, apart⟩ := load_spec _ _ _ _ loaded
  obtain ⟨first, shape⟩ : ∃ first : List Entry, ∀ tail : List Entry,
      adminEntry admin :: (readerEntries reader ++ (before ++ tail)) = first ++ tail :=
    ⟨adminEntry admin :: (readerEntries reader ++ before), fun tail => by simp⟩
  rw [shape] at content valid apart
  simp only [List.map_append, List.map] at apart
  obtain ⟨apart', fresh⟩ := distinct_insert _ _ _ apart
  refine ⟨(first ++ after).map Entry.grant, ?_, ?_⟩
  · unfold load
    simp only [shape]
    rw [if_pos]
    simp only [Bool.and_eq_true]
    refine ⟨?_, by simpa only [List.map_append] using apart'⟩
    simp only [List.all_eq_true] at valid ⊢
    refine fun x m => valid x ?_
    simp only [member_append, List.mem_cons] at m ⊢
    exact m.imp id .inr
  · intro region r b ok
    refine decide_mono _ _ ?_ region r b ok
    rw [content]
    simp only [List.map_append, List.map]
    refine lookup_insert e.grant _ _ (fun x m => ?_)
    rw [← List.map_append] at m
    obtain ⟨y, member, rfl⟩ := List.mem_map.mp m
    exact fresh y.key (by rw [← List.map_append]; exact List.mem_map_of_mem _ member)

/-- The namespaces with their content. -/
abbrev Store (α : Type) := Str → α

/-- How endpoints run. The comparison with the real server checks the condition `Frame`. -/
abbrev Run (α : Type) := Store α → Call → Body → Store α

/-- An endpoint changes at most the namespace in its path, and only if it is a mutating one. -/
def Frame (run : Run α) : Prop :=
  ∀ s c b n, run s c b n ≠ s n → c.endpoint.mutates = true ∧ n = c.ns

def serve (run : Run α) (gs : Grants) (region : Option Str) (authorization : Str) (s : Store α)
    (c : Call) : Store α :=
  match decide gs region (c.request authorization) with
  | .allowed b => run s c b
  | _ => s

theorem serve_change (run : Run α) (frame : Frame run) (gs : Grants) (region : Option Str)
    (a : Str) (g : Grant) (key : lookup gs a = some g) (s : Store α) (c : Call)
    (routed : c.routed) (n : Str) (changed : serve run gs region a s c n ≠ s n) :
    g.allows .write = true ∧ g.covers n = true := by
  unfold serve at changed
  cases d : decide gs region (c.request a) with
  | unauthenticated => simp [d] at changed
  | forbidden => simp [d] at changed
  | invalid => simp [d] at changed
  | allowed b =>
    simp only [d] at changed
    obtain ⟨mutates, rfl⟩ := frame s c b n changed
    obtain ⟨v, tail, below⟩ := mutates_below _ c.token mutates
    have at' := below_target c routed v tail below
    have health : (c.request a).path ≠ "/healthz".toList := by
      intro e
      have e : c.endpoint.path c.ns c.token = "/healthz".toList := e
      rw [e, target_health] at at'
      contradiction
    obtain ⟨g', found, ok, _⟩ := allowed_facts gs region _ b d health
    have : g' = g := by
      have found : lookup gs a = some g' := found
      rw [key] at found; simp at found; exact found.symm
    subst this
    refine ⟨?_, scoped_key_confined_to_grant g' _ _ v c.ns tail at' ok⟩
    cases w : g'.allows .write with
    | true => rfl
    | false => rw [read_only_key_never_mutates g' c w routed ok] at mutates; contradiction

/-- No sequence of requests with a key without write and admin changes any namespace. -/
theorem read_only_history_changes_nothing (run : Run α) (frame : Frame run) (gs : Grants)
    (region : Option Str) (a : Str) (g : Grant) (key : lookup gs a = some g) (ro : g.readOnly) :
    ∀ (calls : List Call) (s : Store α), (∀ c, c ∈ calls → c.routed) →
      calls.foldl (serve run gs region a) s = s
  | [], _, _ => rfl
  | c :: cs, s, routed => by
    have same : serve run gs region a s c = s := by
      funext n
      by_cases e : serve run gs region a s c n = s n
      · exact e
      · have := (serve_change run frame gs region a g key s c (routed c (by simp)) n e).1
        rw [Grant.readOnly] at ro; rw [ro] at this; contradiction
    simp only [List.foldl, same]
    exact read_only_history_changes_nothing run frame gs region a g key ro cs s
      (fun c m => routed c (by simp [m]))

/-- No sequence of requests with a scoped key changes a namespace that its grant does not cover. -/
theorem scoped_history_stays_in_its_grant (run : Run α) (frame : Frame run) (gs : Grants)
    (region : Option Str) (a : Str) (g : Grant) (key : lookup gs a = some g) (n : Str)
    (outside : g.covers n = false) :
    ∀ (calls : List Call) (s : Store α), (∀ c, c ∈ calls → c.routed) →
      calls.foldl (serve run gs region a) s n = s n
  | [], _, _ => rfl
  | c :: cs, s, routed => by
    have same : serve run gs region a s c n = s n := by
      by_cases e : serve run gs region a s c n = s n
      · exact e
      · have := (serve_change run frame gs region a g key s c (routed c (by simp)) n e).2
        rw [outside] at this; contradiction
    simp only [List.foldl]
    rw [scoped_history_stays_in_its_grant run frame gs region a g key n outside cs _
      (fun c m => routed c (by simp [m])), same]

end Access

open Lean Access

def text (j : Json) : Except String Str := do return (← j.getStr?).toList

def field (j : Json) (name : String) : Except String Json := j.getObjVal? name

/-- A value is its kind, or an equals sign and the text. -/
def readValue (j : Json) : Except String Value := do
  match ← j.getStr? with
  | "absent" => return .absent
  | "null" => return .null
  | "no" => return .no
  | "zero" => return .zero
  | "other" => return .other
  | s => match s.toList with
    | '=' :: rest => return .text rest
    | _ => throw s!"unknown value {s}"

def writeValue : Value → String
  | .absent => "absent" | .null => "null" | .no => "no" | .zero => "zero" | .other => "other"
  | .text s => String.mk ('=' :: s)

/-- A source has no value if it is missing, one if it is not an object, and three if it is. -/
def readSource (j : Json) : Except String Source := do
  match (← (← j.getArr?).toList.mapM readValue) with
  | [] => return .absent
  | [n] => return .plain n
  | [k, r, n] => return .object k r n
  | _ => throw "unknown source"

def writeSource : Source → Json
  | .absent => .arr #[]
  | .plain n => .arr #[writeValue n]
  | .object k r n => .arr #[writeValue k, writeValue r, writeValue n]

def texts (j : Json) : Except String (List Str) := do (← j.getArr?).toList.mapM text

def optionally (read : Json → Except String α) (j : Json) (name : String) :
    Except String (Option α) :=
  match j.getObjVal? name with
  | .error _ => return none
  | .ok value => return some (← read value)

def readEntry (j : Json) : Except String Entry := do
  return ⟨← text (← field j "key"), ← optionally text j "prefix", ← optionally texts j "prefixes",
    ← optionally texts j "names", ← texts (← field j "permissions")⟩

def readOption (j : Json) : Except String (Option Str) :=
  match j with
  | .null => return none
  | _ => return some (← text j)

structure Server where
  grants : Grants := []
  region : Option Str := none

def endpoints : List Endpoint :=
  [.healthz, .root, .metrics, .listing, .writeV1, .writeV2, .async, .operation, .deleteV1,
   .deleteV2, .metadataV1, .metadataV2, .deleteIndex, .patchMetadata, .schema, .updateSchema,
   .warm, .queryV1, .queryV2, .explain, .recall, .recallLegacy, .exportV1, .headV1]

/-- The list that is printed for the comparison has every endpoint. -/
theorem endpoints_complete (e : Endpoint) : e ∈ endpoints := by
  cases e <;> decide

def answer (server : Server) (j : Json) : Except String (Server × Json) := do
  match ← (← field j "op").getStr? with
  | "load" =>
    let file ← (← (← field j "file").getArr?).toList.mapM readEntry
    match load (← text (← field j "admin")) (← text (← field j "reader")) file with
    | none => return ({}, .str "refused")
    | some grants => return ({ grants, region := ← readOption (← field j "region") }, .str "loaded")
  | "decide" =>
    let body : Body :=
      { inspecting := ← (← (← field j "inspecting").getArr?).toList.mapM readValue
        copy := ← readSource (← field j "copy")
        branch := ← readSource (← field j "branch") }
    let request : Request :=
      { method := ← text (← field j "method"), path := ← text (← field j "path")
        authorization := ← text (← field j "authorization"), body }
    return (server, match Access.decide server.grants server.region request with
      | .unauthenticated => .str "unauthenticated"
      | .forbidden => .str "forbidden"
      | .invalid => .str "invalid"
      | .allowed b => .arr #[writeSource b.copy, writeSource b.branch])
  | "list" =>
    let names ← (← (← field j "names").getArr?).toList.mapM text
    let asked ← text (← field j "asked")
    return (server, match lookup server.grants (← text (← field j "authorization")) with
      | none => .null
      | some g => .arr ((visible g asked names).map fun n => Json.str (String.mk n)).toArray)
  | "metadata" =>
    return (server, match lookup server.grants (← text (← field j "authorization")) with
      | none => .null
      | some g => .str (changeAnswer g "stored" "changed"))
  | "endpoints" =>
    return (server, .arr (endpoints.map fun e => Json.arr
      #[.str (String.mk e.method), .str (String.mk (e.path "{name}".toList "{token}".toList)),
        .bool e.mutates, .bool e.reveals, .bool e.answersChange]).toArray)
  | other => throw s!"unknown operation {other}"

/-- Answer every line of the standard input with one line. -/
partial def serveLines (input : IO.FS.Stream) (server : Server) : IO Unit := do
  let line ← input.getLine
  unless line.isEmpty do
    match Json.parse line >>= answer server with
    | .error e => throw (IO.userError e)
    | .ok (next, reply) =>
      IO.println reply.compress
      serveLines input next

def main : IO Unit := do serveLines (← IO.getStdin) {}
