import { Suspense } from "react";
import { ChannelView } from "../../../components/channel/channel-view";

export default async function Page({ params }: { params: Promise<{ channel: string }> }) {
  const { channel } = await params;
  const channelId = decodeURIComponent(channel);
  return <Suspense><ChannelView key={channelId} channelId={channelId} /></Suspense>;
}
