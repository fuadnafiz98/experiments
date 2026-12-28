/** Starts the background maintenance when the server starts. Next.js calls this function once. */
export async function register(): Promise<void> {
  if (process.env.NEXT_RUNTIME !== "nodejs") return;
  const { startMaintenance } = await import("./lib/maintenance");
  startMaintenance();
}
