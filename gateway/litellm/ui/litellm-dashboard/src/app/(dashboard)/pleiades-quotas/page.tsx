"use client";

import QuotasScreen from "@/components/pleiades/QuotasScreen";
import { PleiadesScreen } from "@/components/pleiades/PleiadesShared";

export default function Page() {
  return (
    <PleiadesScreen title="pleiades.nav.quotas" description="pleiades.pages.quotas">
      <QuotasScreen />
    </PleiadesScreen>
  );
}
