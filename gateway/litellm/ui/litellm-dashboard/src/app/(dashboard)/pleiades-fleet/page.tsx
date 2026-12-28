"use client";
import WorkersScreen from "@/components/pleiades/WorkersScreen";
import { PleiadesScreen } from "@/components/pleiades/PleiadesShared";

export default function Page() {
  return (
    <PleiadesScreen title="pleiades.nav.fleet" description="pleiades.pages.fleet">
      <WorkersScreen />
    </PleiadesScreen>
  );
}
