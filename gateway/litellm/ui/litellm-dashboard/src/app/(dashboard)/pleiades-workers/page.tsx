"use client";

import WorkerCodesScreen from "@/components/pleiades/WorkerCodesScreen";
import { PleiadesScreen } from "@/components/pleiades/PleiadesShared";

export default function Page() {
  return (
    <PleiadesScreen title="pleiades.nav.workers" description="pleiades.pages.workers">
      <WorkerCodesScreen />
    </PleiadesScreen>
  );
}
