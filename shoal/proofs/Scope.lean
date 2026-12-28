import Lean
open Lean (Json)

namespace Scope

theorem contains_iff [DecidableEq α] {a : α} {l : List α} : l.contains a = true ↔ a ∈ l := by
  induction l with
  | nil => simp [List.contains, List.elem]
  | cons b rest ih =>
    simp only [List.contains, List.elem] at ih ⊢
    by_cases h : a = b
    · simp [h]
    · have : (a == b) = false := by simpa using h
      simp [this, h, ih]

theorem length_filter_le (p : α → Bool) (l : List α) : (l.filter p).length ≤ l.length := by
  induction l with
  | nil => exact Nat.le_refl _
  | cons a rest ih => cases h : p a <;> simp [List.filter, h] <;> omega

theorem mem_append {a : α} {l r : List α} : a ∈ l ++ r ↔ a ∈ l ∨ a ∈ r := by
  induction l with
  | nil => simp
  | cons b rest ih => simp [ih, or_assoc]

theorem find_some {p : α → Bool} {l : List α} {a : α} (h : l.find? p = some a) : a ∈ l ∧ p a = true := by
  induction l with
  | nil => cases h
  | cons b rest ih =>
    simp only [List.find?] at h
    split at h
    · cases h; exact ⟨List.mem_cons_self _ _, by assumption⟩
    · exact ⟨List.mem_cons_of_mem _ (ih h).1, (ih h).2⟩

theorem mem_filterMap {f : α → Option β} {l : List α} {b : β} : b ∈ l.filterMap f ↔ ∃ a ∈ l, f a = some b := by
  induction l with
  | nil => simp [List.filterMap]
  | cons a rest ih =>
    cases h : f a with
    | none => simp [List.filterMap, h, ih]
    | some c =>
      simp only [List.filterMap, h, List.mem_cons, ih]
      constructor
      · rintro (rfl | ⟨x, hx, he⟩)
        · exact ⟨a, .inl rfl, h⟩
        · exact ⟨x, .inr hx, he⟩
      · rintro ⟨x, rfl | hx, he⟩
        · rw [h] at he; cases he; exact .inl rfl
        · exact .inr ⟨x, hx, he⟩

theorem filter_filter (p q : α → Bool) (l : List α) (h : ∀ a, p a = true → q a = true) :
    (l.filter q).filter p = l.filter p := by
  induction l with
  | nil => rfl
  | cons a rest ih =>
    cases hq : q a <;> cases hp : p a <;> simp [List.filter, hq, hp, ih]
    exact absurd (h a hp) (by simp [hq])

abbrev Id := String

/-- The kinds of channel: public, private, and a direct message, whose members are the people in it. -/
inductive Kind
  | everybody | members | direct
  deriving DecidableEq, Repr

structure Channel where
  id : Id
  kind : Kind
  archived : Bool
  deriving DecidableEq, Repr

inductive Value
  | null
  | bool (value : Bool)
  | num (value : Int)
  | text (value : String)
  deriving DecidableEq, Repr, Inhabited

/-- A row of the index, or one that the app builds in the same shape. -/
structure Row where
  id : Id
  fields : List (String × Value)
  deriving DecidableEq, Repr

def Row.get (row : Row) (field : String) : Value :=
  if field = "id" then .text row.id else (row.fields.lookup field).getD .null

/-- What the app database knows about one row, with the channel it is in. -/
structure Fact where
  id : Id
  channel : Id
  fields : List (String × Value)
  body : String
  deriving DecidableEq, Repr

/-- The row under the id that the index used, with every attribute from the app. -/
def Fact.row (fact : Fact) (id : Id) : Row := ⟨id, ("channel_id", .text fact.channel) :: fact.fields⟩

inductive Scope
  | messages | threads | memory | documents
  deriving DecidableEq, Repr

/-- The app database: the source of truth for permissions and for every attribute that goes further. -/
structure App where
  channels : List Channel := []
  /-- Pairs of a channel and a person. -/
  members : List (Id × Id) := []
  administrators : List Id := []
  facts : Scope → List Fact := fun _ => []

/-- The rule: a public channel, or any other with a membership. The property that all theorems end in. -/
def MayRead (app : App) (person channel : Id) : Prop :=
  ∃ c ∈ app.channels, c.id = channel ∧ (c.kind = .everybody ∨ (channel, person) ∈ app.members)

/-- `searchedChannelIds` of store.ts. -/
def searched (app : App) (person : Id) : List Id :=
  (app.channels.filter fun c =>
    (c.kind = .everybody || (c.id, person) ∈ app.members) && !c.archived).map (·.id)

structure Viewer where
  person : Id
  channels : List Id
  deriving Repr

def viewerFor (app : App) (person : Id) : Viewer := ⟨person, searched app person⟩

/-- `readableNow`: the channels of a viewer that they may still read when the answer arrives. -/
def readableNow (app : App) (viewer : Viewer) : List Id :=
  viewer.channels.filter (searched app viewer.person).contains

/-- `within`: the same person, limited to some channels. No choice means no limit. -/
def within (viewer : Viewer) (chosen : List Id) : Viewer :=
  if chosen.isEmpty then viewer else { viewer with channels := viewer.channels.filter chosen.contains }

inductive Order
  | gt | gte | lt | lte
  deriving DecidableEq, Repr

/-- The conditions that Shoal sends. `words` stands for every condition on text and carries the texts that meet it, so a
theorem about all filters covers any meaning that such a condition may have. -/
inductive Filter
  | equal (field : String) (value : Value)
  | differs (field : String) (value : Value)
  | among (field : String) (values : List Value)
  | outside (field : String) (values : List Value)
  | order (order : Order) (field : String) (value : Value)
  | words (field : String) (texts : List Value)
  | every (parts : List Filter)
  | any (parts : List Filter)
  | neg (part : Filter)
  deriving Repr, Inhabited

/-- A wanted truth value also matches 0, 1 and a missing value, as in the app. -/
def sameValue (own wanted : Value) : Bool :=
  match wanted with
  | .bool b => (match own with
    | .null => false
    | .bool o => o
    | .num n => n != 0
    | .text t => t != "") == b
  | other => own = other

def isBelow : Value → Value → Bool
  | .num a, .num b => a < b
  | .text a, .text b => a < b
  | _, _ => false

def inOrder (order : Order) (own wanted : Value) : Bool :=
  own != .null && match order with
    | .gt => isBelow wanted own
    | .gte => !isBelow own wanted
    | .lt => isBelow own wanted
    | .lte => !isBelow wanted own

mutual
/-- Whether a row meets a filter. -/
def holds : Filter → Row → Bool
  | .equal field value, row => sameValue (row.get field) value
  | .differs field value, row => !sameValue (row.get field) value
  | .among field values, row => values.any (sameValue (row.get field))
  | .outside field values, row => !values.any (sameValue (row.get field))
  | .order order field value, row => inOrder order (row.get field) value
  | .words field texts, row => texts.contains (row.get field)
  | .every parts, row => holdEvery parts row
  | .any parts, row => holdAny parts row
  | .neg part, row => !holds part row
def holdEvery : List Filter → Row → Bool
  | [], _ => true
  | part :: rest, row => holds part row && holdEvery rest row
def holdAny : List Filter → Row → Bool
  | [], _ => false
  | part :: rest, row => holds part row || holdAny rest row
end

/-- The condition that limits a query to channels. -/
def permission : List Id → Filter
  | [channel] => .equal "channel_id" (.text channel)
  | channels => .among "channel_id" (channels.map .text)

/-- `withViewer`: the filter of the caller next to the permission. -/
def withViewer (channels : List Id) : Option Filter → Filter
  | none => permission channels
  | some filter => .every [permission channels, filter]

/-- What waits in the queue of writes for a namespace, as `waitingIn` tells it. `rows` are the ids that the waiting records
have in the index. Everything else about them is read when the answer is put together. -/
structure Waiting where
  ids : List Id := []
  rows : List Id := []
  without : List Filter := []

/-- The filter that goes to Reef. Rankings that load all matches are sent without the condition on waiting rows. -/
def sent (waiting : Waiting) (loadsAll : Bool) (permitted : Filter) : Filter :=
  if waiting.without.isEmpty || loadsAll then permitted else .every (permitted :: waiting.without)

structure Found where
  id : Id
  score : String
  deriving DecidableEq, Repr

structure Group where
  fields : List (String × Value)
  count : Int
  deriving DecidableEq, Repr

/-- The answer of the index to one query. Nothing is assumed about it. -/
structure Reply where
  rows : Option (List Found) := none
  groups : Option (List Group) := none
  total : Option Int := none

structure Hit where
  row : Row
  score : String
  deriving DecidableEq, Repr

structure Result where
  rows : Option (List Hit) := none
  groups : Option (List Group) := none

/-- Passages of a document have the id of the document before the first hyphen. -/
def keyOf (scope : Scope) (id : Id) : Id :=
  if scope = .documents then ((id.splitOn "-").head?).getD "" else id

def factOf (app : App) (scope : Scope) (id : Id) : Option Fact :=
  (app.facts scope).find? fun fact => fact.id = keyOf scope id

/-- The fact about a row if the viewer may read its channel now. The second check of a row is this lookup. -/
def visibleFact (app : App) (viewer : Viewer) (scope : Scope) (id : Id) : Option Fact :=
  (factOf app scope id).filter fun fact => (readableNow app viewer).contains fact.channel

def checkRow (app : App) (viewer : Viewer) (scope : Scope) (found : Found) : Option Hit :=
  (visibleFact app viewer scope found.id).map fun fact => ⟨fact.row found.id, found.score⟩

def groupChannel (group : Group) : Value := (group.fields.lookup "channel_id").getD .null

def groupPasses (readable : List Id) (group : Group) : Bool :=
  match groupChannel group with
  | .text channel => readable.contains channel
  | _ => false

/-- `readableOnly`: the second check of one answer. A total without groups never goes further. -/
def check (app : App) (viewer : Viewer) (scope : Scope) (reply : Reply) : Result :=
  { rows := reply.rows.map (·.filterMap (checkRow app viewer scope))
    groups := reply.groups.map (·.filter (groupPasses (readableNow app viewer))) }

/-- Whether the caller is told that Reef counted something hidden. -/
def saysHidden (app : App) (viewer : Viewer) (replies : List Reply) : Bool :=
  replies.any fun reply =>
    (reply.groups.getD []).any fun group => !groupPasses (readableNow app viewer) group

def waits (waiting : Waiting) (scope : Scope) (id : Id) : Bool :=
  waiting.ids.contains id || waiting.ids.contains (keyOf scope id)

def keysOf (fields : List String) (row : Row) : List Value := fields.map row.get

/-- The rows of each combination of values, counted, in the order in which they first occur. -/
def countBy (fields : List String) : List Row → List Group
  | [] => []
  | row :: rest =>
    ⟨fields.zip (keysOf fields row), 1 + (rest.filter fun r => keysOf fields r = keysOf fields row).length⟩
      :: countBy fields (rest.filter fun r => !(keysOf fields r = keysOf fields row))
termination_by rows => rows.length
decreasing_by exact Nat.lt_succ_of_le (length_filter_le _ _)

def totalOf (groups : List Group) : Int := groups.foldr (fun group sum => group.count + sum) 0

/-- How a query orders its rows. The order by a score is not modelled, only which rows can be in it. -/
inductive Rank
  | fields (keys : List (String × Bool))
  | score
  | groups (fields : List String)

/-- Whether a row comes strictly before another. A key is a field and whether it rises. -/
def before : List (String × Bool) → Row → Row → Bool
  | [], _, _ => false
  | (field, rises) :: rest, a, b =>
    let less := isBelow (a.get field) (b.get field)
    let more := isBelow (b.get field) (a.get field)
    if less || more then (if rises then less else more) else before rest a b

def place (keys : List (String × Bool)) (hit : Hit) : List Hit → List Hit
  | [] => [hit]
  | other :: rest => if before keys hit.row other.row then hit :: other :: rest else other :: place keys hit rest

/-- A stable sort. -/
def sorted (keys : List (String × Bool)) (hits : List Hit) : List Hit :=
  hits.foldl (fun done hit => place keys hit done) []

def permittedNow (app : App) (viewer : Viewer) (permitted : Filter) : Filter :=
  .every [permitted, .among "channel_id" ((readableNow app viewer).map .text)]

/-- `currentRows`: the waiting rows as the app has them when the answer is put together. -/
def currentRows (app : App) (scope : Scope) (waiting : Waiting) : List Row :=
  waiting.rows.filterMap fun id => (factOf app scope id).map (·.row id)

/-- The waiting rows that the app adds itself. -/
def ownRows (app : App) (viewer : Viewer) (scope : Scope) (waiting : Waiting) (permitted : Filter) : List Row :=
  (currentRows app scope waiting).filter (holds (permittedNow app viewer permitted))

def keptRows (waiting : Waiting) (scope : Scope) (hits : List Hit) : List Hit :=
  hits.filter fun hit => !waits waiting scope hit.row.id

/-- `completed` for orders by attributes and for counts. -/
def complete (app : App) (viewer : Viewer) (scope : Scope) (waiting : Waiting) (permitted : Filter)
    (rank : Rank) (limit : Nat) (result : Result) : Result :=
  let own := ownRows app viewer scope waiting permitted
  match rank with
  | .groups fields => { result with groups := some (result.groups.getD [] ++ countBy fields own) }
  | .fields keys =>
    let kept := keptRows waiting scope (result.rows.getD [])
    let merged := if own.isEmpty then kept else sorted keys (kept ++ own.map (⟨·, "0"⟩))
    { result with rows := some (merged.take limit) }
  | .score => { result with rows := some (keptRows waiting scope (result.rows.getD [])) }

/-- What `scopedQuery` gives its caller for one query and an arbitrary answer of the index. -/
def answer (app : App) (viewer : Viewer) (scope : Scope) (waiting : Waiting) (permitted : Filter)
    (rank : Rank) (limit : Nat) (reply : Reply) : Result :=
  let checked := check app viewer scope reply
  if waiting.ids.isEmpty then checked else complete app viewer scope waiting permitted rank limit checked

/-- `scopedFusion` after Reef has fused the lists. -/
def fusion (app : App) (viewer : Viewer) (scope : Scope) (waiting : Waiting) (reply : Reply) : List Hit :=
  keptRows waiting scope ((check app viewer scope reply).rows.getD [])

/-- The words that spelling suggestions are taken from: texts of the app for the rows that passed. -/
def suggestionTexts (app : App) (scope : Scope) (result : Result) : List String :=
  (result.rows.getD []).filterMap fun hit => (factOf app scope hit.row.id).map (·.body)

/-- A sentence that Reef marks, with its place in the text. -/
structure Mark where
  start : Nat
  stop : Nat
  sentence : String
  deriving Repr

def markFits (text : String) (mark : Mark) : Bool :=
  mark.start ≤ mark.stop && mark.stop ≤ text.length
    && ((text.toList.drop mark.start).take (mark.stop - mark.start) == mark.sentence.toList)

/-- `scopedHighlights`: the text of the app for each marked row that may be read and has the marked sentences. -/
def highlighted (app : App) (viewer : Viewer) (scope : Scope) (marked : List (Id × List Mark)) : List (Id × String) :=
  marked.filterMap fun (id, marks) =>
    (visibleFact app viewer scope id).bind fun fact =>
      if marks.all (markFits fact.body) then some (id, fact.body) else none

/-- `scopedVectors`: which of the vectors of the index go further. -/
def vectors (app : App) (viewer : Viewer) (scope : Scope) (found : List (Id × α)) : List α :=
  found.filterMap fun (id, vector) => (visibleFact app viewer scope id).map fun _ => vector

theorem searched_mayRead {app : App} {person channel : Id} (h : channel ∈ searched app person) :
    MayRead app person channel := by
  simp only [searched, List.mem_map, List.mem_filter] at h
  obtain ⟨c, ⟨hc, hr⟩, rfl⟩ := h
  refine ⟨c, hc, rfl, ?_⟩
  simp only [Bool.and_eq_true, Bool.or_eq_true, decide_eq_true_eq, contains_iff] at hr
  exact hr.1

/-- The list is exactly what the rule says, without archived channels. -/
theorem searched_exact {app : App} {person channel : Id} :
    channel ∈ searched app person ↔ ∃ c ∈ app.channels, c.id = channel ∧ c.archived = false
      ∧ (c.kind = .everybody ∨ (channel, person) ∈ app.members) := by
  simp only [searched, List.mem_map, List.mem_filter]
  constructor
  · rintro ⟨c, ⟨hc, hr⟩, rfl⟩
    simp only [Bool.and_eq_true, Bool.or_eq_true, decide_eq_true_eq, contains_iff] at hr
    exact ⟨c, hc, rfl, by simpa using hr.2, hr.1⟩
  · rintro ⟨c, hc, rfl, ha, hr⟩
    refine ⟨c, ⟨hc, ?_⟩, rfl⟩
    simpa only [ha, Bool.not_false, Bool.and_true, Bool.or_eq_true, decide_eq_true_eq, contains_iff] using hr

theorem readableNow_mem {app : App} {viewer : Viewer} {channel : Id} (h : channel ∈ readableNow app viewer) :
    channel ∈ viewer.channels ∧ MayRead app viewer.person channel := by
  simp only [readableNow, List.mem_filter] at h
  exact ⟨h.1, searched_mayRead (contains_iff.1 h.2)⟩

theorem sameValue_text (own : Value) (text : String) : sameValue own (.text text) = true ↔ own = .text text := by
  simp [sameValue]

/-- The permission passes exactly the rows whose channel is in the list, also for one channel and for none. -/
theorem permission_exact (channels : List Id) (row : Row) :
    holds (permission channels) row = true ↔ ∃ c ∈ channels, row.get "channel_id" = .text c := by
  unfold permission
  split
  · simp [holds, sameValue_text]
  · simp only [holds, List.any_eq_true, List.mem_map]
    constructor
    · rintro ⟨_, ⟨c, hc, rfl⟩, h⟩
      exact ⟨c, hc, (sameValue_text _ _).1 h⟩
    · rintro ⟨c, hc, h⟩
      exact ⟨.text c, ⟨c, hc, rfl⟩, (sameValue_text _ _).2 h⟩

/-- The filter of a caller is an intersection with the permission, whatever the caller asks for. -/
theorem withViewer_intersects (channels : List Id) (filter : Filter) (row : Row) :
    holds (withViewer channels (some filter)) row = (holds (permission channels) row && holds filter row) := by
  simp [withViewer, holds, holdEvery]

/-- No filter of a caller widens the result: what it lets through, the permission alone lets through. -/
theorem caller_never_widens (channels : List Id) (filter : Option Filter) (row : Row)
    (h : holds (withViewer channels filter) row = true) : holds (permission channels) row = true := by
  cases filter with
  | none => exact h
  | some f => rw [withViewer_intersects] at h; simp at h; exact h.1

theorem sent_narrows (waiting : Waiting) (loadsAll : Bool) (permitted : Filter) (row : Row)
    (h : holds (sent waiting loadsAll permitted) row = true) : holds permitted row = true := by
  unfold sent at h
  split at h
  · exact h
  · simp [holds, holdEvery] at h; exact h.1

/-- An index that keeps to the filter reads only channels that the person may read, for every caller filter and queue. -/
theorem sent_filter_reads_only_readable (app : App) (person : Id) (chosen : List Id) (filter : Option Filter)
    (waiting : Waiting) (loadsAll : Bool) (row : Row)
    (h : holds (sent waiting loadsAll (withViewer (within (viewerFor app person) chosen).channels filter)) row = true) :
    ∃ channel, row.get "channel_id" = .text channel ∧ MayRead app person channel := by
  obtain ⟨c, hc, hrow⟩ := (permission_exact _ _).1 (caller_never_widens _ _ _ (sent_narrows _ _ _ _ h))
  refine ⟨c, hrow, searched_mayRead ?_⟩
  unfold within at hc
  split at hc
  · exact hc
  · exact (List.mem_filter.1 hc).1

/-- Choosing channels never adds one. -/
theorem within_only_narrows (viewer : Viewer) (chosen : List Id) :
    (within viewer chosen).person = viewer.person
      ∧ ∀ channel ∈ (within viewer chosen).channels, channel ∈ viewer.channels := by
  unfold within
  split
  · exact ⟨rfl, fun _ h => h⟩
  · exact ⟨rfl, fun _ h => (List.mem_filter.1 h).1⟩

/-- A row of the answer is about a record of the app in a channel that this viewer asked for and may read now. -/
def Readable (app : App) (viewer : Viewer) (scope : Scope) (row : Row) : Prop :=
  ∃ fact ∈ app.facts scope, fact.id = keyOf scope row.id ∧ row.get "channel_id" = .text fact.channel
    ∧ fact.channel ∈ viewer.channels ∧ MayRead app viewer.person fact.channel

theorem visibleFact_some {app : App} {viewer : Viewer} {scope : Scope} {id : Id} {fact : Fact}
    (h : visibleFact app viewer scope id = some fact) :
    factOf app scope id = some fact ∧ fact ∈ app.facts scope ∧ fact.id = keyOf scope id
      ∧ fact.channel ∈ readableNow app viewer := by
  unfold visibleFact Option.filter at h
  split at h
  · rename_i found hf
    split at h
    · rename_i hc
      cases h
      refine ⟨hf, (find_some hf).1, ?_, contains_iff.1 hc⟩
      simpa using (find_some hf).2
    · cases h
  · cases h

theorem fact_row_channel (fact : Fact) (id : Id) : (fact.row id).get "channel_id" = .text fact.channel := by
  have : ("channel_id" = "id") = False := by decide
  simp [Fact.row, Row.get, List.lookup, this]

theorem checkRow_readable {app : App} {viewer : Viewer} {scope : Scope} {found : Found} {hit : Hit}
    (h : checkRow app viewer scope found = some hit) : Readable app viewer scope hit.row := by
  simp only [checkRow, Option.map_eq_some'] at h
  obtain ⟨fact, hf, rfl⟩ := h
  obtain ⟨_, hm, hid, hc⟩ := visibleFact_some hf
  exact ⟨fact, hm, hid, fact_row_channel _ _, readableNow_mem hc⟩

theorem check_rows_readable {app : App} {viewer : Viewer} {scope : Scope} {reply : Reply} {hit : Hit}
    (h : hit ∈ (check app viewer scope reply).rows.getD []) : Readable app viewer scope hit.row := by
  cases hr : reply.rows with
  | none => simp [check, hr] at h
  | some rows =>
    simp only [check, hr, Option.map_some', Option.getD_some, mem_filterMap] at h
    obtain ⟨_, _, hc⟩ := h
    exact checkRow_readable hc

theorem mem_place {keys : List (String × Bool)} {hit x : Hit} {hits : List Hit} :
    x ∈ place keys hit hits ↔ x = hit ∨ x ∈ hits := by
  induction hits with
  | nil => simp [place]
  | cons other rest ih =>
    unfold place
    split
    · simp
    · simp only [List.mem_cons, ih]
      constructor
      · rintro (h | h | h)
        · exact .inr (.inl h)
        · exact .inl h
        · exact .inr (.inr h)
      · rintro (h | h | h)
        · exact .inr (.inl h)
        · exact .inl h
        · exact .inr (.inr h)

theorem mem_sorted {keys : List (String × Bool)} {x : Hit} {hits : List Hit} : x ∈ sorted keys hits ↔ x ∈ hits := by
  have general : ∀ (hits done : List Hit),
      x ∈ hits.foldl (fun done hit => place keys hit done) done ↔ x ∈ hits ∨ x ∈ done := by
    intro hits
    induction hits with
    | nil => simp
    | cons hit rest ih =>
      intro done
      simp only [List.foldl_cons, ih, mem_place, List.mem_cons]
      constructor
      · rintro (h | h | h)
        · exact .inl (.inr h)
        · exact .inl (.inl h)
        · exact .inr h
      · rintro ((h | h) | h)
        · exact .inr (.inl h)
        · exact .inl h
        · exact .inr (.inr h)
  simp [sorted, general]

theorem mem_of_mem_take {x : α} : ∀ {n : Nat} {l : List α}, x ∈ l.take n → x ∈ l
  | 0, _, h => by simp at h
  | _ + 1, [], h => by simp at h
  | n + 1, a :: l, h => by
    simp only [List.take, List.mem_cons] at h
    exact h.elim (fun e => by simp [e]) fun m => List.mem_cons_of_mem _ (mem_of_mem_take m)

theorem own_channel {app : App} {viewer : Viewer} {scope : Scope} {waiting : Waiting} {permitted : Filter} {row : Row}
    (h : row ∈ ownRows app viewer scope waiting permitted) :
    row ∈ currentRows app scope waiting ∧ ∃ c ∈ readableNow app viewer, row.get "channel_id" = .text c := by
  simp only [ownRows, List.mem_filter, permittedNow, holds, holdEvery, Bool.and_true, Bool.and_eq_true,
    List.any_eq_true, List.mem_map] at h
  obtain ⟨hm, _, _, ⟨c, hc, rfl⟩, hs⟩ := h
  exact ⟨hm, c, hc, (sameValue_text _ _).1 hs⟩

/-- A waiting row is readable under the channel that the app has for it when the answer is put together, also if it moved
while the request ran. -/
theorem own_readable {app : App} {viewer : Viewer} {scope : Scope} {waiting : Waiting} {permitted : Filter} {row : Row}
    (h : row ∈ ownRows app viewer scope waiting permitted) : Readable app viewer scope row := by
  obtain ⟨hm, c, hc, hrow⟩ := own_channel h
  simp only [currentRows, mem_filterMap, Option.map_eq_some'] at hm
  obtain ⟨id, _, fact, hf, rfl⟩ := hm
  have hch := fact_row_channel fact id
  have : c = fact.channel := by rw [hrow] at hch; exact Value.text.inj hch
  subst this
  exact ⟨fact, (find_some hf).1, by simpa using (find_some hf).2, hch, readableNow_mem hc⟩

/-- **Every row is readable.** Whatever the index answers, also if it ignores the filter or invents rows, each row that
`scopedQuery` returns is a record of the app in a channel that this person may read at that moment. -/
theorem every_row_is_readable (app : App) (viewer : Viewer) (scope : Scope) (waiting : Waiting) (permitted : Filter)
    (rank : Rank) (limit : Nat) (reply : Reply) :
    ∀ hit ∈ (answer app viewer scope waiting permitted rank limit reply).rows.getD [],
      Readable app viewer scope hit.row := by
  intro hit h
  unfold answer at h
  simp only at h
  split at h
  · exact check_rows_readable h
  · cases rank with
    | groups fields => exact check_rows_readable h
    | score =>
      simp only [complete, Option.getD_some, keptRows, List.mem_filter] at h
      exact check_rows_readable h.1
    | fields keys =>
      simp only [complete, Option.getD_some] at h
      have h := mem_of_mem_take h
      split at h
      · exact check_rows_readable (List.mem_filter.1 h).1
      · rw [mem_sorted, mem_append] at h
        rcases h with h | h
        · exact check_rows_readable (List.mem_filter.1 h).1
        · simp only [List.mem_map] at h
          obtain ⟨row, hr, rfl⟩ := h
          exact own_readable hr

/-- For an order by a score the model does not say which waiting rows are taken. Any choice is readable. -/
theorem scored_rows_are_readable (app : App) (viewer : Viewer) (scope : Scope) (waiting : Waiting) (permitted : Filter)
    (reply : Reply) (rows : List Row)
    (chosen : ∀ row ∈ rows, row ∈ ownRows app viewer scope waiting permitted
      ∨ ∃ hit ∈ keptRows waiting scope ((check app viewer scope reply).rows.getD []), hit.row = row) :
    ∀ row ∈ rows, Readable app viewer scope row := by
  intro row h
  rcases chosen row h with h | ⟨hit, hm, rfl⟩
  · exact own_readable h
  · exact check_rows_readable (List.mem_filter.1 hm).1

theorem groupPasses_text {readable : List Id} {group : Group} (h : groupPasses readable group = true) :
    ∃ c ∈ readable, groupChannel group = .text c := by
  unfold groupPasses at h
  split at h
  · rename_i c hc
    exact ⟨c, contains_iff.1 h, hc⟩
  · cases h

theorem zip_lookup (fields : List String) (row : Row) (field : String) (h : field ∈ fields) :
    (fields.zip (keysOf fields row)).lookup field = some (row.get field) := by
  induction fields with
  | nil => cases h
  | cons f rest ih =>
    simp only [keysOf, List.map_cons, List.zip_cons_cons, List.lookup]
    by_cases hf : field = f
    · subst hf; simp
    · have : (field == f) = false := by simpa using hf
      simp only [this]
      exact ih ((List.mem_cons.1 h).resolve_left hf)

theorem countBy_of_row (fields : List String) (rows : List Row) :
    ∀ group ∈ countBy fields rows, ∃ row ∈ rows, group.fields = fields.zip (keysOf fields row) := by
  match rows with
  | [] => intro group h; unfold countBy at h; cases h
  | row :: rest =>
    intro group h
    unfold countBy at h
    rcases List.mem_cons.1 h with rfl | h
    · exact ⟨row, List.mem_cons_self _ _, rfl⟩
    · obtain ⟨r, hr, he⟩ := countBy_of_row fields _ group h
      exact ⟨r, List.mem_cons_of_mem _ (List.mem_filter.1 hr).1, he⟩
termination_by rows.length
decreasing_by exact Nat.lt_succ_of_le (length_filter_le _ _)

/-- **Every count and facet is of a readable channel.** Each group that goes further names a channel that this person
may read now, whatever the index counted. The groups that the app adds itself need the channel among the fields. -/
theorem every_group_is_readable (app : App) (viewer : Viewer) (scope : Scope) (waiting : Waiting) (permitted : Filter)
    (rank : Rank) (limit : Nat) (reply : Reply)
    (asked : ∀ fields, rank = .groups fields → "channel_id" ∈ fields) :
    ∀ group ∈ (answer app viewer scope waiting permitted rank limit reply).groups.getD [],
      ∃ channel, groupChannel group = .text channel ∧ channel ∈ viewer.channels
        ∧ MayRead app viewer.person channel := by
  have checked : ∀ group ∈ (check app viewer scope reply).groups.getD [], ∃ channel,
      groupChannel group = .text channel ∧ channel ∈ viewer.channels ∧ MayRead app viewer.person channel := by
    intro group h
    cases hg : reply.groups with
    | none => simp [check, hg] at h
    | some groups =>
      simp only [check, hg, Option.map_some', Option.getD_some, List.mem_filter] at h
      obtain ⟨c, hc, he⟩ := groupPasses_text h.2
      exact ⟨c, he, readableNow_mem hc⟩
  intro group h
  unfold answer at h
  simp only at h
  split at h
  · exact checked group h
  · cases rank with
    | score => exact checked group h
    | fields keys => exact checked group h
    | groups fields =>
      simp only [complete, Option.getD_some, mem_append] at h
      rcases h with h | h
      · exact checked group h
      · obtain ⟨row, hr, he⟩ := countBy_of_row _ _ group h
        obtain ⟨_, c, hc, hrow⟩ := own_channel hr
        refine ⟨c, ?_, readableNow_mem hc⟩
        simp [groupChannel, he, zip_lookup _ _ _ (asked fields rfl), hrow]

/-- A group that does not name its channel is dropped. -/
theorem group_without_channel_is_dropped (app : App) (viewer : Viewer) (group : Group)
    (h : group.fields.lookup "channel_id" = none) : groupPasses (readableNow app viewer) group = false := by
  simp [groupPasses, groupChannel, h]

/-- A total that names no channel changes nothing in the answer. -/
theorem total_is_never_used (app : App) (viewer : Viewer) (scope : Scope) (waiting : Waiting) (permitted : Filter)
    (rank : Rank) (limit : Nat) (reply : Reply) (total : Option Int) :
    answer app viewer scope waiting permitted rank limit { reply with total }
      = answer app viewer scope waiting permitted rank limit reply := rfl

/-- The caller is told exactly when the index counted a group that this person may not see. -/
theorem told_iff_something_hidden (app : App) (viewer : Viewer) (scope : Scope) (replies : List Reply) :
    saysHidden app viewer replies = true ↔ ∃ reply ∈ replies,
      ((check app viewer scope reply).groups.getD []).length < (reply.groups.getD []).length := by
  have shorter : ∀ (p : Group → Bool) (groups : List Group),
      (groups.any fun g => !p g) = true ↔ (groups.filter p).length < groups.length := by
    intro p groups
    induction groups with
    | nil => simp
    | cons g rest ih =>
      have bound := length_filter_le p rest
      cases hp : p g
      · simp [List.filter, hp]; omega
      · simp only [List.any_cons, hp, Bool.not_true, Bool.false_or, ih, List.filter, List.length_cons]; omega
  unfold saysHidden
  rw [List.any_eq_true]
  constructor
  · rintro ⟨reply, hr, h⟩
    refine ⟨reply, hr, ?_⟩
    cases hg : reply.groups with
    | none => simp [hg] at h
    | some groups => rw [hg] at h; simpa [check, hg] using (shorter _ _).1 h
  · rintro ⟨reply, hr, h⟩
    refine ⟨reply, hr, ?_⟩
    cases hg : reply.groups with
    | none => simp [check, hg] at h
    | some groups => simp only [check, hg, Option.map_some', Option.getD_some] at h; exact (shorter _ _).2 h

/-- Fused rankings pass the same check. -/
theorem fused_rows_are_readable (app : App) (viewer : Viewer) (scope : Scope) (waiting : Waiting) (reply : Reply) :
    ∀ hit ∈ fusion app viewer scope waiting reply, Readable app viewer scope hit.row :=
  fun _ h => check_rows_readable (List.mem_filter.1 h).1

/-- A spelling suggestion is made of texts that this person may read. -/
theorem suggestions_come_from_readable_texts (app : App) (viewer : Viewer) (scope : Scope) (waiting : Waiting)
    (permitted : Filter) (rank : Rank) (limit : Nat) (reply : Reply)
    (unique : ∀ a ∈ app.facts scope, ∀ b ∈ app.facts scope, a.id = b.id → a = b) :
    ∀ text ∈ suggestionTexts app scope (answer app viewer scope waiting permitted rank limit reply),
      ∃ fact ∈ app.facts scope, fact.body = text ∧ MayRead app viewer.person fact.channel := by
  intro text h
  simp only [suggestionTexts, mem_filterMap, Option.map_eq_some'] at h
  obtain ⟨hit, hm, fact, hf, rfl⟩ := h
  obtain ⟨own, ho, hid, _, _, hr⟩ := every_row_is_readable app viewer scope waiting permitted rank limit reply hit hm
  have hmem := (find_some hf).1
  have hkey : fact.id = keyOf scope hit.row.id := by simpa using (find_some hf).2
  have : fact = own := unique _ hmem _ ho (hkey.trans hid.symm)
  subst this
  exact ⟨fact, ho, rfl, hr⟩

/-- A marked text is the text of the app for a row that may be read, and has every marked sentence at its place. -/
theorem highlights_show_readable_texts (app : App) (viewer : Viewer) (scope : Scope) (marked : List (Id × List Mark)) :
    ∀ shown ∈ highlighted app viewer scope marked, ∃ fact ∈ app.facts scope,
      fact.id = keyOf scope shown.1 ∧ shown.2 = fact.body ∧ MayRead app viewer.person fact.channel := by
  intro shown h
  simp only [highlighted, mem_filterMap, Option.bind_eq_some] at h
  obtain ⟨⟨id, marks⟩, _, fact, hf, he⟩ := h
  split at he
  · cases he
    obtain ⟨_, hm, hid, hc⟩ := visibleFact_some hf
    exact ⟨fact, hm, hid, rfl, (readableNow_mem hc).2⟩
  · cases he

/-- A vector goes further only under the id of a row that may be read. -/
theorem vectors_are_of_readable_rows (app : App) (viewer : Viewer) (scope : Scope) (found : List (Id × α)) :
    ∀ vector ∈ vectors app viewer scope found, ∃ id, (id, vector) ∈ found ∧ ∃ fact ∈ app.facts scope,
      fact.id = keyOf scope id ∧ MayRead app viewer.person fact.channel := by
  intro vector h
  simp only [vectors, mem_filterMap, Option.map_eq_some'] at h
  obtain ⟨⟨id, v⟩, hm, fact, hf, rfl⟩ := h
  obtain ⟨_, hfm, hid, hc⟩ := visibleFact_some hf
  exact ⟨id, hm, fact, hfm, hid, (readableNow_mem hc).2⟩

/-- Being an administrator changes nothing in what `scopedQuery` answers. -/
theorem administrators_get_the_same_answer (app : App) (administrators : List Id) (viewer : Viewer) (scope : Scope)
    (waiting : Waiting) (permitted : Filter) (rank : Rank) (limit : Nat) (reply : Reply) :
    viewerFor { app with administrators } viewer.person = viewerFor app viewer.person
      ∧ answer { app with administrators } viewer scope waiting permitted rank limit reply
        = answer app viewer scope waiting permitted rank limit reply := by
  cases app
  exact ⟨rfl, rfl⟩

/-- Somebody who is not a member, administrator or not, gets no row of a private channel or direct message, also if
they were a member when the search began. -/
theorem no_private_rows_without_membership (app : App) (viewer : Viewer) (scope : Scope) (waiting : Waiting)
    (permitted : Filter) (rank : Rank) (limit : Nat) (reply : Reply) (channel : Id)
    (closed : ∀ c ∈ app.channels, c.id = channel → c.kind ≠ .everybody) (outside : (channel, viewer.person) ∉ app.members) :
    ∀ hit ∈ (answer app viewer scope waiting permitted rank limit reply).rows.getD [],
      hit.row.get "channel_id" ≠ .text channel := by
  intro hit h he
  obtain ⟨fact, _, _, hc, _, c, hm, hid, hk⟩ :=
    every_row_is_readable app viewer scope waiting permitted rank limit reply hit h
  have : fact.channel = channel := by rw [hc] at he; exact Value.text.inj he
  rw [this] at hid hk
  exact hk.elim (closed c hm hid) outside

/-- The waiting rows of the answer are those of the records that the viewer may read. -/
theorem ownRows_visible (app : App) (viewer : Viewer) (scope : Scope) (waiting : Waiting) (permitted : Filter) :
    ownRows app viewer scope waiting permitted
      = (waiting.rows.filterMap fun id => (visibleFact app viewer scope id).map (·.row id)).filter
          (holds (permittedNow app viewer permitted)) := by
  unfold ownRows currentRows
  induction waiting.rows with
  | nil => rfl
  | cons id rest ih =>
    cases hf : factOf app scope id with
    | none => simpa [List.filterMap, visibleFact, Option.filter, hf] using ih
    | some fact =>
      by_cases hc : (readableNow app viewer).contains fact.channel = true
      · have hv : visibleFact app viewer scope id = some fact := by simp only [visibleFact, hf, Option.filter, hc, if_true]
        simp only [List.filterMap, hf, hv, Option.map_some', List.filter, ih]
      · have hv : visibleFact app viewer scope id = none := by simp only [visibleFact, hf, Option.filter, hc]; rfl
        have hidden : holds (permittedNow app viewer permitted) (fact.row id) = false := by
          rw [Bool.eq_false_iff]
          intro h
          simp only [permittedNow, holds, holdEvery, Bool.and_true, Bool.and_eq_true, List.any_eq_true, List.mem_map] at h
          obtain ⟨_, _, ⟨c, hm, rfl⟩, hs⟩ := h
          have he := (sameValue_text _ _).1 hs
          rw [fact_row_channel] at he
          exact hc (contains_iff.2 (Value.text.inj he ▸ hm))
        simp only [List.filterMap, hf, hv, Option.map_some', Option.map_none', List.filter, hidden, ih]

/-- The answer depends on the app's records only through those that the viewer may read. Two databases that differ in
hidden records give the same answer to every reply of the index. -/
theorem hidden_records_leave_no_trace (app other : App) (viewer : Viewer) (scope : Scope) (waiting : Waiting)
    (permitted : Filter) (rank : Rank) (limit : Nat) (reply : Reply)
    (channels : readableNow other viewer = readableNow app viewer)
    (visible : ∀ id, visibleFact other viewer scope id = visibleFact app viewer scope id) :
    answer other viewer scope waiting permitted rank limit reply
      = answer app viewer scope waiting permitted rank limit reply := by
  have checked : check other viewer scope reply = check app viewer scope reply := by
    have : checkRow other viewer scope = checkRow app viewer scope := by
      funext found; simp [checkRow, visible]
    simp [check, this, channels]
  have own : ownRows other viewer scope waiting permitted = ownRows app viewer scope waiting permitted := by
    simp [ownRows_visible, permittedNow, channels, visible]
  unfold answer complete
  simp only [checked, own]

/-- An index that keeps to the filter. The scores and the cut-off are left out. -/
def honest (index : List Row) (rank : Rank) (filter : Filter) : Reply :=
  let met := index.filter (holds filter)
  match rank with
  | .groups fields => { groups := some (countBy fields met) }
  | _ => { rows := some (met.map fun row => ⟨row.id, "0"⟩) }

def inChannels (channels : List Id) (row : Row) : Bool := holds (permission channels) row

/-- With an index that keeps to the filter, rows of hidden channels change no row, count or facet: the reply is the one
of an index that never had them. -/
theorem hidden_index_rows_leave_no_trace (index : List Row) (channels : List Id) (filter : Option Filter)
    (waiting : Waiting) (loadsAll : Bool) (rank : Rank) :
    honest index rank (sent waiting loadsAll (withViewer channels filter))
      = honest (index.filter (inChannels channels)) rank (sent waiting loadsAll (withViewer channels filter)) := by
  have same : (index.filter (inChannels channels)).filter (holds (sent waiting loadsAll (withViewer channels filter)))
      = index.filter (holds (sent waiting loadsAll (withViewer channels filter))) := by
    exact filter_filter _ _ _ fun row h => caller_never_widens _ _ _ (sent_narrows _ _ _ _ h)
  unfold honest
  simp only [same]

theorem split_lengths (p : Row → Bool) (rows : List Row) :
    (rows.filter p).length + (rows.filter fun r => !p r).length = rows.length := by
  induction rows with
  | nil => rfl
  | cons r rest ih => cases h : p r <;> simp [List.filter, h] <;> omega

theorem countBy_total (fields : List String) (rows : List Row) : totalOf (countBy fields rows) = rows.length := by
  match rows with
  | [] => unfold countBy; rfl
  | row :: rest =>
    have ih := countBy_total fields (rest.filter fun r => !(keysOf fields r = keysOf fields row))
    have parts := split_lengths (fun r => decide (keysOf fields r = keysOf fields row)) rest
    unfold countBy
    simp only [totalOf, List.foldr_cons, List.length_cons] at ih ⊢
    rw [ih]
    omega
termination_by rows.length
decreasing_by exact Nat.lt_succ_of_le (length_filter_le _ _)

/-- **A total counts readable rows only.** With an index that keeps to the filter, the groups of any facet add up to the
number of rows that the person may read and that meet the filter of the caller. -/
theorem counts_add_up_to_readable_rows (index : List Row) (channels : List Id) (filter : Filter) (fields : List String) :
    totalOf ((honest index (.groups fields) (withViewer channels (some filter))).groups.getD [])
      = (index.filter fun row => inChannels channels row && holds filter row).length := by
  simp only [honest, Option.getD_some, countBy_total]
  congr 3
  funext row
  exact withViewer_intersects channels filter row

/-- Nothing readable is lost: if the index keeps to the filter, a readable row that meets the filter of the caller
passes the second check. -/
theorem readable_rows_are_found (app : App) (viewer : Viewer) (scope : Scope) (index : List Row) (filter : Option Filter)
    (row : Row) (fact : Fact) (indexed : row ∈ index) (known : factOf app scope row.id = some fact)
    (agrees : row.get "channel_id" = .text fact.channel) (reads : fact.channel ∈ readableNow app viewer)
    (wanted : ∀ f, filter = some f → holds f row = true) (rank : Rank) (ranked : ∀ fields, rank ≠ .groups fields) :
    ∃ hit ∈ (check app viewer scope (honest index rank (withViewer viewer.channels filter))).rows.getD [],
      hit.row = fact.row row.id := by
  have hp : holds (withViewer viewer.channels filter) row = true := by
    have base := (permission_exact viewer.channels row).2 ⟨_, (readableNow_mem reads).1, agrees⟩
    cases filter with
    | none => exact base
    | some f => rw [withViewer_intersects, base, wanted f rfl]; rfl
  have visible : visibleFact app viewer scope row.id = some fact := by
    simp only [visibleFact, known, Option.filter, contains_iff.2 reads, if_true]
  have listed : (honest index rank (withViewer viewer.channels filter)).rows
      = some ((index.filter (holds (withViewer viewer.channels filter))).map fun row => ⟨row.id, "0"⟩) := by
    cases rank with
    | groups fields => exact absurd rfl (ranked fields)
    | _ => rfl
  refine ⟨⟨fact.row row.id, "0"⟩, ?_, rfl⟩
  simp only [check, listed, Option.map_some', Option.getD_some, mem_filterMap, List.mem_map]
  exact ⟨⟨row.id, "0"⟩, ⟨row, List.mem_filter.2 ⟨indexed, hp⟩, rfl⟩, by simp [checkRow, visible]⟩

abbrev Reader := Except String

def items (j : Json) : Reader (List Json) := return (← j.getArr?).toList

def field (j : Json) (name : String) (read : Json → Reader α) : Reader α := do read (← j.getObjVal? name)

def listOf (read : Json → Reader α) (j : Json) : Reader (List α) := do (← items j).mapM read

def optional (read : Json → Reader α) : Json → Reader (Option α)
  | .null => return none
  | j => return some (← read j)

def pairOf (first : Json → Reader α) (second : Json → Reader β) (j : Json) : Reader (α × β) := do
  match ← items j with
  | [a, b] => return (← first a, ← second b)
  | _ => throw s!"a pair was expected: {j.compress}"

def readValue : Json → Reader Value
  | .null => return .null
  | .bool b => return .bool b
  | .str s => return .text s
  | j => return .num (← j.getInt?)

def writeValue : Value → Json
  | .null => .null
  | .bool b => .bool b
  | .num n => .num (.fromInt n)
  | .text s => .str s

partial def readFilter (j : Json) : Reader Filter := do
  match ← items j with
  | [.str "And", parts] => return .every (← listOf readFilter parts)
  | [.str "Or", parts] => return .any (← listOf readFilter parts)
  | [.str "Not", part] => return .neg (← readFilter part)
  | [.str name, .str "Words", texts] => return .words name (← listOf readValue texts)
  | [.str name, .str "Eq", value] => return .equal name (← readValue value)
  | [.str name, .str "NotEq", value] => return .differs name (← readValue value)
  | [.str name, .str "In", values] => return .among name (← listOf readValue values)
  | [.str name, .str "NotIn", values] => return .outside name (← listOf readValue values)
  | [.str name, .str "Gt", value] => return .order .gt name (← readValue value)
  | [.str name, .str "Gte", value] => return .order .gte name (← readValue value)
  | [.str name, .str "Lt", value] => return .order .lt name (← readValue value)
  | [.str name, .str "Lte", value] => return .order .lte name (← readValue value)
  | _ => throw s!"not a filter of the model: {j.compress}"

def many (values : List Json) : Json := .arr values.toArray

partial def writeFilter : Filter → Json
  | .every parts => many [.str "And", many (parts.map writeFilter)]
  | .any parts => many [.str "Or", many (parts.map writeFilter)]
  | .neg part => many [.str "Not", writeFilter part]
  | .words name texts => many [.str name, .str "Words", many (texts.map writeValue)]
  | .equal name value => many [.str name, .str "Eq", writeValue value]
  | .differs name value => many [.str name, .str "NotEq", writeValue value]
  | .among name values => many [.str name, .str "In", many (values.map writeValue)]
  | .outside name values => many [.str name, .str "NotIn", many (values.map writeValue)]
  | .order order name value =>
    let word := match order with | .gt => "Gt" | .gte => "Gte" | .lt => "Lt" | .lte => "Lte"
    many [.str name, .str word, writeValue value]

def readFields : Json → Reader (List (String × Value)) := listOf (pairOf (·.getStr?) readValue)

def readRow (j : Json) : Reader Row := return ⟨← field j "id" (·.getStr?), ← field j "fields" readFields⟩

def readFact (j : Json) : Reader Fact :=
  return ⟨← field j "id" (·.getStr?), ← field j "channel" (·.getStr?), ← field j "fields" readFields,
    ← field j "body" (·.getStr?)⟩

def readKind : Json → Reader Kind
  | .str "public" => return .everybody
  | .str "private" => return .members
  | .str "dm" => return .direct
  | j => throw s!"not a kind of channel: {j.compress}"

def readScope : Json → Reader Scope
  | .str "messages" => return .messages
  | .str "threads" => return .threads
  | .str "memory" => return .memory
  | .str "documents" => return .documents
  | j => throw s!"not a scope: {j.compress}"

def readGroup (j : Json) : Reader Group := return ⟨← field j "fields" readFields, ← field j "count" (·.getInt?)⟩

def writeGroup (group : Group) : Json :=
  .mkObj [("fields", many (group.fields.map fun (name, value) => many [.str name, writeValue value])),
    ("count", .num (.fromInt group.count))]

def readFound (j : Json) : Reader Found := do
  let (id, score) ← pairOf (·.getStr?) (·.getStr?) j
  return ⟨id, score⟩

def readReply (j : Json) : Reader Reply :=
  return ⟨← field j "rows" (optional (listOf readFound)), ← field j "groups" (optional (listOf readGroup)),
    ← field j "total" (optional (·.getInt?))⟩

def readRank (j : Json) : Reader Rank := do
  match ← items j with
  | [.str "fields", keys] => return .fields (← listOf (pairOf (·.getStr?) (·.getBool?)) keys)
  | [.str "groups", fields] => return .groups (← listOf (·.getStr?) fields)
  | _ => return .score

def readWaiting (j : Json) : Reader Waiting :=
  return ⟨← field j "ids" (listOf (·.getStr?)), ← field j "rows" (listOf (·.getStr?)),
    ← field j "without" (listOf readFilter)⟩

def readViewer (j : Json) : Reader Viewer :=
  return ⟨← field j "person" (·.getStr?), ← field j "channels" (listOf (·.getStr?))⟩

def writeHit (hit : Hit) : Json := many [.str hit.row.id, writeValue (hit.row.get "channel_id"), .str hit.score]

def writeIds (ids : List Id) : Json := many (ids.map .str)

def orNull (write : α → Json) (value : Option α) : Json := (value.map write).getD .null

structure World where
  app : App := {}
  index : List (String × List Row) := []

def readApp (j : Json) : Reader App := do
  let channel (j : Json) : Reader Channel :=
    return ⟨← field j "id" (·.getStr?), ← field j "kind" readKind, ← field j "archived" (·.getBool?)⟩
  let facts ← field j "facts" (listOf (pairOf readScope (listOf readFact)))
  return {
    channels := ← field j "channels" (listOf channel)
    members := ← field j "members" (listOf (pairOf (·.getStr?) (·.getStr?)))
    administrators := ← field j "administrators" (listOf (·.getStr?))
    facts := fun scope => ((facts.find? (·.1 = scope)).map (·.2)).getD [] }

def respondToQuery (world : World) (j : Json) : Reader Json := do
  let { app, index } := world
  let viewer ← field j "viewer" readViewer
  let scope ← field j "scope" readScope
  let waiting ← field j "waiting" readWaiting
  let rows := (index.lookup (← field j "namespace" (·.getStr?))).getD []
  let replies ← field j "replies" (listOf readReply)
  let answers ← (← field j "queries" items).mapM fun q => do
    let permitted := withViewer (← field q "channels" (listOf (·.getStr?))) (← field q "filter" (optional readFilter))
    let filter := sent waiting (← field q "loadsAll" (·.getBool?)) permitted
    let rank ← field q "rank" readRank
    let limit ← field q "limit" (·.getNat?)
    let met := rows.filter (holds filter)
    let counted := match rank with
      | .groups fields => many ((countBy fields met).map writeGroup)
      | _ => .null
    let reply := (← field q "reply" (optional (·.getNat?))).bind (replies[·]?)
    let result := reply.map (answer app viewer scope waiting permitted rank limit)
    return Json.mkObj [("sent", writeFilter filter), ("met", writeIds (met.map (·.id))), ("counted", counted),
      ("rows", orNull (fun hits => many (hits.map writeHit)) (result.bind (·.rows))),
      ("groups", orNull (fun groups => many (groups.map writeGroup)) (result.bind (·.groups))),
      ("own", writeIds ((ownRows app viewer scope waiting permitted).map (·.id)))]
  return .mkObj [("answers", many answers), ("hidden", .bool (saysHidden app viewer replies))]

def respond (world : World) (j : Json) : Reader (World × Json) := do
  match ← field j "op" (·.getStr?) with
  | "app" => return ({ world with app := ← readApp j }, .null)
  | "index" => return ({ world with index := ← field j "index" (listOf (pairOf (·.getStr?) (listOf readRow))) }, .null)
  | "viewer" =>
    let viewer := within (viewerFor world.app (← field j "person" (·.getStr?))) (← field j "chosen" (listOf (·.getStr?)))
    return (world, .mkObj [("channels", writeIds viewer.channels), ("filter", writeFilter (withViewer viewer.channels none))])
  | "now" => return (world, writeIds (readableNow world.app (← field j "viewer" readViewer)))
  | "query" => return (world, ← respondToQuery world j)
  | "fusion" =>
    let hits := fusion world.app (← field j "viewer" readViewer) (← field j "scope" readScope)
      (← field j "waiting" readWaiting) (← field j "reply" readReply)
    return (world, many (hits.map writeHit))
  | "highlights" =>
    let mark (j : Json) : Reader Mark :=
      return ⟨← field j "start" (·.getNat?), ← field j "stop" (·.getNat?), ← field j "sentence" (·.getStr?)⟩
    let marked ← field j "marked" (listOf (pairOf (·.getStr?) (listOf mark)))
    let shown := highlighted world.app (← field j "viewer" readViewer) (← field j "scope" readScope) marked
    return (world, many (shown.map fun (id, text) => many [.str id, .str text]))
  | "vectors" =>
    let found ← field j "found" (listOf (pairOf (·.getStr?) (·.getInt?)))
    let passed := vectors world.app (← field j "viewer" readViewer) (← field j "scope" readScope) found
    return (world, many (passed.map fun n => .num (.fromInt n)))
  | "suggestions" =>
    let hits ← field j "ids" (listOf (·.getStr?))
    let scope ← field j "scope" readScope
    let checked := check world.app (← field j "viewer" readViewer) scope { rows := some (hits.map (⟨·, "0"⟩)) }
    return (world, many ((suggestionTexts world.app scope checked).map .str))
  | "count" =>
    let viewer ← field j "viewer" readViewer
    let filter ← field j "filter" (optional readFilter)
    let rows := (world.app.facts .messages).map fun fact => fact.row fact.id
    let allowed := rows.filter (holds (withViewer (readableNow world.app viewer) filter))
    return (world, many ((countBy [← field j "field" (·.getStr?)] allowed).map writeGroup))
  | other => throw s!"unknown operation {other}"

/-- Answer every line of the standard input with one line. -/
partial def serve (input : IO.FS.Stream) (world : World) : IO Unit := do
  let line ← input.getLine
  unless line.isEmpty do
    match Json.parse line >>= respond world with
    | .error e => throw (IO.userError e)
    | .ok (next, reply) =>
      IO.println reply.compress
      serve input next

end Scope

def main : IO Unit := do Scope.serve (← IO.getStdin) {}
