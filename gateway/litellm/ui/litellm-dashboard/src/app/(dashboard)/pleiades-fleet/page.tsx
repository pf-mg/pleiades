"use client";
import FleetScreen from "@/components/pleiades/FleetScreen";
import { PleiadesScreen } from "@/components/pleiades/PleiadesShared";

export default function Page() {
  return (
    <PleiadesScreen title="pleiades.nav.fleet" description="pleiades.pages.fleet">
      <FleetScreen />
    </PleiadesScreen>
  );
}

