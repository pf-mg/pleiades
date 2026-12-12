"use client";

import BenchmarksScreen from "@/components/pleiades/BenchmarksScreen";
import { PleiadesScreen } from "@/components/pleiades/PleiadesShared";

export default function Page() {
  return (
    <PleiadesScreen title="pleiades.nav.benchmarks" description="pleiades.pages.benchmarks">
      <BenchmarksScreen />
    </PleiadesScreen>
  );
}
