import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import FleetScreen from "./FleetScreen";
import { CLUSTER, workerDetail } from "./fleetTestData";
import { renderWithClient, stubFetch } from "./PleiadesTestUtils";

const respond = (call: { method: string; url: string }) => {
  if (call.url === "/pleiades/admin/cluster") return { body: CLUSTER };
  if (call.url === "/pleiades/admin/workers/w1/detail") return { body: workerDetail() };
  if (call.url === "/pleiades/admin/workers/ghost/detail") return { status: 404, body: { error: "worker_not_found", message: "no", details: {} } };
  if (call.url === "/pleiades/admin/models") return { body: { models: [], states: [], runtimes: ["ollama"], capabilities: [] } };
  return undefined;
};

afterEach(() => vi.unstubAllGlobals());

describe("FleetScreen", () => {
  it("shows the Worker_List when no worker is selected", async () => {
    stubFetch(respond);
    renderWithClient(<FleetScreen />);
    expect(await screen.findAllByTestId("worker-row")).toHaveLength(3);
    expect(screen.queryByTestId("worker-header")).not.toBeInTheDocument();
  });

  it("shows the Worker_Detail of the worker query parameter", async () => {
    stubFetch(respond);
    renderWithClient(<FleetScreen />, { searchParams: { worker: "w1" } });
    expect(await screen.findByTestId("worker-header")).toBeInTheDocument();
    expect(screen.queryByTestId("worker-row")).not.toBeInTheDocument();
  });

  it("shows Worker not found for a worker id the Gateway does not know", async () => {
    stubFetch(respond);
    renderWithClient(<FleetScreen />, { searchParams: { worker: "ghost" } });
    expect(await screen.findByTestId("worker-not-found")).toHaveTextContent("Worker not found");
  });
});
