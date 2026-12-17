import { ArtifactsLayout, type ArtifactsLocation } from "./kumo/artifacts/artifacts";
import { ArtifactsProvider as KumoArtifactsProvider } from "./kumo/artifacts/artifacts-context";
import { ArtifactsRepoBrowser } from "./kumo/artifacts/artifacts-repo-browser";
import { useRepositoryLoaders } from "../lib/loaders";

interface RepositoryBrowserProps {
  namespace: string;
  repo: string;
  /** Where the block opens. Defaults to the repository's files. */
  initialLocation?: ArtifactsLocation | null;
  rawUrls: boolean;
  onLocationChange?: (location: ArtifactsLocation | null) => void;
}

/**
 * The Kumo Artifacts block for one repository. Read-only: no create, fork,
 * delete or token callbacks are passed, so the block shows no write actions.
 * Must render inside the SDK's ArtifactsProvider.
 */
export function RepositoryBrowser({ namespace, repo, initialLocation, rawUrls, onLocationChange }: RepositoryBrowserProps) {
  const loaders = useRepositoryLoaders({ namespace, rawUrls });
  return (
    // `isolate` gives the block's popups their own stacking context inside the page.
    <div className="isolate h-full min-h-0">
      <KumoArtifactsProvider
        props={{
          ...loaders,
          namespace,
          className: "h-full",
          defaultLocation: initialLocation?.repo === repo ? initialLocation : { repo },
          onLocationChange,
        }}
      >
        <ArtifactsLayout repository={<ArtifactsRepoBrowser back={false} />} />
      </KumoArtifactsProvider>
    </div>
  );
}
