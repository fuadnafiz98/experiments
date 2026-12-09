"use client";

import Link from "next/link";
import type { ComponentProps } from "react";
import { buttonVariants } from "@workspace/ui/components/button";

type ButtonStyle = NonNullable<Parameters<typeof buttonVariants>[0]>;

export function GuideLink({ href, variant, size, className, ...props }: ComponentProps<"a"> & {
  href: string;
  variant?: ButtonStyle["variant"];
  size?: ButtonStyle["size"];
}) {
  const style = buttonVariants({ variant, size, className });
  return href.startsWith("/")
    ? <Link href={href} className={style} {...props} />
    : <a href={href} className={style} {...props} />;
}
