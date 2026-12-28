import type { Metadata } from "next";
import { Suspense } from "react";
import { IndexView } from "../../components/index/index-view";

export const metadata: Metadata = { title: "Index" };

export default function Page() {
  return <Suspense><IndexView /></Suspense>;
}
