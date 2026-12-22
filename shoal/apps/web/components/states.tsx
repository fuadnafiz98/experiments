import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert";
import { Button } from "@workspace/ui/components/button";
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@workspace/ui/components/empty";
import { RefreshIcon, TriangleAlertIcon, type IconProps } from "@workspace/ui/components/icons";
import { Skeleton } from "@workspace/ui/components/skeleton";

export function ErrorState({ title, message, onRetry }: { title: string; message: string; onRetry?: () => void }) {
  return (
    <div className="flex flex-1 items-start justify-center p-4 sm:p-6">
      <Alert variant="destructive" className="max-w-lg">
        <TriangleAlertIcon />
        <AlertTitle>{title}</AlertTitle>
        <AlertDescription className="flex flex-col items-start gap-3">
          <span className="wrap-anywhere">{message}</span>
          {onRetry && <Button size="sm" variant="outline" className="text-foreground" onClick={onRetry}><RefreshIcon />Try again</Button>}
        </AlertDescription>
      </Alert>
    </div>
  );
}

export function EmptyState({ icon: Icon, title, description, children }: {
  icon: React.ComponentType<IconProps>; title: string; description: string; children?: React.ReactNode;
}) {
  return (
    <Empty>
      <EmptyHeader>
        <EmptyMedia variant="icon"><Icon /></EmptyMedia>
        <EmptyTitle>{title}</EmptyTitle>
        <EmptyDescription>{description}</EmptyDescription>
      </EmptyHeader>
      {children && <EmptyContent>{children}</EmptyContent>}
    </Empty>
  );
}

export function LoadingRows({ rows, label, avatar = false }: { rows: number; label: string; avatar?: boolean }) {
  return (
    <div role="status" aria-label={label} className="flex w-full flex-col gap-6">
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className="flex gap-3">
          {avatar && <Skeleton className="size-8 shrink-0 rounded-full" />}
          <div className="flex flex-1 flex-col gap-2">
            <Skeleton className="h-3 w-32" />
            <Skeleton className="h-4 w-full max-w-xl" />
            {index % 2 === 0 && <Skeleton className="h-4 w-2/3 max-w-md" />}
          </div>
        </div>
      ))}
    </div>
  );
}
