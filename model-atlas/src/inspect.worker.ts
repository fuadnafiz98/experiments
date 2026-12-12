import { inspectCheckpoint } from "./safetensors.ts";

self.addEventListener("message", async ({ data }: MessageEvent<File>) => {
  try {
    self.postMessage({ inventory: await inspectCheckpoint(data) });
  } catch (error) {
    self.postMessage({ error: error instanceof Error ? error.message : "The file could not be read." });
  }
});
