"use client";

import BackendsScreen from "@/components/pleiades/BackendsScreen";
import { PleiadesScreen } from "@/components/pleiades/PleiadesShared";

export default function Page() {
  return (
    <PleiadesScreen title="pleiades.nav.backends" description="pleiades.pages.backends">
      <BackendsScreen />
    </PleiadesScreen>
  );
}
