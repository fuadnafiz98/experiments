"use client";

import Link from "next/link";
import { buttonVariants } from "@workspace/ui/components/button";
import { ArrowRightIcon, TerminalIcon } from "@workspace/ui/components/icons";

export function Header({ playground = false }: { playground?: boolean }) {
  return <header className="flex min-h-16 items-center justify-between gap-3 border-b border-border">
    <Link href="/" className="flex items-center gap-2 text-sm font-semibold text-title">
      <TerminalIcon className="size-4" /> Freehand Playground
    </Link>
    {playground ? <Link href="/" className={buttonVariants({ variant: "ghost", size: "sm" })}>Guide</Link> :
      <Link href="/playground" className={buttonVariants({ variant: "outline", size: "sm" })}>Open playground <ArrowRightIcon /></Link>}
  </header>;
}

export function OpenPlayground() {
  return <Link href="/playground" className={buttonVariants()}>Open playground <ArrowRightIcon /></Link>;
}
