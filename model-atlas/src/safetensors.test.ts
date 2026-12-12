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
