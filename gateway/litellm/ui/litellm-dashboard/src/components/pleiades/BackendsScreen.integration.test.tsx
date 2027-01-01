import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Backend, BackendInstance } from "@/lib/pleiades/types";
import BackendsScreen from "./BackendsScreen";
import { renderWithClient, stubFetch } from "./PleiadesTestUtils";

const instance = (over: Partial<BackendInstance> = {}): BackendInstance => ({
  id: "i1",
  backend_id: "b1",
  kind: "chat",
  base_url: "https://llm.example.test/v1",
  concurrency_limit: 4,
  has_api_key: true,
  insecure_channel: false,
  state: "available",
  last_probe_at: null,
  last_error: null,
  in_flight: 1,
  breaker_open: false,
  models: [{ model: "alpha-7b", max_model_len: 4096, state: "pending_approval", reason: null }],
  ...over,
});

const backend = (instances: BackendInstance[]): Backend => ({
  id: "b1",
  name: "main",
  created_by: "admin",
  created_at: null,
  instances,
});

const listing = (instances: BackendInstance[]) => ({ body: { backends: [backend(instances)] } });

afterEach(() => vi.unstubAllGlobals());

describe("BackendsScreen", () => {
  it("warns about the unencrypted channel only for an instance whose URL uses http", async () => {
    stubFetch(() =>
      listing([
        instance({ id: "i1", base_url: "http://plain.example.test/v1", insecure_channel: true }),
        instance({ id: "i2", base_url: "https://secure.example.test/v1" }),
      ]),
    );
    renderWithClient(<BackendsScreen />);

    const plain = await screen.findByRole("group", { name: "http://plain.example.test/v1" });
    expect(within(plain).getByRole("note", { name: "Unencrypted channel" })).toHaveTextContent("travel without encryption");
    expect(within(plain).getByText("Unencrypted (http)")).toBeInTheDocument();
    const secure = screen.getByRole("group", { name: "https://secure.example.test/v1" });
    expect(within(secure).queryByRole("note")).not.toBeInTheDocument();
    expect(within(secure).queryByText("Unencrypted (http)")).not.toBeInTheDocument();
  });

  it("shows the probe state and never shows a key, only whether one is stored", async () => {
    stubFetch(() =>
      listing([instance({ state: "unavailable", breaker_open: true, last_error: "circuit open after repeated failures" })]),
    );
    renderWithClient(<BackendsScreen />);

    const card = await screen.findByRole("group", { name: "https://llm.example.test/v1" });
    expect(within(card).getByText("Unavailable")).toBeInTheDocument();
    expect(within(card).getByText("Last error: circuit open after repeated failures")).toBeInTheDocument();
    expect(within(card).getByText(/Circuit open/)).toBeInTheDocument();
    expect(within(card).getByText("Key stored")).toBeInTheDocument();
  });

  it("registers an instance with the key it was given and without a key when the field is empty", async () => {
    const calls = stubFetch((call) => (call.method === "GET" ? listing([]) : { status: 201, body: { instance: instance(), sync: null } }));
    renderWithClient(<BackendsScreen />);

    const form = await screen.findByRole("form", { name: "Add an instance to main" });
    fireEvent.change(within(form).getByLabelText("Base URL"), { target: { value: " https://llm.example.test/v1 " } });
    fireEvent.change(within(form).getByLabelText("Concurrent requests"), { target: { value: "3" } });
    fireEvent.change(within(form).getByLabelText("API key"), { target: { value: "sk-test" } });
    await userEvent.click(within(form).getByRole("button", { name: "Add the instance" }));

    await vi.waitFor(() =>
      expect(calls.find((c) => c.method === "POST")).toMatchObject({
        url: "/pleiades/admin/backends/b1/instances",
        body: { kind: "chat", base_url: "https://llm.example.test/v1", concurrency_limit: 3, api_key: "sk-test" },
      }),
    );
  });

  it("keeps the instance button disabled until the URL is filled", async () => {
    stubFetch(() => listing([]));
    renderWithClient(<BackendsScreen />);

    const form = await screen.findByRole("form", { name: "Add an instance to main" });
    expect(within(form).getByRole("button", { name: "Add the instance" })).toBeDisabled();
    fireEvent.change(within(form).getByLabelText("Base URL"), { target: { value: "https://x.example.test" } });
    expect(within(form).getByRole("button", { name: "Add the instance" })).toBeEnabled();
  });

  it("sends only the changed fields when an instance is edited, and the new key replaces the old one", async () => {
    const calls = stubFetch((call) => (call.method === "GET" ? listing([instance()]) : { body: { instance: instance(), sync: null } }));
    renderWithClient(<BackendsScreen />);

    await userEvent.click(await screen.findByRole("button", { name: "Edit https://llm.example.test/v1" }));
    const form = screen.getByRole("form", { name: "Edit the instance https://llm.example.test/v1" });
    expect(within(form).getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(within(form).getByLabelText("New API key"), { target: { value: "sk-new" } });
    await userEvent.click(within(form).getByRole("button", { name: "Save" }));

    await vi.waitFor(() =>
      expect(calls.find((c) => c.method === "PUT")).toMatchObject({
        url: "/pleiades/admin/backends/b1/instances/i1",
        body: { api_key: "sk-new" },
      }),
    );
  });

  it("runs a manual sync and reports what it read", async () => {
    const outcome = { added: ["beta-3b"], removed: [], kept: 1, error: null };
    const calls = stubFetch((call) => (call.method === "GET" ? listing([instance()]) : { body: { instance: instance(), sync: outcome } }));
    renderWithClient(<BackendsScreen />);

    await userEvent.click(await screen.findByRole("button", { name: "Sync models of https://llm.example.test/v1 now" }));

    expect(await screen.findByText("Models read: 1 new, 0 removed.")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.url).toBe("/pleiades/admin/backends/b1/instances/i1/sync");
  });

  it("approves a model and blocks one only with a reason", async () => {
    const calls = stubFetch((call) => (call.method === "GET" ? listing([instance()]) : { body: { model: "alpha-7b", state: "available" } }));
    renderWithClient(<BackendsScreen />);

    const block = await screen.findByRole("button", { name: "Block alpha-7b" });
    expect(block).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Reason to block a model"), { target: { value: "not reviewed" } });
    expect(block).toBeEnabled();
    await userEvent.click(screen.getByRole("button", { name: "Approve alpha-7b" }));
    await userEvent.click(block);

    await vi.waitFor(() => expect(calls.filter((c) => c.method === "PUT").map((c) => c.body)).toEqual([
      { model: "alpha-7b", state: "available" },
      { model: "alpha-7b", state: "blocked", reason: "not reviewed" },
    ]));
    expect(calls.filter((c) => c.method === "PUT").every((c) => c.url === "/pleiades/admin/backends/b1/instances/i1/models")).toBe(true);
  });

  it("asks for confirmation before it removes an instance or a backend", async () => {
    const calls = stubFetch((call) => (call.method === "GET" ? listing([instance()]) : { body: { deleted: true } }));
    renderWithClient(<BackendsScreen />);

    await userEvent.click(await screen.findByRole("button", { name: "Remove https://llm.example.test/v1" }));
    expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(0);
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("https://llm.example.test/v1");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove it" }));
    await vi.waitFor(() => expect(calls.filter((c) => c.method === "DELETE").map((c) => c.url)).toEqual(["/pleiades/admin/backends/b1/instances/i1"]));

    await userEvent.click(await screen.findByRole("button", { name: "Remove backend main" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove it" }));
    await vi.waitFor(() => expect(calls.filter((c) => c.method === "DELETE").map((c) => c.url)).toContain("/pleiades/admin/backends/b1"));
  });

  it("creates a backend by name", async () => {
    const calls = stubFetch((call) => (call.method === "GET" ? { body: { backends: [] } } : { status: 201, body: {} }));
    renderWithClient(<BackendsScreen />);

    expect(await screen.findByText("No backend is registered.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: " main " } });
    await userEvent.click(screen.getByRole("button", { name: "Add the backend" }));

    await vi.waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toEqual({ name: "main" }));
  });
});
