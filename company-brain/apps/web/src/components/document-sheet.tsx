import * as React from "react"

import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert"
import { CircleXIcon } from "@workspace/ui/components/icons"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@workspace/ui/components/sheet"
import { Skeleton } from "@workspace/ui/components/skeleton"

import { CitedText } from "@/components/brain-ui"
import { api, ApiError, datasetTitle } from "@/lib/api"
import { useBrain } from "@/lib/brain"

/* Opens a document as the acting person. The backend refuses datasets they cannot read. */
export function DocumentSheet({
  target,
  onClose,
}: {
  target: { dataset: string; document: string } | null
  onClose: () => void
}) {
  const { datasets } = useBrain()
  const [text, setText] = React.useState<string>()
  const [error, setError] = React.useState<ApiError>()
  React.useEffect(() => {
    if (!target) return
    setText(undefined)
    setError(undefined)
    api<{ text: string }>(`/api/datasets/${target.dataset}/documents/${encodeURIComponent(target.document)}`)
      .then((d) => setText(d.text))
      .catch(setError)
  }, [target])
  // A Markdown document shows its own heading as the title and renders the rest; other text stays as written.
  const markdown = !!text && /^(#{1,6} |[-*+] |\d+[.)] )/m.test(text)
  const heading = markdown ? text?.match(/^#\s+(.+)$/m) : null
  const body = heading && text ? text.replace(heading[0], "").trim() : text
  return (
    <Sheet open={!!target} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="w-full sm:max-w-xl">
        <SheetHeader>
          <SheetTitle className="[overflow-wrap:anywhere]">{heading?.[1] ?? target?.document}</SheetTitle>
          <SheetDescription className="[overflow-wrap:anywhere]">
            {target ? [datasetTitle(datasets, target.dataset), heading ? target.document : ""].filter(Boolean).join(" · ") : ""}
          </SheetDescription>
        </SheetHeader>
        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-6">
          {error ? (
            <Alert variant="destructive">
              <CircleXIcon />
              <AlertTitle>{error.status === 403 ? "No access" : "Could not open the document"}</AlertTitle>
              <AlertDescription>{error.message}</AlertDescription>
            </Alert>
          ) : text === undefined ? (
            <div className="flex flex-col gap-2">
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-5/6" />
            </div>
          ) : (
            markdown ? (
              <div className="text-sm leading-relaxed">
                <CitedText text={body ?? ""} sources={[]} />
              </div>
            ) : (
              <pre className="font-sans text-sm/6 whitespace-pre-wrap [overflow-wrap:anywhere]">{text}</pre>
            )
          )}
        </div>
      </SheetContent>
    </Sheet>
  )
}
