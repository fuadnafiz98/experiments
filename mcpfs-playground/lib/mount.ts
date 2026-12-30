import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { driver, mountPoint, python, root } from "./paths";

/** Mount sizes that fit in one mcpfs catalog (64 MiB). Scale 3 and above exceed it. */
export const mountScales = [1, 2] as const;
export type Scale = number;

type State = { child: ChildProcess | null; scale: Scale | null; starting: Promise<void> | null; error: string };
const globalState = globalThis as typeof globalThis & { __mcpfsMount?: State };
const state: State = globalState.__mcpfsMount ??= { child: null, scale: null, starting: null, error: "" };

export function isMounted(path = mountPoint) {
  return spawnSync("mountpoint", ["-q", path]).status === 0;
}

export function mountStatus() {
  const mounted = isMounted();
  return {
    driverReady: existsSync(driver),
    mounted,
    scale: mounted ? state.scale ?? detectScale() : null,
    starting: state.starting !== null,
    error: state.error,
    path: mountPoint,
  };
}

/** A mount started outside the app (npm run mount) still has a regional copy when scale is 2. */
function detectScale(): Scale {
  return existsSync(join(mountPoint, "payments-eu")) ? 2 : 1;
}

export async function startMount(scale: Scale) {
  if (!mountScales.includes(scale as 1 | 2)) throw new Error("Choose a catalog size of one or two regions.");
  if (state.starting) return state.starting;
  if (isMounted() && (state.scale ?? detectScale()) === scale) return;
  if (!existsSync(driver)) throw new Error("mcpfs is not built yet. Run npm run setup first.");
  state.starting = (async () => {
    state.error = "";
    await stopMount();
    // A mount whose process died leaves a dead endpoint ("socket is not connected"). Detach it.
    spawnSync("fusermount3", ["-uz", "--", mountPoint], { stdio: "ignore" });
    await mkdir(mountPoint, { recursive: true });
    const child = spawn(python, ["-I", join(root, "catalog", "mount.py"), mountPoint, "--scale", String(scale)], {
      stdio: ["ignore", "ignore", "pipe"],
    });
    let stderr = "";
    child.stderr?.on("data", (chunk: Buffer) => { stderr = (stderr + chunk.toString()).slice(-4000); });
    state.child = child;
    child.once("exit", () => {
      if (state.child === child) state.child = null;
    });
    const deadline = Date.now() + 60_000;
    while (Date.now() < deadline) {
      if (isMounted()) {
        state.scale = scale;
        return;
      }
      if (child.exitCode !== null) break;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    child.kill("SIGTERM");
    state.error = stderr.trim().split("\n").at(-1) || "The mount did not become ready.";
    throw new Error(state.error);
  })().finally(() => { state.starting = null; });
  return state.starting;
}

export async function stopMount() {
  if (isMounted()) spawnSync("fusermount3", ["-u", "--", mountPoint]);
  const child = state.child;
  if (child && child.exitCode === null) {
    child.kill("SIGTERM");
    await new Promise(resolve => child.once("exit", resolve));
  }
  state.child = null;
  state.scale = null;
}
