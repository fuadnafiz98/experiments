import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert";
import { InfoIcon } from "@workspace/ui/components/icons";
import type { Degraded } from "../../lib/contract";

const reasons: Record<Degraded["reason"], string> = {
  embedding_failed: "The embedding model does not answer.",
  embedding_busy: "The embedding model is busy.",
  index_busy: "The search index is busy.",
  private_channels: "The text of private channels is not sent to the embedding model.",
};

export const degradedText = ({ reason }: Degraded) => `${reasons[reason]} Texts that say the same in other words may be missing.`;

/** Says that a search compared words only, although it was asked to compare meaning. */
export function DegradedNotice({ degraded }: { degraded: Degraded }) {
  return (
    <Alert role="status">
      <InfoIcon />
      <AlertTitle>These results match your words only</AlertTitle>
      <AlertDescription>{degradedText(degraded)}</AlertDescription>
    </Alert>
  );
}
