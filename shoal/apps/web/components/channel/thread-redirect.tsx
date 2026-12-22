"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { getThread } from "../../lib/api";
import type { Id } from "../../lib/contract";
import { channelHref } from "../format";
import { PageHeader } from "../page-header";
import { ErrorState, LoadingRows } from "../states";
import { useResource } from "../use-resource";
import { useWorkspace } from "../workspace-provider";

/** /t/<thread> only knows the thread. Once it is loaded, the thread opens in its channel. */
export function ThreadRedirect({ threadId }: { threadId: Id }) {
  const router = useRouter();
  const { session, error: sessionError, reload: reloadSession } = useWorkspace();
  const viewerId = session?.viewer.id;
  const { data, error, reload } = useResource(viewerId ? `${viewerId}:${threadId}` : null, (signal) => getThread(threadId, viewerId!, signal));
  useEffect(() => { if (data) router.replace(channelHref(data.channelId, { thread: data.id }, data.root.id)); }, [data, router]);
  const problem = sessionError ?? error;
  return (
    <>
      <PageHeader title="Thread" />
      {problem ? <ErrorState title="This thread did not load" message={problem} onRetry={sessionError ? reloadSession : reload} />
        : <div className="flex-1 px-4 pt-14 sm:px-6"><LoadingRows rows={8} label="Loading thread" avatar /></div>}
    </>
  );
}
