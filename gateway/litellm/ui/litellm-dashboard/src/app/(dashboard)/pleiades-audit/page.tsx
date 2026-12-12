"use client";

import AuditScreen from "@/components/pleiades/AuditScreen";
import { PleiadesScreen } from "@/components/pleiades/PleiadesShared";

export default function Page() {
  return (
    <PleiadesScreen title="pleiades.nav.audit" description="pleiades.pages.audit">
      <AuditScreen />
    </PleiadesScreen>
  );
}
