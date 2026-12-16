import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import ModelsScreen from "./ModelsScreen";
import { renderWithClient, stubFetch } from "./PleiadesTestUtils";

const CATALOG = {
  models: [
    { model: "novram", state: "pending_approval", reason: null, updated_by: "a", profile: null, fit_workers: {}, announced_by: [] },
  ],
  states: ["pending_approval", "available", "unavailable", "blocked"],
  runtimes: ["ollama", "vllm"],
  capabilities: [],
};

const request = (model: string, worker: string, vram: number | null) => ({
  model,
  owner_email: "owner@example.com",
  worker_id: `id-${worker}`,
  worker,
  provisional_vram_gb: vram,
  created_at: null,
});

afterEach(() => vi.unstubAllGlobals());

describe("ModelsScreen", () => {
  it("lists the model requests with the worker, the owner and the provisional VRAM", async () => {
    stubFetch((call) => {
      if (call.url.endsWith("/model-requests")) {
        return { body: { requests: [request("llama-x", "gpu-box", 6.5), request("qwen-y", "laptop", null)] } };
      }
      if (call.url.endsWith("/models")) return { body: CATALOG };
      return undefined;
    });
    renderWithClient(<ModelsScreen />);

    const row = (await screen.findByText("llama-x")).closest("tr") as HTMLElement;
    expect(within(row).getByText("gpu-box")).toBeInTheDocument();
    expect(within(row).getByText("owner@example.com")).toBeInTheDocument();
    expect(within(row).getByText("6.5 GB")).toBeInTheDocument();
    const other = screen.getByText("qwen-y").closest("tr") as HTMLElement;
    expect(within(other).getByText("laptop")).toBeInTheDocument();
    expect(screen.queryByText("No model is waiting for approval.")).not.toBeInTheDocument();
  });

  it("shows the empty state when no model is waiting for approval", async () => {
    stubFetch((call) => {
      if (call.url.endsWith("/model-requests")) return { body: { requests: [] } };
      if (call.url.endsWith("/models")) return { body: CATALOG };
      return undefined;
    });
    renderWithClient(<ModelsScreen />);

    expect(await screen.findByText("No model is waiting for approval.")).toBeInTheDocument();
  });

  it("tells the admin to enter a VRAM figure when the server answers vram_required to an approval", async () => {
    const calls = stubFetch((call) => {
      if (call.url.endsWith("/model-requests")) return { body: { requests: [] } };
      if (call.url.endsWith("/models")) return { body: CATALOG };
      if (call.method === "PUT" && call.url.endsWith("/models/state")) {
        return {
          status: 400,
          body: { error: "vram_required", message: "model has no vram_gb", details: {} },
        };
      }
      return undefined;
    });
    renderWithClient(<ModelsScreen />);

    await userEvent.selectOptions(await screen.findByLabelText("State of novram"), "available");
    await userEvent.click(screen.getByRole("button", { name: "Apply the state of novram" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("novram cannot be approved without a VRAM figure");
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ model: "novram", state: "available", reason: null });
  });
});
