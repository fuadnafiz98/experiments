import assert from "node:assert/strict";
import { test } from "node:test";
import { inspectCheckpoint } from "./safetensors.ts";

function header(json: string) {
  const length = new ArrayBuffer(8);
  new DataView(length).setBigUint64(0, BigInt(new TextEncoder().encode(json).length), true);
  return new Blob([length, json]);
}

test("maps 30 GB with only two header reads", async () => {
  const prefix = header('{"weights":{"dtype":"F16","shape":[15000000000],"data_offsets":[0,30000000000]}}');
  const reads: number[][] = [];
  class SparseCheckpoint extends Blob {
    get size() { return prefix.size + 30_000_000_000; }
    slice(start = 0, end = this.size) {
      assert.ok(end <= prefix.size);
      reads.push([start, end]);
      return prefix.slice(start, end);
    }
  }
  const result = await inspectCheckpoint(new SparseCheckpoint());
  assert.equal(result.payloadBytes, 30_000_000_000);
  assert.deepEqual(reads, [[0, 8], [8, prefix.size]]);
});

test("supports a scalar, an empty tensor and escaped names", async () => {
  const prefix = header(JSON.stringify({
    'a"{:': { dtype: "F32", shape: [], data_offsets: [0, 4] },
    empty: { dtype: "F32", shape: [0, 12], data_offsets: [0, 0] },
  }));
  const result = await inspectCheckpoint(new Blob([prefix, new Uint8Array(4)]));
  assert.deepEqual(result.tensors.map(tensor => tensor.name), ["empty", 'a"{:']);
});

test("rejects duplicate keys, invalid ranges, inconsistent shapes and truncated headers", async () => {
  await assert.rejects(inspectCheckpoint(header('{"a":{},"\\u0061":{}}')), /duplicate key/);
  await assert.rejects(inspectCheckpoint(header('{"a":{"dtype":"F32","shape":[1],"data_offsets":[0,4]}}')), /outside/);
  await assert.rejects(inspectCheckpoint(header('{"a":{"dtype":"F32","shape":[1],"data_offsets":[0,0]}}')), /disagree/);
  await assert.rejects(inspectCheckpoint(header("{}").slice(0, 9)), /header length/);
  const prefix = header('{"a":{"dtype":"U8","shape":[1],"data_offsets":[1,2]}}');
  await assert.rejects(inspectCheckpoint(new Blob([prefix, new Uint8Array(2)])), /gap or overlap/);
});

test("reads exact fixture values and clips matrix tiles", async () => {
  const { readFile } = await import("node:fs/promises");
  const { readTile } = await import("./weights.ts");
  const file = new Blob([await readFile(new URL("../fixtures/tiny-demo.safetensors", import.meta.url))]);
  const inventory = await inspectCheckpoint(file);
  const name = "block.0.attn.qkv.weight";
  const tile = await readTile(file, inventory, name, 0, 0);
  assert.equal(tile.values.length, 192);
  assert.deepEqual(tile.values[3 * tile.columns + 5], { value: -0.14696428179740906, hex: "ce 7d 16 be" });
  assert.equal(tile.offset + 3 * tile.stride + 5 * tile.bytes, 1204);
  const edge = await readTile(file, inventory, name, 23, 7);
  assert.equal(edge.values.length, 1);
  await assert.rejects(readTile(file, inventory, name, 24, 0), /outside/);
});

test("decodes IEEE half and bfloat16 edge values", async () => {
  const { readTile } = await import("./weights.ts");
  for (const [dtype, one, infinity, subnormal] of [
    ["F16", 0x3c00, 0x7c00, 2 ** -24],
    ["BF16", 0x3f80, 0x7f80, 2 ** -133],
  ] as const) {
    const data = new ArrayBuffer(10);
    [0x8000, 1, one | 0x8000, infinity, infinity | 1].forEach((bits, i) =>
      new DataView(data).setUint16(i * 2, bits, true));
    const file = new Blob([data]);
    const inventory = { headerBytes: 0, payloadBytes: 10, tensors: [{ name: "test", dtype, shape: [1, 5], start: 0, end: 10 }] };
    const tile = await readTile(file, inventory, "test", 0, 0);
    assert.deepEqual(tile.values.map(cell => cell.value), [-0, subnormal, -1, Infinity, NaN]);
  }
});
