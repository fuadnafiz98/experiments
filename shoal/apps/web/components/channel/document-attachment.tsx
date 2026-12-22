"use client";

import { Attachment, AttachmentContent, AttachmentDescription, AttachmentMedia, AttachmentTitle, AttachmentTrigger } from "@workspace/ui/components/attachment";
import { FileIcon } from "@workspace/ui/components/icons";
import { getDocument } from "../../lib/api";
import type { Id } from "../../lib/contract";
import { useResource } from "../use-resource";
import { useWorkspace } from "../workspace-provider";

/** Messages only carry the document's id, so the title is looked up. The size is fixed: nothing moves when it arrives. */
export function DocumentAttachment({ documentId, onOpen }: { documentId: Id; onOpen: (id: Id) => void }) {
  const viewerId = useWorkspace().session?.viewer.id;
  const { data } = useResource(viewerId ? `${viewerId}:${documentId}` : null, (signal) => getDocument(documentId, viewerId!, signal));
  const title = data?.title ?? "Shared document";
  return (
    <Attachment size="sm" className="mt-1 w-72">
      <AttachmentMedia><FileIcon /></AttachmentMedia>
      <AttachmentContent>
        <AttachmentTitle>{title}</AttachmentTitle>
        <AttachmentDescription>Shared document</AttachmentDescription>
      </AttachmentContent>
      <AttachmentTrigger aria-label={`Open shared document: ${title}`} onClick={() => onOpen(documentId)} />
    </Attachment>
  );
}
