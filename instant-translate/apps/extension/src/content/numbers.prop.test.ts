/** Property tests (tear) for sharing translations between text that differs only in numbers. */
import assert from "node:assert/strict"
import { gen, property } from "@anomaly/tear/pbt"
import { propTest } from "@anomaly/tear/pbt/node"
import { adapt, template } from "./numbers"

const number = gen.oneOf(gen.int({ min: 0, max: 999 }).map(String), gen.constantFrom("1.299", "4,5", "12:30", "0"))
const words = gen.constantFrom("Nur noch", "Stück", "von", "Sternen", "<g1>", "</g1>", "Bewertungen", "(", ")")
const sourceGen = gen.array(gen.oneOf(number, words), { minLength: 1, maxLength: 8 }).map((parts) => parts.join(" "))

propTest(
  "a shared translation gets exactly the new numbers, or is turned down",
  property(sourceGen, gen.array(number, { minLength: 0, maxLength: 8 }), (source, replacements) => {
    const { key, numbers } = template(source)
    const to = numbers.map((n, i) => replacements[i] ?? n)
    // A translation that keeps the numbers and placeholders, in another word order.
    const translation = `EN ${source.split(" ").reverse().join(" ")}`
    const adapted = adapt(translation, numbers, to)
    if (adapted === null) {
      assert.ok(new Set(numbers).size !== numbers.length || !numbers.every((n, i) => n === to[i]), "turned down only when it must be")
      return
    }
    const again = template(adapted)
    assert.deepEqual([...again.numbers].sort(), [...to].sort(), "exactly the new numbers")
    const unique = (list: string[]) => new Set(list).size === list.length
    // Text that repeats a number is keyed by itself, so it only shares with identical text.
    if (unique(to) && unique(numbers)) assert.equal(again.key, template(translation).key, "nothing but the numbers changed")
    if (!unique(numbers)) assert.equal(key, "\u0000" + source)
    const others = numbers.map((_, i) => String(1000 + i))
    let i = 0
    const other = source.split(/(<\/?g\d+>)/).map((p) => (p.startsWith("<") ? p : p.replace(/\d+(?:[.,:]\d+)*/g, () => others[i++]!))).join("")
    if (unique(numbers)) assert.equal(template(other).key, key, "same text with other numbers shares the key")
  }),
)
