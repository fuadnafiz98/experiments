import { ThreadRedirect } from "../../../components/channel/thread-redirect";

export default async function Page({ params }: { params: Promise<{ thread: string }> }) {
  const { thread } = await params;
  return <ThreadRedirect threadId={decodeURIComponent(thread)} />;
}
