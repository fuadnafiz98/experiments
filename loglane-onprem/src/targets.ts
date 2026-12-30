import { createHash, createHmac } from "node:crypto";
import { mkdir, open, readFile, rename, stat } from "node:fs/promises";
import { dirname, join } from "node:path";

/** Where archived days are kept. `get` and `size` answer null for what is not there, and fail when they cannot tell. */
export type Target = {
  put(key: string, body: Buffer): Promise<void>;
  get(key: string): Promise<Buffer | null>;
  size(key: string): Promise<number | null>;
};
export type S3Options = { endpoint: string; bucket: string; prefix: string; region: string; accessKeyId: string; secretAccessKey: string };

const ATTEMPTS = 4;
const TIMEOUT_MS = 120_000;

export const sha256 = (body: Buffer | string) => createHash("sha256").update(body).digest("hex");
const hmac = (key: Buffer | string, text: string) => createHmac("sha256", key).update(text).digest();
const encode = (path: string) => path.split("/").map((part) => encodeURIComponent(part).replace(/[!'()*]/g, (char) => `%${char.charCodeAt(0).toString(16).toUpperCase()}`)).join("/");
const missing = (error: unknown) => (error as NodeJS.ErrnoException).code === "ENOENT";

/** A folder, for example a network share. A file appears under its name only once it is complete and on disk. */
export function folderTarget(root: string): Target {
  return {
    async put(key, body) {
      await stat(root);
      const path = join(root, key);
      await mkdir(dirname(path), { recursive: true });
      const file = await open(`${path}.partial`, "w");
      try {
        await file.writeFile(body);
        await file.sync();
      } finally {
        await file.close();
      }
      await rename(`${path}.partial`, path);
    },
    async get(key) {
      await stat(root);
      return readFile(join(root, key)).catch((error) => (missing(error) ? null : Promise.reject(error)));
    },
    async size(key) {
      await stat(root);
      return stat(join(root, key)).then((found) => found.size, (error) => (missing(error) ? null : Promise.reject(error)));
    },
  };
}

/** The headers of AWS Signature Version 4 for a request without a query. */
export function sign(method: string, url: URL, body: Buffer | string, options: Pick<S3Options, "region" | "accessKeyId" | "secretAccessKey">, now: Date): Record<string, string> {
  const time = now.toISOString().replace(/[-:]|\.\d{3}/g, "");
  const scope = `${time.slice(0, 8)}/${options.region}/s3/aws4_request`;
  const hash = sha256(body);
  const signed = "host;x-amz-content-sha256;x-amz-date";
  const canonical = [method, url.pathname, "", `host:${url.host}`, `x-amz-content-sha256:${hash}`, `x-amz-date:${time}`, "", signed, hash].join("\n");
  const key = ["s3", "aws4_request"].reduce<Buffer>((parent, part) => hmac(parent, part), hmac(hmac(`AWS4${options.secretAccessKey}`, time.slice(0, 8)), options.region));
  const signature = hmac(key, ["AWS4-HMAC-SHA256", time, scope, sha256(canonical)].join("\n")).toString("hex");
  return { "x-amz-content-sha256": hash, "x-amz-date": time, authorization: `AWS4-HMAC-SHA256 Credential=${options.accessKeyId}/${scope}, SignedHeaders=${signed}, Signature=${signature}` };
}

/** An S3-compatible bucket. Each file is one signed request, and the server checks the content's hash before it accepts it. */
export function s3Target(options: S3Options): Target {
  const address = (key: string) => new URL(`${options.endpoint}/${encode([options.bucket, options.prefix, key].filter(Boolean).join("/"))}`);
  async function send(method: "PUT" | "GET" | "HEAD", key: string, body: Buffer | null): Promise<Response> {
    for (let attempt = 1; ; attempt++) {
      try {
        const url = address(key);
        const headers = sign(method, url, body ?? "", options, new Date());
        const response = await fetch(url, { method, headers, body: body ? new Uint8Array(body) : undefined, redirect: "error", signal: AbortSignal.timeout(TIMEOUT_MS) });
        if (response.ok || response.status === 404) return response;
        const reason = `${method} ${url.host}${url.pathname} answered ${response.status}: ${(await response.text()).slice(0, 300)}`;
        if (response.status < 500 && response.status !== 429) throw Object.assign(new Error(reason), { final: true });
        throw new Error(reason);
      } catch (error) {
        if ((error as { final?: boolean }).final || attempt === ATTEMPTS) throw error;
        await new Promise((resolve) => setTimeout(resolve, 500 * 2 ** attempt));
      }
    }
  }
  return {
    async put(key, body) {
      const response = await send("PUT", key, body);
      if (!response.ok) throw new Error(`The bucket ${options.bucket} was not found: ${(await response.text()).slice(0, 300)}`);
      await response.arrayBuffer();
    },
    async get(key) {
      const response = await send("GET", key, null);
      if (response.ok) return Buffer.from(await response.arrayBuffer());
      const reason = await response.text();
      if (reason.includes("NoSuchBucket")) throw new Error(`The bucket ${options.bucket} was not found`);
      return null;
    },
    async size(key) {
      const response = await send("HEAD", key, null);
      return response.ok ? Number(response.headers.get("content-length")) : null;
    },
  };
}
