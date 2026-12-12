"use client";

import AccessScreen from "@/components/pleiades/AccessScreen";
import { PleiadesScreen } from "@/components/pleiades/PleiadesShared";

export default function Page() {
  return (
    <PleiadesScreen title="pleiades.nav.access" description="pleiades.pages.access">
      <AccessScreen />
    </PleiadesScreen>
  );
}
