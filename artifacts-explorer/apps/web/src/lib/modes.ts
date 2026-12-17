import { createArtifactsClient, type ArtifactsTransport } from "@cloudflare/artifacts";
import { createMockArtifactsTransport } from "@cloudflare/artifacts/mock";
import { FIXTURE_NAMESPACE, fixtureRepos } from "../../shared/fixtures";
import { recordRequest } from "./request-log";

export type ModeId = "browser" | "worker" | "live";

export interface ModeInfo {
  id: ModeId;
  label: string;
  summary: string;
}

export const modes: readonly ModeInfo[] = [
  {
    id: "browser",
    label: "Browser fixture",
    summary: "The SDK's mock transport runs in this tab. No server, no account.",
  },
  {
    id: "worker",
    label: "Worker fixture",
    summary: "The same mock data, served by createArtifactsHandler in the Worker with a read-only authorize policy.",
  },
  {
    id: "live",
    label: "Bound repository",
    summary: "The Worker's ARTIFACTS binding at /api/artifacts. Closed until Cloudflare Access is configured.",
  },
];

export const isModeId = (value: unknown): value is ModeId =>
  value === "browser" || value === "worker" || value === "live";

/** Wraps a transport so each call shows in the request log. */
function loggedTransport(transport: ArtifactsTransport): ArtifactsTransport {
  return {
    ...transport,
    getRawUrl: transport.getRawUrl?.bind(transport),
    resetSession: transport.resetSession?.bind(transport),
    async request<T>(req: Parameters<ArtifactsTransport["request"]>[0]) {
      const started = performance.now();
      const path = `/artifacts${req.path}`;
      try {
        const response = await transport.request<T>(req);
        recordRequest({ source: "Browser mock", method: req.method, path, status: 200, durationMs: performance.now() - started });
        return response;
      } catch (error) {
        const status = typeof (error as { status?: unknown }).status === "number" ? (error as { status: number }).status : null;
        recordRequest({
          source: "Browser mock",
          method: req.method,
          path,
          status,
          message: error instanceof Error ? error.message : String(error),
          durationMs: performance.now() - started,
        });
        throw error;
      }
    },
  };
}

/** One client for the whole tab, created once so its caches survive re-renders. */
export const browserFixtureClient = createArtifactsClient({
  transport: loggedTransport(createMockArtifactsTransport({ repos: fixtureRepos, latencyMs: 60 })),
});

export const FIXTURE_BASE_URL = "/api/fixture/artifacts";
export const LIVE_BASE_URL = "/api/artifacts";
export { FIXTURE_NAMESPACE };
