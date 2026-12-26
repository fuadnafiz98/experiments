import { join, resolve } from "node:path";

// The paths are runtime locations, so keep the bundler from tracing them.
export const root = resolve(/* turbopackIgnore: true */ process.env.MCPFS_PLAYGROUND_ROOT?.trim() || process.cwd());
export const mountPoint = resolve(/* turbopackIgnore: true */ process.env.MCPFS_MOUNT?.trim() || join(/* turbopackIgnore: true */ root, ".mount", "mcp"));
export const driver = resolve(/* turbopackIgnore: true */ process.env.MCPFS_FUSEFS?.trim() || join(/* turbopackIgnore: true */ root, "mcpfs", "target", "release", "mcpfs-fusefs"));
export const cacheDir = join(/* turbopackIgnore: true */ root, ".cache");
export const python = process.env.MCPFS_PYTHON?.trim() || "python3";
