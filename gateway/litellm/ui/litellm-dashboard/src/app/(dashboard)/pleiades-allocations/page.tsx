"use client";

import AllocationsScreen from "@/components/pleiades/AllocationsScreen";
import { PleiadesScreen } from "@/components/pleiades/PleiadesShared";

export default function Page() {
  return (
    <PleiadesScreen title="pleiades.nav.allocations" description="pleiades.pages.allocations">
      <AllocationsScreen />
    </PleiadesScreen>
  );
}
