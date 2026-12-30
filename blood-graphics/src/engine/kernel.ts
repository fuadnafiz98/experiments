export type Block = { at: number; count: number }

type Exports = Record<string, (...values: number[]) => number> & { memory: WebAssembly.Memory }

export class Kernel {
  private exports: Exports
  spent = 0

  constructor(instance: WebAssembly.Instance) {
    this.exports = instance.exports as unknown as Exports
    this.exports.__wasm_call_ctors?.()
  }

  static async load(module: WebAssembly.Module) {
    return new Kernel(await WebAssembly.instantiate(module, {}))
  }

  reserve(count: number, bytes = 4): Block {
    const at = this.exports.blood_alloc(count * bytes, 16) >>> 0
    if (!at) throw new Error("The simulation ran out of memory")
    const block = { at, count }
    new Uint8Array(this.exports.memory.buffer, at, count * bytes).fill(0)
    return block
  }

  call(name: string, ...values: (number | Block)[]) {
    const start = performance.now()
    const flat: number[] = []
    for (const value of values) {
      if (typeof value === "number") flat.push(value)
      else flat.push(value.at, value.count)
    }
    const result = this.exports["blood_graphics_" + name](...flat)
    this.spent += performance.now() - start
    return result
  }

  floats(block: Block, count = block.count) {
    return new Float32Array(this.exports.memory.buffer, block.at, count)
  }

  words(block: Block, count = block.count) {
    return new Uint32Array(this.exports.memory.buffer, block.at, count)
  }

  doubles(block: Block, count = block.count) {
    return new Float64Array(this.exports.memory.buffer, block.at, count)
  }

  bytes(block: Block, count = block.count) {
    return new Uint8Array(this.exports.memory.buffer, block.at, count)
  }

  halves(block: Block, count = block.count) {
    return new Uint16Array(this.exports.memory.buffer, block.at, count * 2)
  }
}
