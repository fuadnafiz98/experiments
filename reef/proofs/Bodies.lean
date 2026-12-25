import Lean

namespace Bodies

/-- Bytes as numbers. Every theorem holds without the bound 256, so none asks for it. -/
abbrev Bytes := List Nat

mutual
/-- A JSON value as Python holds it. A floating-point number is the bit pattern of a double. -/
inductive Json where
  | null
  | bool (b : Bool)
  | int (n : Int)
  | float (bits : Nat)
  | str (s : Bytes)
  | arr (xs : Items)
  | obj (ms : Members)
/-- The elements of an array. -/
inductive Items where
  | nil
  | cons (x : Json) (xs : Items)
/-- The members of an object in their order. A document is one of these. -/
inductive Members where
  | nil
  | cons (k : Bytes) (v : Json) (ms : Members)
end

deriving instance DecidableEq for Json, Items, Members

instance : Inhabited Json := ⟨.null⟩
instance : Inhabited Items := ⟨.nil⟩
instance : Inhabited Members := ⟨.nil⟩

/-- The value stored under a name, as `dict.get`. -/
def Members.get : Members → Bytes → Option Json
  | .nil, _ => none
  | .cons a v ms, k => if a = k then some v else ms.get k

/-- Assignment to a name, as `dict.__setitem__`: a known name keeps its place, a new one goes last. -/
def Members.set : Members → Bytes → Json → Members
  | .nil, k, w => .cons k w .nil
  | .cons a v ms, k, w => if a = k then .cons a w ms else .cons a v (ms.set k w)

/-- How doubles are written and read: `repr` and `float` in Python. The one part left open. -/
structure Floats where
  text : Nat → Bytes
  read : Bytes → Option Nat

/-- A pattern of 64 bits that is neither infinite nor NaN. -/
def finite (bits : Nat) : Prop := bits < 2^64 ∧ bits / 2^52 % 2048 ≠ 2047

/-- The bytes that numbers are made of: digits and `+ - . E e`. -/
def numeric (c : Nat) : Bool := (48 ≤ c && c ≤ 57) || c = 43 || c = 45 || c = 46 || c = 69 || c = 101

/-- The bytes that make a number a floating-point one: `. E e`. -/
def fractional (c : Nat) : Bool := c = 46 || c = 69 || c = 101

/-- What the theorems ask of the text of a finite double; `refine_bodies.py` checks it for Python. -/
structure Floats.Lawful (F : Floats) : Prop where
  read_text : ∀ b, finite b → F.read (F.text b) = some b
  marked : ∀ b, finite b → (F.text b).any fractional = true
  chars : ∀ b, finite b → ∀ c ∈ F.text b, numeric c = true

/-- The decimal digits of a number. -/
def digits (n : Nat) : Bytes :=
  if h : n < 10 then [48 + n] else digits (n / 10) ++ [48 + n % 10]
termination_by n

def intText : Int → Bytes
  | .ofNat n => digits n
  | .negSucc n => 45 :: digits (n + 1)

def hex (d : Nat) : Nat := if d < 10 then 48 + d else 87 + d

/-- One byte of a string as `json.dumps(ensure_ascii=False)` writes it. -/
def escape (c : Nat) : Bytes :=
  if c = 34 then [92, 34] else if c = 92 then [92, 92] else if c = 10 then [92, 110]
  else if c = 13 then [92, 114] else if c = 9 then [92, 116] else if c = 8 then [92, 98]
  else if c = 12 then [92, 102] else if c < 32 then [92, 117, 48, 48, hex (c / 16), hex (c % 16)]
  else [c]

def escaped : Bytes → Bytes
  | [] => []
  | c :: s => escape c ++ escaped s

def strText (s : Bytes) : Bytes := 34 :: (escaped s ++ [34])

/-- The comma before every element but the first. -/
def comma (first : Bool) : Bytes := if first then [] else [44]

mutual
/-- `bodies.encode`: compact JSON. -/
def print (F : Floats) : Json → Bytes
  | .null => [110, 117, 108, 108]
  | .bool true => [116, 114, 117, 101]
  | .bool false => [102, 97, 108, 115, 101]
  | .int n => intText n
  | .float b => F.text b
  | .str s => strText s
  | .arr xs => 91 :: printItems F true xs
  | .obj ms => 123 :: printMembers F true ms
def printItems (F : Floats) (first : Bool) : Items → Bytes
  | .nil => [93]
  | .cons x xs => comma first ++ (print F x ++ printItems F false xs)
def printMembers (F : Floats) (first : Bool) : Members → Bytes
  | .nil => [125]
  | .cons k v ms => comma first ++ (strText k ++ (58 :: (print F v ++ printMembers F false ms)))
end

def digit (c : Nat) : Bool := 48 ≤ c && c ≤ 57

def readDigits (s : Bytes) : Nat := s.foldl (fun n c => 10 * n + (c - 48)) 0

def readNat (s : Bytes) : Option Nat := if s ≠ [] ∧ s.all digit = true then some (readDigits s) else none

def readInt : Bytes → Option Int
  | [] => none
  | c :: r => if c = 45 then (readNat r).map fun n => -(n : Int) else (readNat (c :: r)).map Int.ofNat

def readNumber (F : Floats) (s : Bytes) : Option Json :=
  if s.any fractional then (F.read s).map .float else (readInt s).map .int

def unhex (c : Nat) : Nat := if c < 58 then c - 48 else c - 87

/-- What a backslash and the byte after it stand for, but for `\u`. -/
def unescape (c : Nat) : Option Nat :=
  if c = 34 then some 34 else if c = 92 then some 92 else if c = 110 then some 10
  else if c = 114 then some 13 else if c = 116 then some 9 else if c = 98 then some 8
  else if c = 102 then some 12 else none

def push (c : Nat) : Option (Bytes × Bytes) → Option (Bytes × Bytes)
  | none => none
  | some (s, r) => some (c :: s, r)

/-- The rest of a string and what follows its closing quote. -/
def chars : Bytes → Option (Bytes × Bytes)
  | [] => none
  | c :: r =>
    if c = 34 then some ([], r)
    else if c = 92 then
      match r with
      | [] => none
      | e :: r =>
        if e = 117 then
          match r with
          | a :: b :: h :: l :: r =>
            if a = 48 ∧ b = 48 then push (16 * unhex h + unhex l) (chars r) else none
          | _ => none
        else match unescape e with
          | none => none
          | some x => push x (chars r)
    else push c (chars r)

def literal (word : Bytes) (v : Json) (s : Bytes) : Option (Json × Bytes) :=
  if s.take word.length = word then some (v, s.drop word.length) else none

def separated (first : Bool) (s : Bytes) : Option Bytes :=
  if first then some s else match s with
    | [] => none
    | c :: r => if c = 44 then some r else none

/-- The longest beginning of number bytes, and the rest. -/
def number : Bytes → Bytes × Bytes
  | [] => ([], [])
  | c :: r => if numeric c then (c :: (number r).1, (number r).2) else ([], c :: r)

mutual
/-- `json.loads` on compact text, with a bound on the number of steps. -/
def value (F : Floats) : Nat → Bytes → Option (Json × Bytes)
  | 0, _ => none
  | _ + 1, [] => none
  | n + 1, c :: r =>
    if c = 34 then match chars r with
      | none => none
      | some (s, t) => some (.str s, t)
    else if c = 91 then match items F n true r with
      | none => none
      | some (xs, t) => some (.arr xs, t)
    else if c = 123 then match members F n true r with
      | none => none
      | some (ms, t) => some (.obj ms, t)
    else if c = 110 then literal [117, 108, 108] .null r
    else if c = 116 then literal [114, 117, 101] (.bool true) r
    else if c = 102 then literal [97, 108, 115, 101] (.bool false) r
    else match readNumber F (number (c :: r)).1 with
      | none => none
      | some v => some (v, (number (c :: r)).2)
termination_by n => n
def items (F : Floats) : Nat → Bool → Bytes → Option (Items × Bytes)
  | 0, _, _ => none
  | n + 1, first, s =>
    if s.head? = some 93 then some (.nil, s.drop 1)
    else match separated first s with
      | none => none
      | some s => match value F n s with
        | none => none
        | some (x, s) => match items F n false s with
          | none => none
          | some (xs, s) => some (.cons x xs, s)
termination_by n => n
/-- Refuses a name that comes twice: Python keeps one, so such text is not what it would write. -/
def members (F : Floats) : Nat → Bool → Bytes → Option (Members × Bytes)
  | 0, _, _ => none
  | n + 1, first, s =>
    if s.head? = some 125 then some (.nil, s.drop 1)
    else match separated first s with
      | none => none
      | some s => if s.head? = some 34 then match chars (s.drop 1) with
        | none => none
        | some (k, s) => if s.head? = some 58 then match value F n (s.drop 1) with
          | none => none
          | some (v, s) => match members F n false s with
            | none => none
            | some (ms, s) => if ms.get k = none then some (.cons k v ms, s) else none
          else none
        else none
termination_by n => n
end

/-- A whole text that is one value. -/
def parse (F : Floats) (s : Bytes) : Option Json :=
  match value F s.length s with
  | some (v, []) => some v
  | _ => none

mutual
/-- Values that Python can hold and Reef can write: finite numbers, and no name twice. -/
def Json.Good : Json → Prop
  | .float b => finite b
  | .arr xs => xs.Good
  | .obj ms => ms.Good
  | _ => True
def Items.Good : Items → Prop
  | .nil => True
  | .cons x xs => x.Good ∧ xs.Good
def Members.Good : Members → Prop
  | .nil => True
  | .cons k v ms => v.Good ∧ ms.get k = none ∧ ms.Good
end

section Text

theorem mem_append {c : Nat} {a b : Bytes} : c ∈ a ++ b ↔ c ∈ a ∨ c ∈ b := by
  induction a with
  | nil => simp
  | cons d a ih => simp [ih, or_assoc]

theorem digits_digit (n : Nat) : ∀ c ∈ digits n, digit c = true := by
  intro c mem
  unfold digits at mem
  split at mem
  · simp at mem
    simp [digit]; omega
  · rw [mem_append] at mem
    rcases mem with h | h
    · exact digits_digit (n / 10) c h
    · simp at h; simp [digit]; omega
termination_by n

theorem digits_ne_nil (n : Nat) : digits n ≠ [] := by
  unfold digits; split <;> simp

theorem readDigits_digits (n : Nat) : readDigits (digits n) = n := by
  unfold digits
  split
  · simp [readDigits]; omega
  · have ih := readDigits_digits (n / 10)
    simp only [readDigits] at ih ⊢
    rw [List.foldl_append, ih]
    simp; omega
termination_by n

theorem readNat_digits (n : Nat) : readNat (digits n) = some n := by
  have all : (digits n).all digit = true := List.all_eq_true.mpr (digits_digit n)
  simp [readNat, digits_ne_nil, readDigits_digits, all]

theorem readInt_intText (n : Int) : readInt (intText n) = some n := by
  cases n with
  | ofNat n =>
    have all := digits_digit n
    have back := readNat_digits n
    simp only [intText]
    cases h : digits n with
    | nil => exact absurd h (digits_ne_nil n)
    | cons c r =>
      have := all c (by simp [h])
      have : c ≠ 45 := by simp [digit] at this; omega
      rw [h] at back
      simp [readInt, this, back]
  | negSucc n =>
    simp [intText, readInt, readNat_digits]
    exact (Int.negSucc_eq n).symm

theorem digit_numeric {c : Nat} (h : digit c = true) : numeric c = true ∧ fractional c = false := by
  simp [digit] at h
  constructor
  · simp [numeric]; omega
  · simp [fractional]; omega

theorem intText_plain (n : Int) : ∀ c ∈ intText n, numeric c = true ∧ fractional c = false := by
  intro c mem
  cases n with
  | ofNat n => exact digit_numeric (digits_digit n c mem)
  | negSucc n =>
    simp [intText] at mem
    rcases mem with h | h
    · subst h; decide
    · exact digit_numeric (digits_digit _ c h)

theorem intText_ne_nil (n : Int) : intText n ≠ [] := by
  cases n <;> simp [intText, digits_ne_nil]

/-- Text after a number that does not go on with it. -/
def Stop (s : Bytes) : Prop := ∀ c, s.head? = some c → numeric c = false

theorem number_append (s rest : Bytes) (all : ∀ c ∈ s, numeric c = true) (stop : Stop rest) :
    number (s ++ rest) = (s, rest) := by
  induction s with
  | nil =>
    cases rest with
    | nil => rfl
    | cons c r => simp [number, stop c rfl]
  | cons c s ih =>
    simp [number, all c (by simp), ih (fun d h => all d (by simp [h]))]

theorem unhex_hex : ∀ d, d < 16 → unhex (hex d) = d := by decide

theorem chars_quote (t : Bytes) : chars (34 :: t) = some ([], t) := by
  conv => lhs; unfold chars
  simp

theorem chars_short (e x : Nat) (t : Bytes) (h : unescape e = some x) (u : e ≠ 117) :
    chars (92 :: e :: t) = push x (chars t) := by
  conv => lhs; unfold chars
  simp [u, h]

theorem chars_control (h l : Nat) (t : Bytes) :
    chars (92 :: 117 :: 48 :: 48 :: h :: l :: t) = push (16 * unhex h + unhex l) (chars t) := by
  conv => lhs; unfold chars
  simp

theorem chars_plain (c : Nat) (t : Bytes) (q : c ≠ 34) (b : c ≠ 92) :
    chars (c :: t) = push c (chars t) := by
  conv => lhs; unfold chars
  simp [q, b]

theorem chars_escape (c : Nat) (t : Bytes) : chars (escape c ++ t) = push c (chars t) := by
  unfold escape
  split; · subst_vars; exact chars_short 34 34 t rfl (by decide)
  split; · subst_vars; exact chars_short 92 92 t rfl (by decide)
  split; · subst_vars; exact chars_short 110 10 t rfl (by decide)
  split; · subst_vars; exact chars_short 114 13 t rfl (by decide)
  split; · subst_vars; exact chars_short 116 9 t rfl (by decide)
  split; · subst_vars; exact chars_short 98 8 t rfl (by decide)
  split; · subst_vars; exact chars_short 102 12 t rfl (by decide)
  split
  · have a := unhex_hex (c / 16) (by omega)
    have b := unhex_hex (c % 16) (by omega)
    have e : 16 * (c / 16) + c % 16 = c := by omega
    simp only [List.cons_append, List.nil_append, chars_control, a, b, e]
  · exact chars_plain c t (by assumption) (by assumption)

theorem chars_escaped (s t : Bytes) : chars (escaped s ++ 34 :: t) = some (s, t) := by
  induction s with
  | nil => exact chars_quote t
  | cons c s ih => simp only [escaped, List.append_assoc, chars_escape, ih, push]

end Text

section Parse
variable {F : Floats} (law : F.Lawful)

theorem numeric_head {c : Nat} (h : numeric c = true) :
    c ≠ 34 ∧ c ≠ 91 ∧ c ≠ 123 ∧ c ≠ 110 ∧ c ≠ 116 ∧ c ≠ 102 ∧ c ≠ 93 := by
  simp [numeric] at h; omega

theorem value_number (s rest : Bytes) (v : Json) (n : Nat) (some_byte : s ≠ [])
    (all : ∀ c ∈ s, numeric c = true) (stop : Stop rest) (read : readNumber F s = some v) :
    value F (n + 1) (s ++ rest) = some (v, rest) := by
  cases s with
  | nil => contradiction
  | cons c r =>
    have same := number_append (c :: r) rest all stop
    have := numeric_head (all c (by simp))
    simp only [List.cons_append] at same ⊢
    simp [value, this, same, read]

theorem float_ne_nil (law : F.Lawful) {b : Nat} (h : finite b) : F.text b ≠ [] := by
  intro e
  have := law.marked b h
  simp [e] at this

theorem read_int (n : Int) : readNumber F (intText n) = some (.int n) := by
  have plain : (intText n).any fractional = false := by
    rw [Bool.eq_false_iff]
    intro h
    obtain ⟨c, mem, hc⟩ := List.any_eq_true.mp h
    simp [(intText_plain n c mem).2] at hc
  simp [readNumber, plain, readInt_intText]

theorem print_head (law : F.Lawful) (v : Json) (good : v.Good) :
    ∃ c r, print F v = c :: r ∧ c ≠ 93 := by
  cases v with
  | null => simp [print]
  | bool b => cases b <;> simp [print]
  | str s => simp [print, strText]
  | arr xs => simp [print]
  | obj ms => simp [print]
  | int n =>
    cases h : intText n with
    | nil => exact absurd h (intText_ne_nil n)
    | cons c r =>
      have := (intText_plain n c (by simp [h])).1
      exact ⟨c, r, by simp only [print, h], (numeric_head this).2.2.2.2.2.2⟩
  | float b =>
    simp only [Json.Good] at good
    cases h : F.text b with
    | nil => exact absurd h (float_ne_nil law good)
    | cons c r =>
      have := law.chars b good c (by simp [h])
      exact ⟨c, r, by simp only [print, h], (numeric_head this).2.2.2.2.2.2⟩

theorem stop_items (xs : Items) (rest : Bytes) : Stop (printItems F false xs ++ rest) := by
  intro c h
  cases xs <;> simp [printItems, comma] at h <;> subst h <;> decide

theorem stop_members (ms : Members) (rest : Bytes) : Stop (printMembers F false ms ++ rest) := by
  intro c h
  cases ms <;> simp [printMembers, comma] at h <;> subst h <;> decide

theorem printItems_pos (first : Bool) (xs : Items) : 0 < (printItems F first xs).length := by
  cases xs with
  | nil => simp [printItems]
  | cons x xs =>
    have := printItems_pos false xs
    simp [printItems]; omega
termination_by sizeOf xs

mutual
theorem value_print (v : Json) (n : Nat) (rest : Bytes) (good : v.Good) (stop : Stop rest)
    (fuel : (print F v).length ≤ n) : value F n (print F v ++ rest) = some (v, rest) := by
  obtain ⟨c, r, shape, _⟩ := print_head law v good
  cases n with
  | zero => simp [shape] at fuel
  | succ n =>
    clear shape
    cases v with
    | null => simp [print, value, literal]
    | bool b => cases b <;> simp [print, value, literal]
    | int k =>
      simp only [print]
      exact value_number _ _ _ _ (intText_ne_nil k) (fun c h => (intText_plain k c h).1) stop (read_int k)
    | float b =>
      simp only [Json.Good] at good
      simp only [print]
      refine value_number _ _ _ _ (float_ne_nil law good) (law.chars b good) stop ?_
      simp [readNumber, law.marked b good, law.read_text b good]
    | str s => simp [print, strText, value, chars_escaped]
    | arr xs =>
      simp only [Json.Good] at good
      have := items_print xs n true rest good (by simp [print] at fuel; omega)
      simp [print, value, this]
    | obj ms =>
      simp only [Json.Good] at good
      have := members_print ms n true rest good (by simp [print] at fuel; omega)
      simp [print, value, this]
termination_by sizeOf v
theorem items_print (xs : Items) (n : Nat) (first : Bool) (rest : Bytes) (good : xs.Good)
    (fuel : (printItems F first xs).length ≤ n) :
    items F n first (printItems F first xs ++ rest) = some (xs, rest) := by
  cases n with
  | zero => have := printItems_pos (F := F) first xs; omega
  | succ n =>
    cases xs with
    | nil => simp [printItems, items]
    | cons x xs =>
      simp only [Items.Good] at good
      have pos := printItems_pos (F := F) false xs
      obtain ⟨c, r, shape, open_⟩ := print_head law x good.1
      have one := value_print x n (printItems F false xs ++ rest) good.1 (stop_items xs rest) (by
        simp [printItems] at fuel; omega)
      have others := items_print xs n false rest good.2 (by
        simp [printItems] at fuel; rw [shape] at fuel; simp at fuel; omega)
      simp only [printItems, List.append_assoc]
      rw [items]
      cases first with
      | true =>
        rw [shape] at one ⊢
        simp only [comma, separated, List.nil_append, if_true, List.cons_append] at one ⊢
        simp [open_, one, others]
      | false => simp [comma, separated, one, others]
termination_by sizeOf xs
theorem members_print (ms : Members) (n : Nat) (first : Bool) (rest : Bytes) (good : ms.Good)
    (fuel : (printMembers F first ms).length ≤ n) :
    members F n first (printMembers F first ms ++ rest) = some (ms, rest) := by
  cases n with
  | zero => cases ms <;> simp [printMembers, strText] at fuel <;> omega
  | succ n =>
    cases ms with
    | nil => simp [printMembers, members]
    | cons k v ms =>
      simp only [Members.Good] at good
      have one := value_print v n (printMembers F false ms ++ rest) good.1 (stop_members ms rest) (by
        simp [printMembers, strText] at fuel; omega)
      have others := members_print ms n false rest good.2.2 (by
        simp [printMembers, strText] at fuel; omega)
      simp only [printMembers, List.append_assoc]
      rw [members]
      cases first <;>
        simp [comma, separated, strText, chars_escaped, one, others, good.2.1]
termination_by sizeOf ms
end

/-- Reading the text of a value gives the value. -/
theorem parse_print (v : Json) (good : v.Good) : parse F (print F v) = some v := by
  have := value_print law v (print F v).length [] good (by intro c h; simp at h) (Nat.le_refl _)
  simp only [List.append_nil] at this
  simp [parse, this]

end Parse

section Numbers

/-- The declared types of the elements of a dense vector. -/
inductive Kind where
  | f32 | f16 | i8
  deriving DecidableEq

/-- Bytes of one element. -/
def Kind.width : Kind → Nat
  | .f32 => 4
  | .f16 => 2
  | .i8 => 1

def Kind.name : Kind → Bytes
  | .f32 => [102, 51, 50]
  | .f16 => [102, 49, 54]
  | .i8 => [105, 56]

def kindOf (s : Bytes) : Option Kind :=
  if s = Kind.f32.name then some .f32 else if s = Kind.f16.name then some .f16
  else if s = Kind.i8.name then some .i8 else none

/-- The double equal to a number with `e` bits of exponent and `m` of mantissa, bit for bit. -/
def widenFloat (e m p : Nat) : Nat :=
  let sign := p / 2^(e + m) * 2^63
  let exponent := p / 2^m % 2^e
  let mantissa := p % 2^m
  let bias := 2^(e - 1) - 1
  if exponent = 2^e - 1 then sign + 2047 * 2^52 + mantissa * 2^(52 - m)
  else if exponent = 0 then
    if mantissa = 0 then sign
    else
      let top := Nat.log2 mantissa
      sign + (1024 + top - bias - m) * 2^52 + (mantissa - 2^top) * 2^(52 - top)
  else sign + (exponent + 1023 - bias) * 2^52 + mantissa * 2^(52 - m)

/-- The only narrow pattern that can be equal to a finite double. -/
def candidate (e m d : Nat) : Nat :=
  let sign := d / 2^63 * 2^(e + m)
  let exponent := d / 2^52 % 2048
  let mantissa := d % 2^52
  let bias := 2^(e - 1) - 1
  if exponent + bias ≥ 1024 then sign + (exponent + bias - 1023) * 2^m + mantissa / 2^(52 - m)
  else sign + (2^52 + mantissa) / 2^(52 - m + 1024 - exponent - bias)

/-- A double as a narrow pattern, or nothing if that would be another number or lose the sign. -/
def narrowFloat (e m d : Nat) : Option Nat :=
  let p := candidate e m d
  if p < 2^(e + m + 1) ∧ widenFloat e m p = d then some p else none

/-- The number that a pattern of a declared type stands for, as `numpy.ndarray.tolist` gives it. -/
def widen : Kind → Nat → Json
  | .f32, p => .float (widenFloat 8 23 p)
  | .f16, p => .float (widenFloat 5 10 p)
  | .i8, p => .int (if p < 128 then p else (p : Int) - 256)

/-- The pattern of a number in a declared type, if it is of that type. -/
def narrow : Kind → Json → Option Nat
  | .f32, .float d => narrowFloat 8 23 d
  | .f16, .float d => narrowFloat 5 10 d
  | .i8, .int n => if -128 ≤ n ∧ n ≤ 127 then some (n % 256).toNat else none
  | _, _ => none

theorem narrowFloat_some {e m d p : Nat} (h : narrowFloat e m d = some p) :
    p < 2^(e + m + 1) ∧ widenFloat e m p = d := by
  simp only [narrowFloat] at h
  split at h
  · rename_i ok
    injection h with h
    exact h ▸ ok
  · contradiction

/-- A number that was narrowed comes back bit for bit, and its pattern fits the element. -/
theorem widen_narrow {k : Kind} {v : Json} {p : Nat} (h : narrow k v = some p) :
    widen k p = v ∧ p < 256 ^ k.width := by
  cases k <;> cases v <;> simp only [narrow] at h <;> try contradiction
  · have := narrowFloat_some h
    exact ⟨by simp [widen, this.2], by have := this.1; simp [Kind.width]; omega⟩
  · have := narrowFloat_some h
    exact ⟨by simp [widen, this.2], by have := this.1; simp [Kind.width]; omega⟩
  · rename_i n
    split at h
    · injection h with h
      subst h
      have whole : ((n % 256).toNat : Int) = n % 256 := Int.toNat_of_nonneg (by omega)
      constructor
      · simp only [widen]
        congr 1
        split <;> omega
      · simp [Kind.width]; omega
    · contradiction

/-- A number in little-endian order. -/
def little : Nat → Nat → Bytes
  | 0, _ => []
  | w + 1, n => n % 256 :: little w (n / 256)

def unlittle : Bytes → Nat
  | [] => 0
  | c :: r => c + 256 * unlittle r

theorem little_length (w n : Nat) : (little w n).length = w := by
  induction w generalizing n with
  | zero => rfl
  | succ w ih => simp [little, ih]

theorem unlittle_little (w n : Nat) (h : n < 256 ^ w) : unlittle (little w n) = n := by
  induction w generalizing n with
  | zero => simp at h; simp [little, unlittle]; omega
  | succ w ih =>
    have : n / 256 < 256 ^ w := by
      rw [Nat.div_lt_iff_lt_mul (by decide)]
      rw [Nat.pow_succ] at h
      exact h
    simp only [little, unlittle, ih _ this]
    omega

end Numbers

section Vectors

def Items.length : Items → Nat
  | .nil => 0
  | .cons _ xs => xs.length + 1

def packItems (k : Kind) : Items → Option Bytes
  | .nil => some []
  | .cons x xs => match narrow k x, packItems k xs with
    | some p, some s => some (little k.width p ++ s)
    | _, _ => none

/-- `bodies._packed`: the bytes of a vector, or nothing if they would not give back its numbers. -/
def pack (k : Kind) (dims : Nat) : Json → Option Bytes
  | .arr xs => if xs.length = dims ∧ 0 < dims then packItems k xs else none
  | _ => none

/-- `numpy.frombuffer(...).tolist()`. -/
def unpack (k : Kind) : Nat → Bytes → Items
  | 0, _ => .nil
  | n + 1, s => .cons (widen k (unlittle (s.take k.width))) (unpack k n (s.drop k.width))

theorem take_append (a b : Bytes) : (a ++ b).take a.length = a := by
  induction a with
  | nil => cases b <;> rfl
  | cons _ a ih => simp [ih]

theorem drop_append (a b : Bytes) : (a ++ b).drop a.length = b := by
  induction a with
  | nil => cases b <;> rfl
  | cons _ a ih => simp [ih]

theorem take_exact {n : Nat} {a : Bytes} (b : Bytes) (h : a.length = n) : (a ++ b).take n = a := by
  subst h; exact take_append a b

theorem drop_exact {n : Nat} {a : Bytes} (b : Bytes) (h : a.length = n) : (a ++ b).drop n = b := by
  subst h; exact drop_append a b

theorem unpack_packItems (k : Kind) (xs : Items) (s : Bytes) (h : packItems k xs = some s) :
    unpack k xs.length s = xs ∧ s.length = k.width * xs.length := by
  match xs with
  | .nil => simp [packItems] at h; subst h; simp [Items.length, unpack]
  | .cons x xs =>
    simp only [packItems] at h
    split at h
    · rename_i p t hp ht
      injection h with h
      subst h
      have ih := unpack_packItems k xs t ht
      have back := widen_narrow hp
      have len := little_length k.width p
      simp only [Items.length, unpack, take_exact _ len, drop_exact _ len, ih.1,
        unlittle_little _ _ back.2, back.1, List.length_append, len, ih.2, Nat.mul_add, Nat.mul_one,
        true_and]
      omega
    · contradiction

/-- A vector that was packed is an array with the declared length, and comes back as it was. -/
theorem unpack_pack {k : Kind} {dims : Nat} {v : Json} {s : Bytes} (h : pack k dims v = some s) :
    .arr (unpack k dims s) = v ∧ s.length = k.width * dims ∧ ∃ xs, v = .arr xs := by
  cases v <;> simp only [pack] at h <;> try contradiction
  split at h
  · rename_i xs ok
    have := unpack_packItems k xs s h
    rw [ok.1] at this
    exact ⟨by rw [this.1], this.2, xs, rfl⟩
  · contradiction

end Vectors

section Members

theorem get_set_same (ms : Members) (k : Bytes) (v : Json) : (ms.set k v).get k = some v := by
  match ms with
  | .nil => simp [Members.set, Members.get]
  | .cons a w ms =>
    by_cases h : a = k
    · simp [Members.set, Members.get, h]
    · simp [Members.set, Members.get, h, get_set_same ms k v]

theorem get_set_other (ms : Members) {k j : Bytes} (v : Json) (h : k ≠ j) :
    (ms.set k v).get j = ms.get j := by
  match ms with
  | .nil => simp [Members.set, Members.get, h]
  | .cons a w ms =>
    by_cases e : a = k
    · subst e; simp [Members.set, Members.get, h]
    · simp [Members.set, Members.get, e, get_set_other ms v h]

theorem set_set (ms : Members) (k : Bytes) (v w : Json) : (ms.set k v).set k w = ms.set k w := by
  match ms with
  | .nil => simp [Members.set]
  | .cons a x ms =>
    by_cases h : a = k
    · simp [Members.set, h]
    · simp [Members.set, h, set_set ms k v w]

theorem set_get (ms : Members) (k : Bytes) (v : Json) (h : ms.get k = some v) : ms.set k v = ms := by
  match ms with
  | .nil => simp [Members.get] at h
  | .cons a x ms =>
    by_cases e : a = k
    · simp [Members.get, e] at h; simp [Members.set, e, h]
    · simp [Members.get, e] at h; simp [Members.set, e, set_get ms k v h]

theorem set_comm (ms : Members) {k j : Bytes} (v w : Json) (ne : k ≠ j) (hk : ms.get k ≠ none)
    (hj : ms.get j ≠ none) : (ms.set k v).set j w = (ms.set j w).set k v := by
  match ms with
  | .nil => simp [Members.get] at hk
  | .cons a x ms =>
    by_cases e : a = k
    · subst e; simp [Members.set, ne]
    · by_cases f : a = j
      · subst f; simp [Members.set, e]
      · simp [Members.get, e, f] at hk hj
        simp [Members.set, e, f, set_comm ms v w ne hk hj]

theorem good_set (ms : Members) (k : Bytes) (v : Json) (good : ms.Good) (gv : v.Good) :
    (ms.set k v).Good := by
  match ms with
  | .nil => simp [Members.set, Members.Good, gv, Members.get]
  | .cons a x ms =>
    simp only [Members.Good] at good
    by_cases e : a = k
    · subst e; simp [Members.set, Members.Good, gv, good.2]
    · have : (ms.set k v).get a = none := by rw [get_set_other ms v (Ne.symm e)]; exact good.2.1
      simp [Members.set, e, Members.Good, good.1, this, good_set ms k v good.2.2 gv]

end Members

section Binary

/-- One attribute that the schema declares as a dense vector: an item of `bodies.dense`. -/
structure Column where
  name : Bytes
  kind : Kind
  dims : Nat
  deriving DecidableEq

def Column.size (c : Column) : Nat := c.kind.width * c.dims

/-- A vector of a document that format 2 takes out of the JSON text. -/
structure Entry where
  column : Column
  value : Json
  data : Bytes

/-- The vectors to take out, or nothing if one of them has to stay text. -/
def entries (ms : Members) : List Column → Option (List Entry)
  | [] => some []
  | c :: cs => match ms.get c.name with
    | none => entries ms cs
    | some .null => entries ms cs
    | some v => match pack c.kind c.dims v, entries ms cs with
      | some data, some es => some (⟨c, v, data⟩ :: es)
      | _, _ => none

def headerItems : List Column → Items
  | [] => .nil
  | c :: cs => .cons (.arr (.cons (.str c.name) (.cons (.str c.kind.name) (.cons (.int c.dims) .nil))))
      (headerItems cs)

def headerColumns : Items → Option (List Column)
  | .nil => some []
  | .cons (.arr (.cons (.str name) (.cons (.str kind) (.cons (.int (.ofNat dims)) .nil)))) xs =>
    match kindOf kind, headerColumns xs with
    | some k, some cs => some (⟨name, k, dims⟩ :: cs)
    | _, _ => none
  | _ => none

/-- The document with a 0 in the place of each vector. -/
def shortened (ms : Members) : List Entry → Members
  | [] => ms
  | e :: es => shortened (ms.set e.column.name (.int 0)) es

def lengths (F : Floats) : List Entry → Bytes
  | [] => []
  | e :: es => little 4 (print F e.value).length ++ lengths F es

def vectors : List Entry → Bytes
  | [] => []
  | e :: es => e.data ++ vectors es

def header (F : Floats) (es : List Entry) : Bytes := print F (.arr (headerItems (es.map (·.column))))

def encode (F : Floats) (ms : Members) : Bytes := print F (.obj ms)

/-- `bodies.encode_binary`: format 2, or format 1 where there is nothing for it. -/
def encodeBinary (F : Floats) (schema : List Column) (ms : Members) : Bytes :=
  match entries ms schema with
  | none => encode F ms
  | some es =>
    if es.isEmpty ∨ 65536 ≤ (header F es).length then encode F ms
    else 2 :: (little 2 (header F es).length ++
      (header F es ++ (lengths F es ++ (encode F (shortened ms es) ++ vectors es))))

def isBinary (data : Bytes) : Bool := data.head? = some 2

/-- The bytes of the vectors of a header, which are the end of the body. -/
def tail : List Column → Nat
  | [] => 0
  | c :: cs => c.size + tail cs

/-- `length` bytes that begin `start` bytes before the end, as SQL `substr(body,-start,length)`. -/
def fromEnd (data : Bytes) (start length : Nat) : Bytes := (data.drop (data.length - start)).take length

def filled (data : Bytes) : List Column → Members → Members
  | [], ms => ms
  | c :: cs, ms =>
    filled data cs (ms.set c.name (.arr (unpack c.kind c.dims (fromEnd data (tail (c :: cs)) c.size))))

/-- `bodies._header`: the vectors of a body and the length of what comes before its JSON text. -/
def readHeader (F : Floats) (data : Bytes) : Option (List Column × Nat) :=
  let length := unlittle ((data.drop 1).take 2)
  match parse F ((data.drop 3).take length) with
  | some (.arr xs) => match headerColumns xs with
    | some cs => if 3 + length + 4 * cs.length ≤ data.length then some (cs, 3 + length + 4 * cs.length) else none
    | none => none
  | _ => none

def loads (F : Floats) (text : Bytes) : Option Members :=
  match parse F text with
  | some (.obj ms) => some ms
  | _ => none

/-- `bodies.decode` of a whole body in either form. -/
def decode (F : Floats) (data : Bytes) : Option Members :=
  if isBinary data then
    match readHeader F data with
    | none => none
    | some (cs, before) =>
      match loads F ((data.drop before).take (data.length - tail cs - before)) with
      | none => none
      | some ms => some (filled data cs ms)
  else loads F data

def sumLengths : Nat → Bytes → Nat
  | 0, _ => 0
  | n + 1, s => unlittle (s.take 4) + sumLengths n (s.drop 4)

/-- `bodies.size`: the length of the JSON text of a document, told from its header. -/
def size (F : Floats) (data : Bytes) : Option Nat :=
  if isBinary data then
    match readHeader F data with
    | none => none
    | some (cs, before) =>
      let texts := sumLengths cs.length (data.drop (before - 4 * cs.length))
      some (data.length - before - tail cs + texts - cs.length)
  else some data.length

theorem get_shortened (es : List Entry) (ms : Members) (k : Bytes)
    (h : ∀ e ∈ es, e.column.name ≠ k) : (shortened ms es).get k = ms.get k := by
  induction es generalizing ms with
  | nil => rfl
  | cons e es ih =>
    simp only [shortened]
    rw [ih _ (fun d m => h d (List.mem_cons_of_mem _ m)), get_set_other _ _ (h e (List.mem_cons_self _ _))]

theorem good_shortened (es : List Entry) (ms : Members) (good : ms.Good) : (shortened ms es).Good := by
  induction es generalizing ms with
  | nil => exact good
  | cons _ _ ih => exact ih _ (good_set _ _ _ good (by simp [Json.Good]))

theorem set_shortened (es : List Entry) (ms : Members) (k : Bytes) (v : Json)
    (other : ∀ e ∈ es, e.column.name ≠ k) (present : ∀ e ∈ es, ms.get e.column.name ≠ none)
    (hk : ms.get k ≠ none) : (shortened ms es).set k v = shortened (ms.set k v) es := by
  induction es generalizing ms with
  | nil => rfl
  | cons e es ih =>
    have ne := other e (List.mem_cons_self _ _)
    have he := present e (List.mem_cons_self _ _)
    simp only [shortened]
    rw [ih _ (fun d m => other d (List.mem_cons_of_mem _ m)), set_comm ms _ _ ne he hk]
    · intro d m
      by_cases same : e.column.name = d.column.name
      · rw [← same, get_set_same]; simp
      · rw [get_set_other _ _ same]; exact present d (List.mem_cons_of_mem _ m)
    · rw [get_set_other _ _ ne]; exact hk

/-- What `entries` promises of each vector it takes out. -/
def Entry.Of (ms : Members) (e : Entry) : Prop :=
  ms.get e.column.name = some e.value ∧ pack e.column.kind e.column.dims e.value = some e.data

theorem entries_of {ms : Members} {cs : List Column} {es : List Entry} (h : entries ms cs = some es) :
    ∀ e ∈ es, e.Of ms ∧ e.column ∈ cs := by
  induction cs generalizing es with
  | nil => simp [entries] at h; subst h; simp
  | cons c cs ih =>
    simp only [entries] at h
    split at h
    · exact fun e m => ⟨(ih h e m).1, List.mem_cons_of_mem _ (ih h e m).2⟩
    · exact fun e m => ⟨(ih h e m).1, List.mem_cons_of_mem _ (ih h e m).2⟩
    · rename_i v _ got
      split at h
      · rename_i data rest packed others
        injection h with h
        subst h
        intro e mem
        cases mem with
        | head => exact ⟨⟨got, packed⟩, List.mem_cons_self _ _⟩
        | tail _ mem => exact ⟨(ih others e mem).1, List.mem_cons_of_mem _ (ih others e mem).2⟩
      · contradiction

/-- The names of the vectors differ, as the names of a schema do. -/
def Distinct : List Column → Prop
  | [] => True
  | c :: cs => (∀ d ∈ cs, c.name ≠ d.name) ∧ Distinct cs

theorem mem_columns {c : Column} {es : List Entry} (h : c ∈ es.map (·.column)) :
    ∃ e ∈ es, e.column = c := by
  induction es with
  | nil => simp at h
  | cons e es ih =>
    cases h with
    | head => exact ⟨e, List.mem_cons_self _ _, rfl⟩
    | tail _ h =>
      obtain ⟨f, m, same⟩ := ih h
      exact ⟨f, List.mem_cons_of_mem _ m, same⟩

theorem Distinct.entries {ms : Members} {cs : List Column} {es : List Entry} (d : Distinct cs)
    (h : entries ms cs = some es) : Distinct (es.map (·.column)) := by
  induction cs generalizing es with
  | nil => simp [Bodies.entries] at h; subst h; trivial
  | cons c cs ih =>
    simp only [Bodies.entries] at h
    split at h
    · exact ih d.2 h
    · exact ih d.2 h
    · split at h
      · rename_i data rest _ others
        injection h with h
        subst h
        refine ⟨?_, ih d.2 others⟩
        intro e mem
        obtain ⟨f, m, same⟩ := mem_columns mem
        subst same
        exact d.1 _ (entries_of others f m).2
      · contradiction

theorem data_length {ms : Members} {e : Entry} (h : e.Of ms) : e.data.length = e.column.size :=
  (unpack_pack h.2).2.1

theorem vectors_length {ms : Members} {es : List Entry} (h : ∀ e ∈ es, e.Of ms) :
    (vectors es).length = tail (es.map (·.column)) := by
  induction es with
  | nil => rfl
  | cons e es ih =>
    have := ih (fun d m => h d (List.mem_cons_of_mem _ m))
    simp [vectors, tail, this, data_length (h e (List.mem_cons_self _ _))]

theorem fromEnd_middle (a b c : Bytes) :
    fromEnd (a ++ (b ++ c)) (b.length + c.length) b.length = b := by
  have : (a ++ (b ++ c)).length - (b.length + c.length) = a.length := by simp
  rw [fromEnd, this, drop_append, take_append]

theorem filled_vectors (es : List Entry) (ms : Members) (front : Bytes) (h : ∀ e ∈ es, e.Of ms)
    (d : Distinct (es.map (·.column))) :
    filled (front ++ vectors es) (es.map (·.column)) (shortened ms es) = ms := by
  induction es generalizing front with
  | nil => rfl
  | cons e es ih =>
    have here := h e (List.mem_cons_self _ _)
    have others : ∀ d ∈ es, d.Of ms := fun d m => h d (List.mem_cons_of_mem _ m)
    have len := data_length here
    have rest := vectors_length others
    obtain ⟨apart, d⟩ := d
    have apart : ∀ d ∈ es, d.column.name ≠ e.column.name := fun d m =>
      Ne.symm (apart d.column (List.mem_map_of_mem _ m))
    simp only [List.map, filled, vectors, shortened, tail]
    rw [← len, ← rest, fromEnd_middle, (unpack_pack here.2).1, set_shortened es _ _ _ apart, set_set,
      set_get _ _ _ here.1, ← List.append_assoc]
    · exact ih (front ++ e.data) others d
    · intro d m
      rw [get_set_other _ _ (Ne.symm (apart d m)), (others d m).1]; simp
    · rw [get_set_same]; simp

theorem headerColumns_items (cs : List Column) : headerColumns (headerItems cs) = some cs := by
  induction cs with
  | nil => rfl
  | cons c cs ih =>
    have k : kindOf c.kind.name = some c.kind := by cases c.kind <;> decide
    have : ((c.dims : Nat) : Int) = Int.ofNat c.dims := rfl
    simp only [headerItems, this, headerColumns, k, ih]

theorem good_header (cs : List Column) : (headerItems cs).Good := by
  induction cs with
  | nil => simp [headerItems, Items.Good]
  | cons c cs ih => simp [headerItems, Items.Good, Json.Good, ih]

theorem lengths_length (F : Floats) (es : List Entry) : (lengths F es).length = 4 * es.length := by
  induction es with
  | nil => rfl
  | cons e es ih => simp [lengths, little_length, ih]; omega

theorem loads_encode {F : Floats} (law : F.Lawful) (ms : Members) (good : ms.Good) :
    loads F (encode F ms) = some ms := by
  simp [loads, encode, parse_print law (.obj ms) (by simpa [Json.Good] using good)]

theorem encode_not_binary (F : Floats) (ms : Members) : isBinary (encode F ms) = false := by
  simp [encode, print, isBinary]

/-- The body that `encodeBinary` builds from vectors and the rest of the text. -/
def body (F : Floats) (es : List Entry) (text : Bytes) : Bytes :=
  2 :: (little 2 (header F es).length ++ (header F es ++ (lengths F es ++ (text ++ vectors es))))

theorem readHeader_body {F : Floats} (law : F.Lawful) (es : List Entry) (text : Bytes)
    (small : (header F es).length < 65536) :
    readHeader F (body F es text) =
      some (es.map (·.column), 3 + (header F es).length + 4 * es.length) := by
  have two := little_length 2 (header F es).length
  have back := unlittle_little 2 (header F es).length (by simpa using small)
  have three : (body F es text).drop 3 = header F es ++ (lengths F es ++ (text ++ vectors es)) := by
    show List.drop 2 (little 2 (header F es).length ++ _) = _
    exact drop_exact _ two
  have first : ((body F es text).drop 1).take 2 = little 2 (header F es).length := take_exact _ two
  have parsed : parse F (header F es) = some (.arr (headerItems (es.map (·.column)))) :=
    parse_print law _ (by simpa [Json.Good] using good_header _)
  have long : 3 + (header F es).length + 4 * es.length ≤ (body F es text).length := by
    simp [body, two, lengths_length]; omega
  simp [readHeader, first, back, three, take_append, parsed, headerColumns_items, long]

theorem body_drop (F : Floats) (es : List Entry) (text : Bytes) :
    (body F es text).drop (3 + (header F es).length + 4 * es.length) = text ++ vectors es := by
  have shape : body F es text =
      (2 :: (little 2 (header F es).length ++ (header F es ++ lengths F es))) ++ (text ++ vectors es) := by
    simp [body]
  rw [shape]
  exact drop_exact _ (by simp [little_length, lengths_length]; omega)

/-- The four cases of `encodeBinary` in two: the text, or a body with vectors taken out. -/
theorem encodeBinary_cases (F : Floats) (schema : List Column) (ms : Members) :
    encodeBinary F schema ms = encode F ms ∨
    ∃ es, entries ms schema = some es ∧ es ≠ [] ∧ (header F es).length < 65536 ∧
      encodeBinary F schema ms = body F es (encode F (shortened ms es)) := by
  unfold encodeBinary
  split
  · exact .inl rfl
  · rename_i es found
    split
    · exact .inl rfl
    · rename_i some_
      refine .inr ⟨es, found, ?_, by omega, rfl⟩
      intro e; subst e; exact some_ (.inl rfl)

theorem decode_body {F : Floats} (law : F.Lawful) (schema : List Column) (ms : Members)
    (good : ms.Good) (distinct : Distinct schema) {es : List Entry} (found : entries ms schema = some es)
    (small : (header F es).length < 65536) :
    decode F (body F es (encode F (shortened ms es))) = some ms := by
  have of : ∀ e ∈ es, e.Of ms := fun e m => (entries_of found e m).1
  have binary : isBinary (body F es (encode F (shortened ms es))) = true := by simp [isBinary, body]
  have len : (body F es (encode F (shortened ms es))).length - tail (es.map (·.column)) -
      (3 + (header F es).length + 4 * es.length) = (encode F (shortened ms es)).length := by
    rw [← vectors_length of]
    simp [body, little_length, lengths_length]; omega
  have shape : body F es (encode F (shortened ms es)) = (2 :: (little 2 (header F es).length ++
      (header F es ++ (lengths F es ++ encode F (shortened ms es))))) ++ vectors es := by simp [body]
  simp only [decode, binary, if_true, readHeader_body law es _ small, body_drop, len, take_append,
    loads_encode law _ (good_shortened es ms good)]
  rw [shape, filled_vectors es ms _ of (distinct.entries found)]

/-- Format 1 gives the document back. -/
theorem decode_encode {F : Floats} (law : F.Lawful) (ms : Members) (good : ms.Good) :
    decode F (encode F ms) = some ms := by
  simp [decode, encode_not_binary, loads_encode law ms good]

/-- Format 2 gives the document back: every number bit for bit, every member in its place. -/
theorem decode_encodeBinary {F : Floats} (law : F.Lawful) (schema : List Column) (ms : Members)
    (good : ms.Good) (distinct : Distinct schema) : decode F (encodeBinary F schema ms) = some ms := by
  rcases encodeBinary_cases F schema ms with h | ⟨es, found, _, small, h⟩
  · rw [h, decode_encode law ms good]
  · rw [h, decode_body law schema ms good distinct found small]

/-- Whichever form a document was stored in, a reader sees the same document. -/
theorem formats_agree {F : Floats} (law : F.Lawful) (schema : List Column) (ms : Members)
    (good : ms.Good) (distinct : Distinct schema) :
    decode F (encodeBinary F schema ms) = decode F (encode F ms) := by
  rw [decode_encodeBinary law schema ms good distinct, decode_encode law ms good]

theorem printMembers_set (F : Floats) (ms : Members) (first : Bool) (k : Bytes) (v w : Json)
    (h : ms.get k = some v) : (printMembers F first (ms.set k w)).length + (print F v).length =
      (printMembers F first ms).length + (print F w).length := by
  match ms with
  | .nil => simp [Members.get] at h
  | .cons a x ms =>
    by_cases e : a = k
    · simp [Members.get, e] at h
      simp [Members.set, e, printMembers, h]; omega
    · simp [Members.get, e] at h
      have := printMembers_set F ms false k v w h
      simp [Members.set, e, printMembers]; omega

def texts (F : Floats) : List Entry → Nat
  | [] => 0
  | e :: es => (print F e.value).length + texts F es

theorem print_zero (F : Floats) : (print F (.int 0)).length = 1 := by
  simp only [print]; show (digits 0).length = 1
  unfold digits; rfl

theorem shortened_length (F : Floats) (es : List Entry) (ms : Members) (h : ∀ e ∈ es, e.Of ms)
    (d : Distinct (es.map (·.column))) :
    (encode F (shortened ms es)).length + texts F es = (encode F ms).length + es.length := by
  induction es generalizing ms with
  | nil => rfl
  | cons e es ih =>
    obtain ⟨apart, d⟩ := d
    · have := ih (ms.set e.column.name (.int 0)) (fun a m => ⟨by
        rw [get_set_other _ _ (apart a.column (List.mem_map_of_mem _ m))]
        exact (h a (List.mem_cons_of_mem _ m)).1, (h a (List.mem_cons_of_mem _ m)).2⟩) d
      have one := printMembers_set F ms true _ _ (.int 0) (h e (List.mem_cons_self _ _)).1
      rw [print_zero] at one
      simp only [encode, print, shortened, texts, List.length_cons] at this ⊢
      omega

theorem sumLengths_lengths (F : Floats) (es : List Entry) (rest : Bytes)
    (short : ∀ e ∈ es, (print F e.value).length < 2^32) :
    sumLengths es.length (lengths F es ++ rest) = texts F es := by
  induction es with
  | nil => rfl
  | cons e es ih =>
    have four := little_length 4 (print F e.value).length
    have back := unlittle_little 4 (print F e.value).length (by
      have := short e (List.mem_cons_self _ _); simpa using this)
    simp only [List.length_cons, lengths, sumLengths, List.append_assoc, take_exact _ four,
      drop_exact _ four, back, texts, ih (fun d m => short d (List.mem_cons_of_mem _ m))]

/-- The size that Reef bills is the length of the JSON text in both forms. -/
theorem size_encodeBinary {F : Floats} (law : F.Lawful) (schema : List Column) (ms : Members)
    (distinct : Distinct schema)
    (short : ∀ k v, ms.get k = some v → (print F v).length < 2^32) :
    size F (encodeBinary F schema ms) = some (encode F ms).length := by
  rcases encodeBinary_cases F schema ms with h | ⟨es, found, _, small, h⟩
  · simp [h, size, encode_not_binary]
  · have of : ∀ e ∈ es, e.Of ms := fun e m => (entries_of found e m).1
    have binary : isBinary (body F es (encode F (shortened ms es))) = true := by simp [isBinary, body]
    have total := shortened_length F es ms of (distinct.entries found)
    have sum := sumLengths_lengths F es (encode F (shortened ms es) ++ vectors es)
      (fun e m => short _ _ (of e m).1)
    have at_ : (body F es (encode F (shortened ms es))).drop (3 + (header F es).length) =
        lengths F es ++ (encode F (shortened ms es) ++ vectors es) := by
      have shape : body F es (encode F (shortened ms es)) =
          (2 :: (little 2 (header F es).length ++ header F es)) ++
            (lengths F es ++ (encode F (shortened ms es) ++ vectors es)) := by simp [body]
      rw [shape]
      exact drop_exact _ (by simp [little_length]; omega)
    have len : (body F es (encode F (shortened ms es))).length = 3 + (header F es).length +
        4 * es.length + (encode F (shortened ms es)).length + tail (es.map (·.column)) := by
      rw [← vectors_length of]
      simp [body, little_length, lengths_length]; omega
    rw [h]
    simp only [size, binary, if_true, readHeader_body law es _ small, List.length_map,
      Nat.add_sub_cancel, at_, sum]
    congr 1
    omega

/-- `bodies._reference`: where a vector is, in one integer. -/
def reference (start length : Nat) : Nat := start * 2^20 + length

/-- `bodies.references` of a body: each vector with its reference. -/
def references : List Column → List (Bytes × Nat)
  | [] => []
  | c :: cs => (c.name, reference (tail (c :: cs)) c.size) :: references cs

/-- What the SQL expression `bodies.VECTOR` reads from a body through a reference. -/
def follow (data : Bytes) (r : Nat) : Bytes := fromEnd data (r / 2^20) (r % 2^20)

theorem follow_vectors {ms : Members} (es : List Entry) (front : Bytes) (h : ∀ e ∈ es, e.Of ms)
    (small : ∀ e ∈ es, e.column.size < 2^20) :
    (references (es.map (·.column))).map (fun r => (r.1, follow (front ++ vectors es) r.2)) =
      es.map (fun e => (e.column.name, e.data)) := by
  induction es generalizing front with
  | nil => rfl
  | cons e es ih =>
    have here := data_length (h e (List.mem_cons_self _ _))
    have others : ∀ d ∈ es, d.Of ms := fun d m => h d (List.mem_cons_of_mem _ m)
    have bound := small e (List.mem_cons_self _ _)
    have next := ih (front ++ e.data) others (fun d m => small d (List.mem_cons_of_mem _ m))
    rw [List.append_assoc] at next
    simp only [List.map, references, vectors, next]
    congr 2
    have start : reference (tail (e.column :: es.map (·.column))) e.column.size / 2^20 =
        tail (e.column :: es.map (·.column)) := by unfold reference; omega
    have length : reference (tail (e.column :: es.map (·.column))) e.column.size % 2^20 =
        e.column.size := by unfold reference; omega
    rw [follow, start, length, tail, ← vectors_length others, ← here]
    exact fromEnd_middle _ _ _

/-- Every reference that the index holds leads to the bytes of the vector it was made for, whatever
the other attributes of the document are. -/
theorem references_lead_to_vectors {F : Floats} (law : F.Lawful) (schema : List Column) (ms : Members)
    (small : ∀ c ∈ schema, c.size < 2^20) (binary : isBinary (encodeBinary F schema ms) = true) :
    ∃ es cs before, entries ms schema = some es ∧
      readHeader F (encodeBinary F schema ms) = some (cs, before) ∧
      (references cs).map (fun r => (r.1, follow (encodeBinary F schema ms) r.2)) =
        es.map (fun e => (e.column.name, e.data)) := by
  rcases encodeBinary_cases F schema ms with h | ⟨es, found, _, header_, h⟩
  · rw [h, encode_not_binary] at binary; contradiction
  · refine ⟨es, _, _, found, by rw [h]; exact readHeader_body law es _ header_, ?_⟩
    have shape : body F es (encode F (shortened ms es)) = (2 :: (little 2 (header F es).length ++
      (header F es ++ (lengths F es ++ encode F (shortened ms es))))) ++ vectors es := by simp [body]
    rw [h, shape]
    exact follow_vectors es _ (fun e m => (entries_of found e m).1) (fun e m =>
      small _ (entries_of found e m).2)

end Binary

section Converter

/-- Whether a text has another in it, as the operator `in` of Python. -/
def within (word : Bytes) : Bytes → Bool
  | [] => word.isPrefixOf []
  | c :: s => word.isPrefixOf (c :: s) || within word s

/-- The text from the comma before an attribute to the bracket that opens its vector. -/
def opening (c : Column) : Bytes := 44 :: (strText c.name ++ [58, 91])

/-- `bodies.converted(data, vectors, 1)`, which is `bodies.text`; nothing if the body is damaged. -/
def toJson (F : Floats) (data : Bytes) : Option Bytes :=
  if isBinary data then (decode F data).map (encode F) else some data

/-- `bodies.converted(data, vectors, 2)`. -/
def toBinary (F : Floats) (schema : List Column) (data : Bytes) : Bytes :=
  if isBinary data then data
  else if schema.any (fun c => within (opening c) data) then
    match loads F data with
    | none => data
    | some ms =>
      if toJson F (encodeBinary F schema ms) = some data then encodeBinary F schema ms else data
  else data

theorem toBinary_cases (F : Floats) (schema : List Column) (data : Bytes) :
    toBinary F schema data = data ∨ (∃ ms, loads F data = some ms ∧
      toBinary F schema data = encodeBinary F schema ms ∧
      toJson F (encodeBinary F schema ms) = some data) := by
  unfold toBinary
  split; · exact .inl rfl
  split
  · split
    · exact .inl rfl
    · rename_i ms found
      split
      · exact .inr ⟨ms, found, rfl, by assumption⟩
      · exact .inl rfl
  · exact .inl rfl

/-- The way back restores the bytes. It holds for ANY body that is not in format 2, also one that Reef
did not write, with any schema and any reader of numbers. -/
theorem toJson_toBinary (F : Floats) (schema : List Column) (data : Bytes)
    (text : isBinary data = false) : toJson F (toBinary F schema data) = some data := by
  rcases toBinary_cases F schema data with h | ⟨ms, _, h, back⟩
  · simp [h, toJson, text]
  · rw [h, back]

/-- A second run to format 2 changes nothing, whatever the bodies are. -/
theorem toBinary_idempotent (F : Floats) (schema : List Column) (data : Bytes) :
    toBinary F schema (toBinary F schema data) = toBinary F schema data := by
  rcases toBinary_cases F schema data with h | ⟨ms, _, h, back⟩
  · rw [h, h]
  · cases b : isBinary (encodeBinary F schema ms) with
    | true => rw [h]; simp [toBinary, b]
    | false =>
      simp only [toJson, b] at back
      have back : encodeBinary F schema ms = data := by simpa using back
      rw [h, back]; rw [back] at h; exact h

/-- A second run to format 1 changes nothing, whatever the bodies are. -/
theorem toJson_idempotent (F : Floats) (data : Bytes) {text : Bytes} (h : toJson F data = some text) :
    toJson F text = some text := by
  cases b : isBinary data with
  | false => simp [toJson, b] at h; subst h; simp [toJson, b]
  | true =>
    simp only [toJson, b, if_true] at h
    cases d : decode F data with
    | none => simp [d] at h
    | some ms => simp [d] at h; subst h; simp [toJson, encode_not_binary]

/-- To format 1 a body of format 2 becomes exactly the text that Reef would have stored. -/
theorem toJson_encodeBinary {F : Floats} (law : F.Lawful) (schema : List Column) (ms : Members)
    (good : ms.Good) (distinct : Distinct schema) :
    toJson F (encodeBinary F schema ms) = some (encode F ms) := by
  cases b : isBinary (encodeBinary F schema ms) with
  | true => simp [toJson, b, decode_encodeBinary law schema ms good distinct]
  | false =>
    rcases encodeBinary_cases F schema ms with h | ⟨es, _, _, _, h⟩
    · simp [toJson, h, encode_not_binary]
    · rw [h] at b; simp [isBinary, body] at b

/-- The converter never changes what a reader sees. -/
theorem decode_toBinary {F : Floats} (law : F.Lawful) (schema : List Column) (ms : Members)
    (good : ms.Good) (distinct : Distinct schema) :
    decode F (toBinary F schema (encode F ms)) = some ms := by
  rcases toBinary_cases F schema (encode F ms) with h | ⟨ns, found, h, _⟩
  · rw [h, decode_encode law ms good]
  · rw [loads_encode law ms good] at found
    injection found with found
    subst found
    rw [h, decode_encodeBinary law schema ms good distinct]

theorem within_append (word a b : Bytes) : within word (a ++ (word ++ b)) = true := by
  induction a with
  | nil =>
    have pre : word.isPrefixOf (word ++ b) = true := by
      induction word with
      | nil => cases b <;> rfl
      | cons c word ih => simp [List.isPrefixOf, ih]
    show within word (word ++ b) = true
    cases h : word ++ b with
    | nil => rw [h] at pre; simpa [within] using pre
    | cons c s => rw [h] at pre; simp [within, pre]
  | cons c a ih => simp [within, ih]

theorem opening_printed (F : Floats) (ms : Members) (c : Column) (xs : Items)
    (h : ms.get c.name = some (.arr xs)) :
    ∃ a b, printMembers F false ms = a ++ (opening c ++ b) := by
  match ms with
  | .nil => simp [Members.get] at h
  | .cons k v ms =>
    by_cases e : k = c.name
    · simp [Members.get, e] at h
      exact ⟨[], printItems F true xs ++ printMembers F false ms, by
        simp [printMembers, e, h, print, comma, opening]⟩
    · simp [Members.get, e] at h
      obtain ⟨a, b, eq⟩ := opening_printed F ms c xs h
      exact ⟨comma false ++ (strText k ++ (58 :: (print F v ++ a))), b, by simp [printMembers, eq]⟩

/-- The name of the first member, which is `id` in every document that Reef writes. -/
def Members.head : Members → Option Bytes
  | .nil => none
  | .cons k _ _ => some k

/-- The converter gives exactly what a write in format 2 stores, unless the document begins with one
of its vectors. -/
theorem toBinary_encode {F : Floats} (law : F.Lawful) (schema : List Column) (ms : Members)
    (good : ms.Good) (distinct : Distinct schema) (first : ∀ c ∈ schema, ms.head ≠ some c.name) :
    toBinary F schema (encode F ms) = encodeBinary F schema ms := by
  rcases encodeBinary_cases F schema ms with h | ⟨es, found, nonempty, _, _⟩
  · rcases toBinary_cases F schema (encode F ms) with same | ⟨ns, loaded, same, _⟩
    · rw [same, h]
    · rw [loads_encode law ms good] at loaded
      injection loaded with loaded
      rw [same, loaded]
  · have there : schema.any (fun c => within (opening c) (encode F ms)) = true := by
      cases es with
      | nil => contradiction
      | cons e es =>
        have of := (entries_of found e (List.mem_cons_self _ _)).1
        have mem : e.column ∈ schema := (entries_of found e (List.mem_cons_self _ _)).2
        obtain ⟨xs, shape⟩ := (unpack_pack of.2).2.2
        have got := of.1
        rw [shape] at got
        refine List.any_eq_true.mpr ⟨e.column, mem, ?_⟩
        match ms, got, first with
        | .nil, got, _ => simp [Members.get] at got
        | .cons k v ms, got, first =>
          have other : k ≠ e.column.name := by
            intro same; exact first _ mem (by simp [Members.head, same])
          simp [Members.get, other] at got
          obtain ⟨a, b, eq⟩ := opening_printed F ms e.column xs got
          have shape : encode F (.cons k v ms) =
              (123 :: (strText k ++ (58 :: (print F v ++ a)))) ++ (opening e.column ++ b) := by
            simp [encode, print, printMembers, comma, eq]
          rw [shape]
          exact within_append _ _ _
    simp [toBinary, encode_not_binary, there, loads_encode law ms good,
      toJson_encodeBinary law schema ms good distinct]

/-- From format 2 to format 1 and back restores the bytes too, under the same condition. -/
theorem toBinary_toJson {F : Floats} (law : F.Lawful) (schema : List Column) (ms : Members)
    (good : ms.Good) (distinct : Distinct schema) (first : ∀ c ∈ schema, ms.head ≠ some c.name) :
    (toJson F (encodeBinary F schema ms)).map (toBinary F schema) =
      some (encodeBinary F schema ms) := by
  simp [toJson_encodeBinary law schema ms good distinct, toBinary_encode law schema ms good distinct first]

end Converter

section Satisfiable

/-- A way to write doubles that keeps the law, so that no theorem speaks of nothing. -/
def plain : Floats where
  text b := digits b ++ [46]
  read s := readNat (s.take (s.length - 1))

theorem plain_lawful : plain.Lawful where
  read_text b _ := by
    have : (digits b ++ [46]).length - 1 = (digits b).length := by simp
    simp only [plain, this, take_append, readNat_digits]
  marked b _ := List.any_eq_true.mpr ⟨46, mem_append.mpr (.inr (by simp)), by decide⟩
  chars b _ c mem := by
    rcases mem_append.mp mem with h | h
    · exact (digit_numeric (digits_digit b c h)).1
    · simp at h; subst h; decide

end Satisfiable

end Bodies

namespace Bodies.Driver

def showHex (s : Bytes) : String :=
  String.mk (s.bind fun c => [Char.ofNat (hex (c / 16)), Char.ofNat (hex (c % 16))])

def pairs : List Char → Bytes
  | a :: b :: r => (16 * unhex a.toNat + unhex b.toNat) :: pairs r
  | _ => []

def readHex (s : String) : Bytes := pairs s.toList

def fields (s : String) (sep : String) : List String := if s.isEmpty then [] else s.splitOn sep

def kindNamed (s : String) : Kind := (kindOf (s.toList.map Char.toNat)).getD .i8

def readSchema (s : String) : List Column :=
  (fields s ",").filterMap fun one => match one.splitOn ":" with
    | [name, kind, dims] => some ⟨readHex name, kindNamed kind, dims.toNat!⟩
    | _ => none

/-- The table of number texts that a case brings along, as the model's way to write doubles. -/
def readFloats (s : String) : Floats :=
  let table := (fields s ",").filterMap fun one => match one.splitOn ":" with
    | [bits, text] => some (bits.toNat!, readHex text)
    | _ => none
  { text := fun b => ((table.find? (·.1 = b)).map (·.2)).getD [63]
    read := fun t => (table.find? (·.2 = t)).map (·.1) }

mutual
partial def readValue : List String → Json × List String
  | [] => (.null, [])
  | t :: ts =>
    let rest := t.drop 1
    match t.get 0 with
    | 't' => (.bool true, ts)
    | 'f' => (.bool false, ts)
    | 'i' => (.int rest.toInt!, ts)
    | 'd' => (.float rest.toNat!, ts)
    | 's' => (.str (readHex rest), ts)
    | 'a' => let (xs, ts) := readItems rest.toNat! ts; (.arr xs, ts)
    | 'o' => let (ms, ts) := readMembers rest.toNat! ts; (.obj ms, ts)
    | _ => (.null, ts)
partial def readItems : Nat → List String → Items × List String
  | 0, ts => (.nil, ts)
  | n + 1, ts =>
    let (x, ts) := readValue ts
    let (xs, ts) := readItems n ts
    (.cons x xs, ts)
partial def readMembers : Nat → List String → Members × List String
  | 0, ts => (.nil, ts)
  | _, [] => (.nil, [])
  | n + 1, k :: ts =>
    let (v, ts) := readValue ts
    let (ms, ts) := readMembers n ts
    (.cons (readHex (k.drop 1)) v ms, ts)
end

def Items.count : Items → Nat
  | .nil => 0
  | .cons _ xs => Items.count xs + 1

def Members.count : Members → Nat
  | .nil => 0
  | .cons _ _ ms => Members.count ms + 1

mutual
partial def showValue : Json → List String
  | .null => ["n"]
  | .bool b => [if b then "t" else "f"]
  | .int n => [s!"i{n}"]
  | .float b => [s!"d{b}"]
  | .str s => ["s" ++ showHex s]
  | .arr xs => s!"a{Items.count xs}" :: showItems xs
  | .obj ms => s!"o{Members.count ms}" :: showMembers ms
partial def showItems : Items → List String
  | .nil => []
  | .cons x xs => showValue x ++ showItems xs
partial def showMembers : Members → List String
  | .nil => []
  | .cons k v ms => ("s" ++ showHex k) :: (showValue v ++ showMembers ms)
end

def showDocument : Option Members → String
  | none => "-"
  | some ms => " ".intercalate (showValue (.obj ms))

def showOption (s : Option String) : String := s.getD "-"

def showReferences (F : Floats) (data : Bytes) : String :=
  if isBinary data then match readHeader F data with
    | none => "-"
    | some (cs, _) => ",".intercalate ((references cs).map fun r =>
        s!"{showHex r.1}:{r.2}:{showHex (follow data r.2)}")
  else ""

def answer (line : String) : String :=
  match line.splitOn "|" with
  | ["document", schema, floats, tokens] =>
    let F := readFloats floats
    let schema := readSchema schema
    match (readValue (tokens.splitOn " ")).1 with
    | .obj ms =>
      let text := encode F ms
      let binary := encodeBinary F schema ms
      "|".intercalate [showHex text, showHex binary, showOption ((size F binary).map toString),
        showDocument (decode F text), showDocument (decode F binary),
        showHex (toBinary F schema text), showOption ((toJson F binary).map showHex),
        showReferences F binary]
    | _ => "?"
  | ["text", schema, floats, data] =>
    let F := readFloats floats
    let converted := toBinary F (readSchema schema) (readHex data)
    "|".intercalate [showHex converted, showOption ((toJson F converted).map showHex)]
  | ["narrow", kind, bits] =>
    ",".intercalate ((bits.splitOn ",").map fun b =>
      showOption ((narrow (kindNamed kind) (.float b.toNat!)).map toString))
  | ["widen", kind, patterns] =>
    ",".intercalate ((patterns.splitOn ",").map fun p =>
      let v := widen (kindNamed kind) p.toNat!
      let back := narrow (kindNamed kind) v
      " ".intercalate (showValue v ++ [showOption (back.map toString)]))
  | _ => "?"

end Bodies.Driver

def main (paths : List String) : IO Unit := do
  for path in paths do
    for line in ← IO.FS.lines path do
      IO.println (Bodies.Driver.answer line)
