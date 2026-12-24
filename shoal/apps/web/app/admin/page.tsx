import type { Metadata } from "next";
import { Suspense } from "react";
import { AdminView } from "../../components/admin/admin-view";

export const metadata: Metadata = { title: "Channels and data" };

export default function Page() {
  return <Suspense><AdminView /></Suspense>;
}
