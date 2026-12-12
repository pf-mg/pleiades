"use client";

import ModelsScreen from "@/components/pleiades/ModelsScreen";
import { PleiadesScreen } from "@/components/pleiades/PleiadesShared";

export default function Page() {
  return (
    <PleiadesScreen title="pleiades.nav.models" description="pleiades.pages.models">
      <ModelsScreen />
    </PleiadesScreen>
  );
}
