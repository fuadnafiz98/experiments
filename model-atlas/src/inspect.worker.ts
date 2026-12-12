import { inspectCheckpoint, type Inventory } from "./safetensors.ts";
import { readTile, type TileRequest } from "./weights.ts";

let source: { file: File; inventory: Inventory } | undefined;

self.addEventListener("message", async ({ data }: MessageEvent<File | TileRequest>) => {
  if (data instanceof File) {
    try {
      source = { file: data, inventory: await inspectCheckpoint(data) };
      self.postMessage({ inventory: source.inventory });
    } catch (error) {
      self.postMessage({ error: error instanceof Error ? error.message : "The file could not be read." });
    }
    return;
  }
  pending = data;
  void processTiles();
});

let pending: TileRequest | undefined;
let reading = false;

async function processTiles() {
  if (reading) return;
  reading = true;
  try {
    while (pending) {
      const request = pending;
      pending = undefined;
      try {
        if (!source) throw new Error("Open a checkpoint first.");
        const tile = await readTile(source.file, source.inventory, request.name, request.row, request.column, request.singleRow, request.landscape);
        self.postMessage({ id: request.id, tile });
      } catch (error) {
        self.postMessage({ id: request.id, error: error instanceof Error ? error.message : "The tile could not be read." });
      }
    }
  } finally {
    reading = false;
  }
}
