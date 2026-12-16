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

const announced = (model: string, fit_status: string, residency: number | null) => ({
  model,
  runtime: "ollama",
  fit_status,
  fit_reason: null,
  required_vram_gb: 11.5,
  usable_vram_gb: 9,
  gpu_residency: residency,
  fit_checked_at: null,
});

describe("AllocationsScreen", () => {
  it("shows the fit status, the VRAM figures and the GPU residency of each announced model", async () => {
    stubFetch((call) => {
      if (call.url.endsWith("/allocations")) {
        const worker = { ...ALLOCATIONS.workers[0], announced: [announced("big", "too_large", null), announced("spilled", "offloaded", 0.62)] };
        return { body: { ...ALLOCATIONS, workers: [worker] } };
      }
      if (call.url.endsWith("/models")) return { body: CATALOG };
      return undefined;
    });
    renderWithClient(<AllocationsScreen />);

    expect(await screen.findByText("Too large")).toBeInTheDocument();
    expect(screen.getByText("Offloaded to RAM")).toBeInTheDocument();
    expect(screen.getAllByText(/needs 11.5 GB, 9 GB usable/)).toHaveLength(2);
    expect(screen.getByText(/62% on the GPU/)).toBeInTheDocument();
  });

  it("shows one badge per fit status, with the residency only for models that report it", async () => {
    stubFetch((call) => {
      if (call.url.endsWith("/allocations")) {
        const models = [announced("small", "fits", 1), announced("mystery", "unknown_vram", null)];
        return { body: { ...ALLOCATIONS, workers: [{ ...ALLOCATIONS.workers[0], announced: models }] } };
      }
      if (call.url.endsWith("/models")) return { body: CATALOG };
      return undefined;
    });
    renderWithClient(<AllocationsScreen />);

    expect(await screen.findByText("Fits")).toBeInTheDocument();
    expect(screen.getByText("VRAM unknown")).toBeInTheDocument();
    expect(screen.getAllByText(/% on the GPU/)).toHaveLength(1);
    expect(screen.getByText(/100% on the GPU/)).toBeInTheDocument();
  });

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
