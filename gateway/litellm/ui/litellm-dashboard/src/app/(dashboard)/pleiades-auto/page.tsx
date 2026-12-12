"use client";

import AutoScreen from "@/components/pleiades/AutoScreen";
import { PleiadesScreen } from "@/components/pleiades/PleiadesShared";

export default function Page() {
  return (
    <PleiadesScreen title="pleiades.nav.auto" description="pleiades.pages.auto">
      <AutoScreen />
    </PleiadesScreen>
  );
}
