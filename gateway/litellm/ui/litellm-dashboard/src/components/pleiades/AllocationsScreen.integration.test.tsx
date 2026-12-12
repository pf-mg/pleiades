import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import AllocationsScreen from "./AllocationsScreen";
import { renderWithClient, stubFetch } from "./PleiadesTestUtils";

const ALLOCATIONS = {
  runtimes: ["ollama", "vllm"],
  workers: [
    {
      worker_id: "w1",
      name: "gpu-box",
      state: "online",
      owner_email: null,
      vram_total_gb: 24,
      vram_free_gb: 20,
      allocations: [],
      announced: [],
    },
  ],
};

const CATALOG = {
  models: [{ model: "huge", state: "available", reason: null, updated_by: "a", profile: null, fit_workers: {}, announced_by: [] }],
  states: [],
  runtimes: ["ollama", "vllm"],
  capabilities: [],
};

afterEach(() => vi.unstubAllGlobals());

describe("AllocationsScreen", () => {
  it("shows the required and the available VRAM when the server refuses the allocation", async () => {
    const calls = stubFetch((call) => {
      if (call.url.endsWith("/allocations")) return { body: ALLOCATIONS };
      if (call.url.endsWith("/models")) return { body: CATALOG };
      if (call.method === "PUT") {
        return {
          status: 409,
          body: {
            error: "conflict",
            message: "no fit",
            details: { reason: "allocation_refused", required_gb: 80, available_gb: 24, unknown_models: [] },
          },
        };
      }
      return undefined;
    });
    renderWithClient(<AllocationsScreen />);

    await userEvent.selectOptions(await screen.findByLabelText("Model to add to gpu-box"), "huge");
    await userEvent.click(screen.getByRole("button", { name: "Add the model to gpu-box" }));
    await userEvent.click(screen.getByRole("button", { name: "Save the allocation of gpu-box" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("needs 80 GB of VRAM and the worker has 24 GB");
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ models: [{ model: "huge", runtime: "ollama" }] });
  });
});
