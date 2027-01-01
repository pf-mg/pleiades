import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { WorkerScope, WorkerSafetyEvents } from "@/lib/pleiades/types";
import { detailWorker, workerDetail } from "./fleetTestData";
import { renderWithClient, stubFetch, type RecordedCall, type Responder } from "./PleiadesTestUtils";
import WorkerDetailScreen from "./WorkerDetailScreen";

const BASE = "/pleiades/admin/workers/w1";
const SCOPE: WorkerScope = {
  worker_id: "w1",
  models: [{ model: "llama3:8b", authorization: "authorized", max_concurrency: 2 }],
  schedule: [{ weekday: 0, start_minute: 480, end_minute: 1020 }],
};
const EVENTS: WorkerSafetyEvents = {
  worker_id: "w1",
  limit: 50,
  events: [{ id: 2, kind: "vram_low", model: "qwen3:8b", detail: { free_gb: 0.4, nested: { a: 1 } }, created_at: "2030-01-01T12:00:00Z" }],
};

const respond =
  (detail = workerDetail(), extra: Responder = () => undefined): Responder =>
  (call) => {
    const own = extra(call);
    if (own) return own;
    if (call.method === "GET" && call.url === `${BASE}/detail`) return { body: detail };
    if (call.method === "GET" && call.url === `${BASE}/scope`) return { body: SCOPE };
    if (call.method === "GET" && call.url === `${BASE}/safety-events`) return { body: EVENTS };
    if (call.method === "GET" && call.url === "/pleiades/admin/models") return { body: { models: [], states: [], runtimes: ["ollama"], capabilities: [] } };
    return undefined;
  };

const render = () => renderWithClient(<WorkerDetailScreen workerId="w1" onLeave={vi.fn()} />, { searchParams: { tab: "settings" } });
const sent = (all: RecordedCall[], method: string, suffix: string) => all.filter((call) => call.method === method && call.url === `${BASE}/${suffix}`);

afterEach(() => vi.unstubAllGlobals());

describe("Worker safety section", () => {
  it("shows a degraded state and the recent events with scalar details only", async () => {
    stubFetch(respond(workerDetail({ worker: detailWorker({ safety_state: "degraded", safety_updated_at: "2030-01-01T12:00:00Z" }) })));
    render();
    const state = await screen.findByTestId("safety-state");
    expect(state).toHaveTextContent("Degraded, no new jobs");
    const event = await screen.findByTestId("safety-event");
    expect(event).toHaveTextContent("vram_low");
    expect(event).toHaveTextContent("qwen3:8b");
    expect(event).toHaveTextContent("free_gb: 0.4");
    expect(event).not.toHaveTextContent("nested");
  });

  it("counts a Worker with no reported state as ok and says when no event exists", async () => {
    stubFetch(respond(workerDetail(), (call) => (call.url === `${BASE}/safety-events` ? { body: { ...EVENTS, events: [] } } : undefined)));
    render();
    expect(await screen.findByTestId("safety-state")).toHaveTextContent("OK");
    expect(await screen.findByText("This Worker reported no safety event.")).toBeInTheDocument();
  });
});

describe("Worker model scope section", () => {
  it("saves only the rows the admin changed, with the concurrency of each", async () => {
    const all = stubFetch(respond(workerDetail(), (call) => (call.method === "PUT" ? { body: SCOPE } : undefined)));
    render();
    const form = await screen.findByRole("form", { name: "Model scope of the Worker" });
    expect(within(form).getByRole("button", { name: "Save model scope" })).toBeDisabled();
    await userEvent.click(within(form).getByRole("switch", { name: "Authorize llama3:8b on this Worker" }));
    fireEvent.change(within(form).getByLabelText("Concurrent requests of llama3:8b"), { target: { value: "3" } });
    await userEvent.click(within(form).getByRole("button", { name: "Save model scope" }));
    await waitFor(() => expect(sent(all, "PUT", "scope")).toHaveLength(1));
    expect(sent(all, "PUT", "scope")[0].body).toEqual({ models: [{ model: "llama3:8b", authorization: "not_authorized", max_concurrency: 3 }] });
  });

  it("blocks a concurrency outside 1 to 1024", async () => {
    stubFetch(respond());
    render();
    const form = await screen.findByRole("form", { name: "Model scope of the Worker" });
    fireEvent.change(within(form).getByLabelText("Concurrent requests of llama3:8b"), { target: { value: "5000" } });
    expect(within(form).getByRole("button", { name: "Save model scope" })).toBeDisabled();
    expect(within(form).getByRole("alert")).toHaveTextContent("from 1 to 1024");
  });
});

describe("Worker schedule section", () => {
  it("shows the stored UTC window and saves an added one in minutes of the day", async () => {
    const all = stubFetch(respond(workerDetail(), (call) => (call.method === "PUT" ? { body: { worker_id: "w1", schedule: [] } } : undefined)));
    render();
    const form = await screen.findByRole("form", { name: "Availability schedule of the Worker" });
    expect(within(form).getByLabelText("Start of window 1 (UTC)")).toHaveValue("08:00");
    expect(within(form).getByLabelText("End of window 1 (UTC)")).toHaveValue("17:00");
    await userEvent.click(within(form).getByRole("button", { name: "Add window" }));
    fireEvent.change(within(form).getByLabelText("Weekday of window 2"), { target: { value: "5" } });
    fireEvent.change(within(form).getByLabelText("Start of window 2 (UTC)"), { target: { value: "22:00" } });
    fireEvent.change(within(form).getByLabelText("End of window 2 (UTC)"), { target: { value: "24:00" } });
    await userEvent.click(within(form).getByRole("button", { name: "Save schedule" }));
    await waitFor(() => expect(sent(all, "PUT", "schedule")).toHaveLength(1));
    expect(sent(all, "PUT", "schedule")[0].body).toEqual({
      windows: [
        { weekday: 0, start_minute: 480, end_minute: 1020 },
        { weekday: 5, start_minute: 1320, end_minute: 1440 },
      ],
    });
  });

  it("refuses an overlapping window before it reaches the Gateway", async () => {
    stubFetch(respond());
    render();
    const form = await screen.findByRole("form", { name: "Availability schedule of the Worker" });
    await userEvent.click(within(form).getByRole("button", { name: "Add window" }));
    expect(within(form).getAllByRole("alert")[0]).toHaveTextContent("overlaps another window");
    expect(within(form).getByRole("button", { name: "Save schedule" })).toBeDisabled();
  });
});

describe("Worker token section", () => {
  const rotate = async (answer: { status?: number; body: unknown }) => {
    const all = stubFetch(respond(workerDetail(), (call) => (call.method === "POST" && call.url === `${BASE}/rotate` ? answer : undefined)));
    render();
    fireEvent.change(await screen.findByLabelText("Overlap (hours)"), { target: { value: "12" } });
    await userEvent.click(screen.getByRole("button", { name: "Rotate token" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Rotate" }));
    return all;
  };

  it("asks for confirmation, sends the overlap and shows only the times, never a token", async () => {
    const all = await rotate({ body: { worker_id: "w1", rotated: true, overlap_ends_at: "2030-01-02T00:00:00Z", expires_at: null, token: "secret-value" } });
    expect(await screen.findByTestId("rotation-done")).toHaveTextContent("Token rotated. The old token works until");
    expect(sent(all, "POST", "rotate")[0].body).toEqual({ overlap_hours: 12 });
    expect(document.body).not.toHaveTextContent("secret-value");
  });

  it("explains a Worker that is offline", async () => {
    await rotate({ status: 409, body: { error: "worker_offline", message: "offline", details: {} } });
    expect(await screen.findByText("The worker is offline. Wait for it to reconnect, then try again.")).toBeInTheDocument();
    expect(screen.queryByTestId("rotation-done")).not.toBeInTheDocument();
  });
});

describe("revoked Worker", () => {
  it("keeps the safety history and hides the controls that need a live Worker", async () => {
    stubFetch(respond(workerDetail({ worker: detailWorker({ state: "revoked" }) })));
    render();
    expect(await screen.findByTestId("safety-event")).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Model scope of the Worker" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Rotate token" })).not.toBeInTheDocument();
  });
});
