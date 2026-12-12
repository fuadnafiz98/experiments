export type Tensor = {
  name: string;
  dtype: string;
  shape: number[];
  start: number;
  end: number;
};

export type Inventory = {
  tensors: Tensor[];
  headerBytes: number;
  payloadBytes: number;
};

const maxHeaderBytes = 16 * 1024 * 1024;
const bitsByType = new Map(Object.entries({
  BOOL: 8, U8: 8, I8: 8, F8_E4M3: 8, F8_E5M2: 8,
  I16: 16, U16: 16, F16: 16, BF16: 16,
  I32: 32, U32: 32, F32: 32, I64: 64, U64: 64, F64: 64,
}));

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isSize(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

function checkUniqueKeys(json: string) {
  // JSON.parse has already checked syntax. Match complete strings so braces
  // inside tensor names are ignored and escaped key aliases compare equally.
  const scopes: Set<string>[] = [];
  for (const match of json.matchAll(/"(?:[^"\\]|\\[\s\S])*"\s*:?|[{}]/g)) {
    const token = match[0];
    if (token === "{") scopes.push(new Set());
    else if (token === "}") scopes.pop();
    else if (token.endsWith(":")) {
      const key: string = JSON.parse(token.slice(0, -1));
      const scope = scopes.at(-1)!;
      if (scope.has(key)) throw new Error("The header contains a duplicate key.");
      scope.add(key);
    }
  }
}

export async function inspectCheckpoint(file: Blob): Promise<Inventory> {
  if (!isSize(file.size) || file.size < 8) throw new Error("The file is missing its length prefix.");
  const prefix = await file.slice(0, 8).arrayBuffer();
  const length = new DataView(prefix).getBigUint64(0, true);
  if (!length || length > BigInt(maxHeaderBytes) || length > BigInt(file.size - 8)) {
    throw new Error("The header length is invalid or exceeds 16 MiB.");
  }

  const headerBytes = 8 + Number(length);
  const bytes = await file.slice(8, headerBytes).arrayBuffer();
  if (new Uint8Array(bytes)[0] !== 123) throw new Error("The header must start with a JSON object.");
  const json = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  const header: unknown = JSON.parse(json);
  if (!isRecord(header)) throw new Error("The header must be a JSON object.");
  checkUniqueKeys(json);

  const payloadBytes = file.size - headerBytes;
  const tensors: Tensor[] = [];
  for (const [name, entry] of Object.entries(header)) {
    if (name === "__metadata__") {
      if (!isRecord(entry) || Object.values(entry).some(value => typeof value !== "string")) {
        throw new Error("Checkpoint metadata must contain string values.");
      }
      continue;
    }
    if (!isRecord(entry) || typeof entry.dtype !== "string" ||
        !Array.isArray(entry.shape) || !entry.shape.every(isSize) ||
        !Array.isArray(entry.data_offsets) || entry.data_offsets.length !== 2 ||
        !entry.data_offsets.every(isSize)) {
      throw new Error("The header contains an invalid tensor descriptor.");
    }
    const [start, end] = entry.data_offsets;
    if (start > end || end > payloadBytes) throw new Error("A tensor range extends outside the payload.");
    const bits = bitsByType.get(entry.dtype);
    if (bits !== undefined) {
      // Cap the intermediate product while preserving legal zero-sized tensors.
      const elements = entry.shape.includes(0) ? 0n : entry.shape.reduce<bigint>(
        (count, dimension) => count > BigInt(payloadBytes) ? count : count * BigInt(dimension), 1n,
      );
      if (elements * BigInt(bits) !== BigInt(end - start) * 8n) {
        throw new Error("A tensor's shape and data type disagree with its byte range.");
      }
    }
    tensors.push({ name, dtype: entry.dtype, shape: entry.shape, start, end });
  }

  tensors.sort((a, b) => a.start - b.start || a.end - b.end);
  let cursor = 0;
  for (const tensor of tensors) {
    if (tensor.start !== cursor) throw new Error("The tensor ranges contain a gap or overlap.");
    cursor = tensor.end;
  }
  if (cursor !== payloadBytes) throw new Error("Some payload bytes are outside the tensor ranges.");
  return { tensors, headerBytes, payloadBytes };
}
