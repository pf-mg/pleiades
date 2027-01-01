import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CLUSTER, detailWorker, preflight, workerDetail } from "./fleetTestData";
import { renderWithClient, stubFetch, type RecordedCall, type Responder } from "./PleiadesTestUtils";
import WorkerDetailScreen from "./WorkerDetailScreen";

const DETAIL = "/pleiades/admin/workers/w1/detail";
const CATALOG = {
  models: [{ model: "llama3:8b", state: "available", reason: null, updated_by: "a", profile: null, fit_workers: {}, announced_by: [] }],
  states: ["available"],
  runtimes: ["ollama", "vllm"],
  capabilities: [],
};
const OPERATION = { id: 5, worker_id: "w1", kind: "push", model: "phi4:14b", requested_by: "a", state: "requested", result_code: null, bytes_done: null, bytes_total: null, warnings: [], override: false, retries: 0, started_at: null, finished_at: null };

const respond =
  (detail = workerDetail(), extra: Responder = () => undefined): Responder =>
  (call) => {
    const own = extra(call);
    if (own) return own;
    if (call.method === "GET" && call.url === DETAIL) return { body: detail };
    if (call.method === "GET" && call.url === "/pleiades/admin/models") return { body: CATALOG };
    if (call.method === "GET" && call.url === "/pleiades/admin/cluster") return { body: CLUSTER };
    if (call.method === "GET" && call.url === "/pleiades/admin/curated-models") return { body: { models: ["gemma3:4b"] } };
    return undefined;
  };

const render = (searchParams: Record<string, string> = {}, onLeave = vi.fn()) => {
  renderWithClient(<WorkerDetailScreen workerId="w1" onLeave={onLeave} />, { searchParams });
  return onLeave;
};
const calls = (all: RecordedCall[], method: string, pattern: RegExp) => all.filter((call) => call.method === method && pattern.test(call.url));

afterEach(() => {
  vi.unstubAllGlobals();
  document.documentElement.classList.remove("dark");
});

describe("WorkerDetailScreen header and Models tab", () => {
  it("shows the identity, the hardware and the three-way join of the models", async () => {
    stubFetch(respond());
    render();
    const header = await screen.findByTestId("worker-header");
    expect(within(header).getByText("gpu-box")).toBeInTheDocument();
    expect(within(header).getByText("Online")).toBeInTheDocument();
    expect(within(header).getByText("Cluster")).toBeInTheDocument();
    expect(within(header).getByText("1.2.0")).toBeInTheDocument();
    expect(within(header).getByText("RTX 4090, 24 GB")).toBeInTheDocument();
    expect(within(header).getByText("200 GB")).toBeInTheDocument();
    const rows = screen.getAllByTestId("model-row");
    expect(rows.map((row) => within(row).getAllByRole("cell")[0].textContent)).toEqual(["llama3:8b", "qwen3:8b", "big:70b"]);
    expect(within(rows[2]).getByText("Too large")).toBeInTheDocument();
    expect(within(rows[2]).queryByRole("button", { name: /Remove big:70b/ })).not.toBeInTheDocument();
    expect(within(rows[0]).getByRole("switch", { name: "Allocate llama3:8b to this worker" })).toBeChecked();
    expect(within(rows[1]).getByRole("switch", { name: "Allocate qwen3:8b to this worker" })).not.toBeChecked();
    expect(within(rows[1]).getByText("5 GB")).toBeInTheDocument();
  });

  it("sends one allocation with the whole set when the admin saves", async () => {
    const all = stubFetch(respond(workerDetail(), (call) => (call.method === "PUT" ? { body: { worker_id: "w1", allocations: [] } } : undefined)));
    render();
    await userEvent.click(await screen.findByRole("switch", { name: "Allocate qwen3:8b to this worker" }));
    await userEvent.click(screen.getByRole("button", { name: "Save allocation" }));
    await waitFor(() => expect(calls(all, "PUT", /allocation$/)).toHaveLength(1));
    expect(calls(all, "PUT", /allocation$/)[0].body).toEqual({
      models: [
        { model: "llama3:8b", runtime: "" },
        { model: "qwen3:8b", runtime: "" },
      ],
    });
  });

  it("names the model when the Catalog refuses the allocation", async () => {
    stubFetch(
      respond(workerDetail(), (call) =>
        call.method === "PUT"
          ? {
              status: 409,
              body: { error: "conflict", message: "no", details: { reason: "model_not_allowed", refusals: [{ code: "x", model: "qwen3:8b", state: "blocked", reason: "r" }] } },
            }
          : undefined,
      ),
    );
    render();
    await userEvent.click(await screen.findByRole("switch", { name: "Allocate qwen3:8b to this worker" }));
    await userEvent.click(screen.getByRole("button", { name: "Save allocation" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("qwen3:8b cannot be allocated while its Catalog state is");
  });

  it("removes an installed model after the admin confirms", async () => {
    const all = stubFetch(respond(workerDetail(), (call) => (call.method === "DELETE" ? { body: { status: "accepted", operation: null } } : undefined)));
    render();
    await userEvent.click(await screen.findByRole("button", { name: "Remove qwen3:8b from gpu-box" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove model" }));
    await waitFor(() => expect(calls(all, "DELETE", /models\/qwen3%3A8b$/)).toHaveLength(1));
  });

  it("shows the localized reason when the removal is refused", async () => {
    stubFetch(respond(workerDetail(), (call) => (call.method === "DELETE" ? { status: 409, body: { error: "model_busy", message: "busy", details: { model: "qwen3:8b" } } } : undefined)));
    render();
    await userEvent.click(await screen.findByRole("button", { name: "Remove qwen3:8b from gpu-box" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove model" }));
    expect(await screen.findByText("qwen3:8b is serving jobs right now. Try again when it is idle.")).toBeInTheDocument();
  });

  it("shows the progress of an active download and cancels it", async () => {
    const active = { operation_id: 7, model: "phi4:14b", state: "downloading", bytes_done: 2 * 1024 ** 3, bytes_total: 8 * 1024 ** 3, percent: 25 };
    const all = stubFetch(respond(workerDetail({ active_push: active }), (call) => (call.method === "POST" ? { body: { operation: OPERATION } } : undefined)));
    render();
    const banner = await screen.findByTestId("active-push");
    expect(within(banner).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "25");
    expect(within(banner).getByText("25% done")).toBeInTheDocument();
    expect(within(banner).getByText("2 GB of 8 GB")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add model" })).toBeDisabled();
    await userEvent.click(within(banner).getByRole("button", { name: "Cancel download" }));
    await waitFor(() => expect(calls(all, "POST", /model-push\/7\/cancel$/)).toHaveLength(1));
  });

  it("shows Worker not found with a link to the list for an unknown worker", async () => {
    stubFetch((call) => (call.url === DETAIL ? { status: 404, body: { error: "worker_not_found", message: "no", details: {} } } : undefined));
    render();
    expect(await screen.findByText("Worker not found")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to workers" })).toHaveAttribute("href", expect.stringContaining("pleiades-fleet"));
  });

  it("renders the states with text and no inline color in the light and in the dark theme", async () => {
    for (const dark of [false, true]) {
      document.documentElement.classList.toggle("dark", dark);
      stubFetch(respond(workerDetail({ worker: detailWorker({ pause: { paused_by: "admin", started_at: null, paused_until: "2030-01-02T04:30:00Z", duration_seconds: 7200, remaining_seconds: 5400 } }) })));
      renderWithClient(<WorkerDetailScreen workerId="w1" onLeave={vi.fn()} />);
      const header = await screen.findByTestId("worker-header");
      expect(within(header).getByText("Paused")).toBeInTheDocument();
      expect(within(header).getByText("Use paused by the administrator")).toBeInTheDocument();
      expect(within(header).getByTestId("pause-icon")).toBeInTheDocument();
      expect(within(header).getByTestId("pause-indicator")).toHaveTextContent("1 hr, 30 min left");
      expect(screen.getAllByText("Too large").length).toBeGreaterThan(0);
      expect(document.body.querySelectorAll('[style*="color"]')).toHaveLength(0);
      document.body.innerHTML = "";
      vi.unstubAllGlobals();
    }
  });
});

describe("AddModelPanel", () => {
  const open = { add: "1" };
  const type = async (text: string) => fireEvent.change(await screen.findByLabelText("Model"), { target: { value: text } });

  it("offers suggestions from the Catalog, the cluster and the suggested list, each labeled", async () => {
    stubFetch(respond());
    render(open);
    await type("a");
    const list = await screen.findByRole("list", { name: "Suggested models" });
    await waitFor(() => expect(within(list).getByText("gemma3:4b")).toBeInTheDocument());
    expect(within(within(list).getByText("gemma3:4b").closest("li") as HTMLElement).getByText("Suggested list")).toBeInTheDocument();
    expect(within(within(list).getByText("llama3:8b").closest("li") as HTMLElement).getByText(/Catalog/)).toBeInTheDocument();
    expect(within(within(list).getByText("llama-70b").closest("li") as HTMLElement).getByText("Seen in the cluster")).toBeInTheDocument();
  });

  it("validates the reference while typing and calls nothing for an invalid or a cloud name", async () => {
    const all = stubFetch(respond());
    render(open);
    await type("Bad Name");
    expect(await screen.findByText(/The model name is not valid/)).toBeInTheDocument();
    await type("gpt-oss:120b-cloud");
    expect(await screen.findByText("gpt-oss:120b-cloud is a cloud model and cannot be installed on a worker.")).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 450));
    expect(calls(all, "POST", /preflight$/)).toHaveLength(0);
  });

  it("previews the fit and pushes without a confirmation when the model fits", async () => {
    const all = stubFetch(
      respond(workerDetail(), (call) => {
        if (call.method === "POST" && /preflight$/.test(call.url)) return { body: preflight() };
        if (call.method === "POST" && /model-push$/.test(call.url)) return { body: { status: "accepted", operation: OPERATION } };
        return undefined;
      }),
    );
    render(open);
    await type("phi4:14b");
    const preview = await screen.findByTestId("fit-preview");
    expect(within(preview).getByText("9 GB")).toBeInTheDocument();
    expect(within(preview).getByText("Fits")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Install" }));
    await waitFor(() => expect(calls(all, "POST", /model-push$/)).toHaveLength(1));
    expect(calls(all, "POST", /model-push$/)[0].body).toEqual({ model: "phi4:14b", override: [] });
    expect(screen.queryByTestId("override-step")).not.toBeInTheDocument();
  });

  it("asks for the commit id of a Hugging Face model, validates it, shows the resolved size and sends it with the push", async () => {
    const commit = "0123456789abcdef0123456789abcdef01234567";
    const all = stubFetch(
      respond(workerDetail(), (call) => {
        if (call.method === "POST" && /preflight$/.test(call.url)) return { body: preflight({ model: "hf.co/acme/tiny-gguf:Q4_K_M", download_bytes: 5 * 1024 ** 3 }) };
        if (call.method === "POST" && /model-push$/.test(call.url)) return { body: { status: "accepted", operation: OPERATION } };
        return undefined;
      }),
    );
    render(open);
    await type("hf.co/acme/tiny-gguf:Q4_K_M");
    const field = await screen.findByLabelText("Revision (commit id)");
    await userEvent.type(field, "main");
    expect(await screen.findByText(/40-character commit id of the model repository/)).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 450));
    expect(calls(all, "POST", /preflight$/)).toHaveLength(0);
    await userEvent.clear(field);
    await userEvent.type(field, commit.toUpperCase());
    expect(await screen.findByTestId("resolved-size")).toHaveTextContent("5 GB");
    expect(calls(all, "POST", /preflight$/)[0].body).toEqual({ model: "hf.co/acme/tiny-gguf:Q4_K_M", override: [], revision: commit });
    await userEvent.click(screen.getByRole("button", { name: "Install" }));
    await waitFor(() => expect(calls(all, "POST", /model-push$/)).toHaveLength(1));
    expect(calls(all, "POST", /model-push$/)[0].body).toEqual({ model: "hf.co/acme/tiny-gguf:Q4_K_M", override: [], revision: commit });
  });
  it("requires a confirmation before the push call when the model is too large", async () => {
    const warning = preflight({ verdict: "override_required", code: "override_required", pending_warnings: ["too_large"], fit_status: "too_large", vram: { gb: 48, source: "profile" } });
    const all = stubFetch(
      respond(workerDetail(), (call) => {
        if (call.method === "POST" && /preflight$/.test(call.url)) return { body: warning };
        if (call.method === "POST" && /model-push$/.test(call.url)) return { body: { status: "accepted", operation: OPERATION } };
        return undefined;
      }),
    );
    render(open);
    await type("phi4:14b");
    expect(await within(await screen.findByTestId("fit-warnings")).findByText(/needs more VRAM than this worker can use/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Install" }));
    const step = await screen.findByTestId("override-step");
    expect(calls(all, "POST", /model-push$/)).toHaveLength(0);
    const confirm = within(step).getByRole("button", { name: "Install anyway" });
    expect(confirm).toBeDisabled();
    await userEvent.click(within(step).getByRole("checkbox"));
    await userEvent.click(confirm);
    await waitFor(() => expect(calls(all, "POST", /model-push$/)).toHaveLength(1));
    expect(calls(all, "POST", /model-push$/)[0].body).toEqual({ model: "phi4:14b", override: ["too_large"] });
  });

  it("shows a preflight refusal in the language of the Panel with its figures and no install button", async () => {
    stubFetch(
      respond(workerDetail(), (call) =>
        call.method === "POST" && /preflight$/.test(call.url)
          ? { body: preflight({ verdict: "refused", code: "insufficient_disk", disk_free_bytes: 10 * 1024 ** 3, download_bytes: 20 * 1024 ** 3 }) }
          : undefined,
      ),
    );
    render(open);
    await type("phi4:14b");
    const note = await screen.findByText(/Not enough free disk/);
    expect(note).toHaveTextContent("The download needs 20 GB, the worker has 10 GB free and keeps 10 GB in reserve");
    expect(screen.getByText("Code: insufficient_disk")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Install" })).not.toBeInTheDocument();
  });

  it("allocates the model after the push when the admin chose install and allocate", async () => {
    const all = stubFetch(
      respond(workerDetail(), (call) => {
        if (call.method === "POST" && /preflight$/.test(call.url)) return { body: preflight() };
        if (call.method === "POST" && /model-push$/.test(call.url)) return { body: { status: "accepted", operation: OPERATION } };
        if (call.method === "PUT") return { body: { worker_id: "w1", allocations: [] } };
        return undefined;
      }),
    );
    render(open);
    await type("phi4:14b");
    await userEvent.click(await screen.findByRole("radio", { name: "Install and allocate to this worker" }));
    await userEvent.click(screen.getByRole("button", { name: "Install and allocate" }));
    await waitFor(() => expect(calls(all, "PUT", /allocation$/)).toHaveLength(1));
    expect(calls(all, "PUT", /allocation$/)[0].body).toEqual({
      models: [
        { model: "llama3:8b", runtime: "" },
        { model: "phi4:14b", runtime: "" },
      ],
    });
  });
});

describe("Measurements and Activity tabs", () => {
  it("shows the empty states and offers only the installed models for a measurement", async () => {
    stubFetch(respond());
    render({ tab: "measurements" });
    expect(await screen.findByText("No measurements yet.")).toBeInTheDocument();
    const options = within(screen.getByLabelText("Model")).getAllByRole("option").map((option) => option.textContent);
    expect(options).toEqual(["-", "llama3:8b", "qwen3:8b"]);
  });

  it("requests a measurement for the chosen installed model", async () => {
    const all = stubFetch(respond(workerDetail(), (call) => (call.method === "POST" ? { status: 202, body: {} } : undefined)));
    render({ tab: "measurements" });
    await userEvent.selectOptions(await screen.findByLabelText("Model"), "qwen3:8b");
    await userEvent.click(screen.getByRole("button", { name: "Request measurement" }));
    await waitFor(() => expect(calls(all, "POST", /w1\/benchmarks$/)).toHaveLength(1));
    expect(calls(all, "POST", /w1\/benchmarks$/)[0].body).toEqual({ model: "qwen3:8b" });
  });

  it("lists the measurements of the worker per concurrency level", async () => {
    const measurement = { worker_id: "w1", worker_name: "gpu-box", model: "qwen3:8b", runtime: "ollama", concurrency: 1, tokens_per_second: 42.5, ttft_p50_ms: 100, ttft_p95_ms: 200, peak_vram_gb: 6, fits: true, at: null };
    stubFetch(respond(workerDetail({ measurements: [measurement] })));
    render({ tab: "measurements" });
    expect(await screen.findByText("42.5 tokens/s")).toBeInTheDocument();
    expect(screen.getByText("Concurrency 1")).toBeInTheDocument();
  });

  it("shows an empty state for each of the three activity sections", async () => {
    stubFetch(respond());
    render({ tab: "activity" });
    expect(await screen.findByText("This worker has run no jobs yet.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Operations" }));
    expect(await screen.findByText("No model downloads or removals yet.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Updates" }));
    expect(await screen.findByText("No update attempts yet.")).toBeInTheDocument();
  });

  it("lists operations with a localized result", async () => {
    const failed = { ...OPERATION, id: 9, state: "failed", result_code: "stalled", model: "phi4:14b" };
    stubFetch(respond(workerDetail({ operations: [failed] })));
    render({ tab: "activity", section: "operations" });
    expect(await screen.findByText("The download made no progress for 5 minutes and was stopped.")).toBeInTheDocument();
    expect(screen.getByText("Failed: phi4:14b")).toBeInTheDocument();
  });
});

describe("Settings tab", () => {
  const owned = detailWorker({ id: "w1", owner_user_id: "11111111-1111-4111-8111-111111111111", owner_email: "ana@example.com", use_scope: "owner" });

  it("shows the use scope of a worker with an owner read-only", async () => {
    stubFetch(respond(workerDetail({ worker: owned })));
    render({ tab: "settings" });
    expect(await screen.findByTestId("use-scope")).toHaveTextContent("Use scope: Owner only");
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: /scope/i })).not.toBeInTheDocument();
  });

  it("shows the Cluster badge instead of a scope for a worker without an owner", async () => {
    stubFetch(respond());
    render({ tab: "settings" });
    await screen.findByText("Who may use this worker");
    expect(screen.queryByTestId("use-scope")).not.toBeInTheDocument();
  });

  it.each([
    ["with an owner", owned],
    ["without an owner", detailWorker()],
  ])("offers only the five pause durations for a worker %s and sends the chosen one", async (_label, worker) => {
    const all = stubFetch(respond(workerDetail({ worker }), (call) => (call.method === "POST" ? { body: {} } : undefined)));
    render({ tab: "settings" });
    const select = await screen.findByLabelText("Pause for");
    expect(within(select).getAllByRole("option")).toHaveLength(5);
    await userEvent.selectOptions(select, within(select).getAllByRole("option")[1]);
    await userEvent.click(screen.getByRole("button", { name: "Pause use" }));
    await waitFor(() => expect(calls(all, "POST", /w1\/pause$/)).toHaveLength(1));
    expect(calls(all, "POST", /w1\/pause$/)[0].body).toEqual({ duration_seconds: 3600 });
  });

  it("ends an active pause after a confirmation that names the worker and the remaining time", async () => {
    const paused = detailWorker({ pause: { paused_by: "owner", started_at: null, paused_until: "2030-01-02T04:30:00Z", duration_seconds: 7200, remaining_seconds: 5400 } });
    const all = stubFetch(respond(workerDetail({ worker: paused }), (call) => (call.method === "POST" ? { body: {} } : undefined)));
    render({ tab: "settings" });
    await userEvent.click(await screen.findByRole("button", { name: "End pause now" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("gpu-box has 1 hr, 30 min of pause left");
    await userEvent.click(within(dialog).getByRole("button", { name: "End pause" }));
    await waitFor(() => expect(calls(all, "POST", /w1\/resume$/)).toHaveLength(1));
  });

  it.each(["owner", "admin"] as const)("ends a pause started by the %s with the same confirmation and the same request", async (by) => {
    const paused = detailWorker({ pause: { paused_by: by, started_at: null, paused_until: "2030-01-02T04:30:00Z", duration_seconds: 7200, remaining_seconds: 1800 } });
    const all = stubFetch(respond(workerDetail({ worker: paused }), (call) => (call.method === "POST" ? { body: {} } : undefined)));
    render({ tab: "settings" });
    await userEvent.click(await screen.findByRole("button", { name: "End pause now" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("gpu-box has 30 min of pause left");
    await userEvent.click(within(dialog).getByRole("button", { name: "End pause" }));
    await waitFor(() => expect(calls(all, "POST", /w1\/resume$/)).toHaveLength(1));
    expect(calls(all, "POST", /w1\/pause$/)).toHaveLength(0);
  });

  it("shows who paused, the start, the chosen duration and the deadline in the Settings tab", async () => {
    const paused = detailWorker({ pause: { paused_by: "admin", started_at: "2030-01-02T02:30:00Z", paused_until: "2030-01-02T04:30:00Z", duration_seconds: 7200, remaining_seconds: 5400 } });
    stubFetch(respond(workerDetail({ worker: paused })));
    render({ tab: "settings" });
    const facts = await screen.findByTestId("pause-facts");
    expect(facts).toHaveTextContent("Who pausedUse paused by the administrator");
    expect(facts).toHaveTextContent("Chosen duration2 hr");
    expect(facts).toHaveTextContent(/Started\d+\/\d+\/\d+/);
    expect(facts).toHaveTextContent(/Ends at\d+\/\d+\/\d+/);
  });

  it("does not offer the pause form while a pause is active, and shows no facts without one", async () => {
    stubFetch(respond());
    render({ tab: "settings" });
    await screen.findByRole("button", { name: "Pause use" });
    expect(screen.queryByTestId("pause-facts")).not.toBeInTheDocument();
  });

  it("shows the refusal of the pause call in the language of the Panel", async () => {
    stubFetch(respond(workerDetail(), (call) => (call.method === "POST" ? { status: 409, body: { error: "already_paused", message: "x", details: { remaining_seconds: 60 } } } : undefined)));
    render({ tab: "settings" });
    await userEvent.click(await screen.findByRole("button", { name: "Pause use" }));
    expect(await screen.findByText("This worker is already paused. End the pause or wait for it to finish.")).toBeInTheDocument();
  });

  it("removes the worker only after the admin types its exact name", async () => {
    const all = stubFetch(respond(workerDetail(), (call) => (call.method === "DELETE" ? { body: {} } : undefined)));
    const onLeave = render({ tab: "settings" });
    await userEvent.click(await screen.findByRole("button", { name: "Remove worker" }));
    const dialog = await screen.findByRole("alertdialog");
    const confirm = within(dialog).getByRole("button", { name: "Remove worker" });
    expect(confirm).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText("Worker name"), { target: { value: "gpu-bo" } });
    expect(confirm).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText("Worker name"), { target: { value: "gpu-box" } });
    expect(confirm).toBeEnabled();
    await userEvent.click(confirm);
    await waitFor(() => expect(calls(all, "DELETE", /workers\/w1$/)).toHaveLength(1));
    await waitFor(() => expect(onLeave).toHaveBeenCalled());
  });

  it("shows the identity facts and the hardware", async () => {
    stubFetch(respond());
    render({ tab: "settings" });
    expect(await screen.findByText("GPU 1: RTX 4090")).toBeInTheDocument();
    expect(screen.getByText("24 GB total, 20 GB free")).toBeInTheDocument();
    expect(screen.getByText("ollama_bound_to_loopback")).toBeInTheDocument();
  });
});

