"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { UsersIcon } from "@workspace/ui/components/icons";
import { channelHref } from "../format";
import { PageHeader } from "../page-header";
import { EmptyState, ErrorState, LoadingRows } from "../states";
import { useWorkspace } from "../workspace-provider";

export function FirstChannel() {
  const router = useRouter();
  const { session, error, reload } = useWorkspace();
  const first = (session?.channels.find((channel) => channel.name === "general") ?? session?.channels[0])?.id;
  useEffect(() => { if (first) router.replace(channelHref(first)); }, [first, router]);
  return (
    <>
      <PageHeader title="Channels" />
      {error ? <ErrorState title="Shoal did not load" message={error} onRetry={reload} />
        : session && !first ? <EmptyState icon={UsersIcon} title="No channels" description="Generate the sample company, or switch to another person." />
          : <div className="flex-1 px-4 pt-14 sm:px-6"><LoadingRows rows={8} label="Loading messages" avatar /></div>}
    </>
  );
}
