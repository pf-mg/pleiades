"use client";
import { parseAsString, useQueryStates } from "nuqs";
import WorkerDetailScreen from "./WorkerDetailScreen";
import WorkersScreen from "./WorkersScreen";

const LEAVE = { worker: null, tab: null, add: null, section: null } as const;

export default function FleetScreen() {
  const [params, setParams] = useQueryStates({ worker: parseAsString });
  if (!params.worker) return <WorkersScreen />;
  return <WorkerDetailScreen workerId={params.worker} onLeave={() => void setParams(LEAVE)} />;
}
