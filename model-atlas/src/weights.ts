import type { Inventory, Tensor } from "./safetensors.ts";

export const tileSize = 32;
const widths = new Map([["F32", 4], ["F16", 2], ["BF16", 2]]);

export function canReadMatrix(tensor: Tensor) {
  return tensor.shape.length === 2 && tensor.shape.every(size => size > 0) && widths.has(tensor.dtype);
}

export async function readTile(file: Blob, inventory: Inventory, name: string, row: number, column: number) {
  const tensor = inventory.tensors.find(item => item.name === name);
  if (!tensor || !canReadMatrix(tensor)) throw new Error("This tensor has no supported matrix layout.");
  const [height, width] = tensor.shape;
  if (![row, column].every(Number.isSafeInteger) || row < 0 || column < 0 || row >= height || column >= width) {
    throw new Error("The requested cell is outside the matrix.");
  }

  const bytes = widths.get(tensor.dtype)!;
  const rows = Math.min(tileSize, height - row);
  const columns = Math.min(tileSize, width - column);
  const offset = inventory.headerBytes + tensor.start + (row * width + column) * bytes;
  const stride = width * bytes;
  const end = offset + (rows - 1) * stride + columns * bytes;
  if (!Number.isSafeInteger(end) || end > inventory.headerBytes + tensor.end || end > file.size) {
    throw new Error("The tile extends outside the tensor payload.");
  }
  const lines = [];
  if (width === columns) {
    const data = await file.slice(offset, end).arrayBuffer();
    for (let i = 0; i < rows; i++) lines.push(new DataView(data, i * stride, stride));
  } else {
    for (let i = 0; i < rows; i++) {
      const start = offset + i * stride;
      lines.push(new DataView(await file.slice(start, start + columns * bytes).arrayBuffer()));
    }
  }

  const scratch = new DataView(new ArrayBuffer(4));
  const values = lines.flatMap(line => Array.from({ length: columns }, (_, x) => {
    const position = x * bytes;
    const hex = Array.from({ length: bytes }, (_, i) =>
      line.getUint8(position + i).toString(16).padStart(2, "0")).join(" ");
    if (tensor.dtype === "F32") return { value: line.getFloat32(position, true), hex };
    const bits = line.getUint16(position, true);
    if (tensor.dtype === "BF16") {
      scratch.setUint32(0, bits << 16);
      return { value: scratch.getFloat32(0), hex };
    }
    const sign = bits & 0x8000 ? -1 : 1;
    const exponent = (bits >> 10) & 31;
    const fraction = bits & 1023;
    const value = exponent === 31 ? (fraction ? NaN : sign * Infinity)
      : exponent === 0 ? sign * fraction * 2 ** -24
      : sign * (1 + fraction / 1024) * 2 ** (exponent - 15);
    return { value, hex };
  }));
  return { row, column, rows, columns, offset, stride, bytes, values };
}

export type Tile = Awaited<ReturnType<typeof readTile>>;
export type TileRequest = { id: string; name: string; row: number; column: number };
