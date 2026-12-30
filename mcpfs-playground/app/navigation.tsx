"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { buttonVariants } from "@workspace/ui/components/button";
import { FolderIcon } from "@workspace/ui/components/icons";

const links = [["/", "Overview"], ["/catalog", "Catalog"], ["/playground", "Playground"]] as const;

export function Header() {
  const path = usePathname();
  return <header className="flex min-h-16 flex-wrap items-center justify-between gap-3 border-b border-border">
    <Link href="/" className="flex items-center gap-2 text-sm font-semibold text-title">
      <FolderIcon className="size-4" /> mcpfs Playground
    </Link>
    <nav aria-label="Pages" className="flex items-center gap-1">
      {links.map(([href, label]) => <Link key={href} href={href} aria-current={path === href ? "page" : undefined}
        className={buttonVariants({ variant: path === href ? "secondary" : "ghost", size: "sm" })}>{label}</Link>)}
    </nav>
  </header>;
}
