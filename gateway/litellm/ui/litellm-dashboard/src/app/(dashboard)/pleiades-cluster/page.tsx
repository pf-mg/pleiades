"use client";

import ClusterScreen from "@/components/pleiades/ClusterScreen";
import { PleiadesScreen } from "@/components/pleiades/PleiadesShared";

export default function Page() {
  return (
    <PleiadesScreen title="pleiades.nav.cluster" description="pleiades.pages.cluster">
      <ClusterScreen />
    </PleiadesScreen>
  );
}
