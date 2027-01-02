import { fireEvent, screen, within } from "@testing-library/react";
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

  it("saves the llama.cpp build and the typed server defaults of a model sheet and refuses a value out of range", async () => {
    const calls = stubFetch((call) => {
      if (call.url.endsWith("/model-requests")) return { body: { requests: [] } };
      if (call.url.endsWith("/models/llamacpp")) {
        return {
          body: {
            builds: ["loyal-explicit-post"],
            options: {
              temp: { type: "float", min: 0, max: 5 },
              flash_attn: { type: "enum", values: ["on", "off", "auto"] },
              jinja: { type: "bool" },
            },
          },
        };
      }
      if (call.method === "PUT") return { body: {} };
      if (call.url.endsWith("/models")) return { body: CATALOG };
      return undefined;
    });
    renderWithClient(<ModelsScreen />);
    await userEvent.click(await screen.findByRole("button", { name: "New model sheet" }));
    const form = await screen.findByRole("form", { name: "Model sheet" });
    fireEvent.change(within(form).getByLabelText("Model"), { target: { value: "hf.co/acme/tiny-gguf:Q4_K_M" } });
    await userEvent.selectOptions(await within(form).findByLabelText("llama.cpp build"), "loyal-explicit-post");
    await userEvent.selectOptions(within(form).getByLabelText("flash_attn"), "auto");
    await userEvent.selectOptions(within(form).getByLabelText("jinja"), "Yes");
    fireEvent.change(within(form).getByLabelText("temp"), { target: { value: "9" } });
    await userEvent.click(within(form).getByRole("button", { name: "Save" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("Check the numbers");
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
    fireEvent.change(within(form).getByLabelText("temp"), { target: { value: "0.6" } });
    await userEvent.click(within(form).getByRole("button", { name: "Save" }));
    const put = await vi.waitFor(() => {
      const found = calls.find((c) => c.method === "PUT");
      expect(found).toBeDefined();
      return found;
    });
    expect(put?.body).toMatchObject({
      model: "hf.co/acme/tiny-gguf:Q4_K_M",
      llamacpp_build: "loyal-explicit-post",
      llamacpp_options: { flash_attn: "auto", jinja: true, temp: 0.6 },
    });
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

  it("links each Catalog row to the workers where the model is installed and where it fits, with a measurement summary", async () => {
    const profile = { model: "qwen3:8b", family: null, size_b: null, quantization: null, context_window: null, vram_gb: { ollama: 6 }, capabilities: {}, tier: 1, multiplier: 1, vllm_args: {}, provisional: false };
    const entry = {
      model: "qwen3:8b",
      state: "available",
      reason: null,
      updated_by: "a",
      profile,
      fit_workers: { ollama: [{ id: "w2", name: "ana-laptop" }] },
      announced_by: [{ worker_id: "w1", worker: "gpu-box", runtime: "ollama", loaded: true }],
    };
    const measurement = (workerId: string, worker: string, tps: number, concurrency: number) => ({ worker_id: workerId, worker_name: worker, model: "qwen3:8b", runtime: "ollama", concurrency, tokens_per_second: tps, ttft_p50_ms: 1, ttft_p95_ms: 2, peak_vram_gb: 5, fits: true, at: null });
    stubFetch((call) => {
      if (call.url.endsWith("/model-requests")) return { body: { requests: [] } };
      if (call.url.endsWith("/models")) return { body: { ...CATALOG, models: [entry] } };
      if (call.url.endsWith("/benchmarks")) return { body: { benchmarks: [measurement("w1", "gpu-box", 20, 1), measurement("w2", "ana-laptop", 42.5, 1), measurement("w2", "ana-laptop", 30, 4)] } };
      return undefined;
    });
    renderWithClient(<ModelsScreen />);
    const row = (await screen.findByText("qwen3:8b")).closest("tr") as HTMLElement;
    const installed = within(within(row).getByTestId("installed-on")).getByRole("link", { name: "gpu-box" });
    expect(installed).toHaveAttribute("href", expect.stringContaining("worker=w1"));
    const fits = within(row).getAllByRole("link", { name: "ana-laptop" })[0];
    expect(fits).toHaveAttribute("href", expect.stringContaining("worker=w2"));
    const summary = within(row).getByTestId("measurement-summary");
    expect(summary).toHaveTextContent("3 measurements");
    expect(summary).toHaveTextContent("Best: 42.5 tokens/s on");
    expect(within(summary).getByRole("link", { name: "ana-laptop" })).toHaveAttribute("href", expect.stringMatching(/worker=w2.*tab=measurements|tab=measurements.*worker=w2/));
  });
});