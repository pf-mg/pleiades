import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BOOTSTRAP_PATH, RUNTIME_INSTALLERS_PATH } from "./InstallWorkerCard";
import { renderWithClient, stubFetch, type Responder } from "./PleiadesTestUtils";
import WorkerCodesScreen from "./WorkerCodesScreen";

const BOOTSTRAP = {
  host: "pleiades.example.com",
  port: 4443,
  fingerprint: "ab01cd02ef03",
  commands: { windows: "iwr https://pleiades.example.com/install.ps1 | iex", linux: "curl -fsSL https://pleiades.example.com/install.sh | sh" },
};

const respond =
  (code: { code: string; expires_at: string } = { code: "K7QX-M2PA", expires_at: "2030-01-02T03:04:05Z" }): Responder =>
  (call) => {
    if (call.method === "GET" && call.url === BOOTSTRAP_PATH) return { body: BOOTSTRAP };
    if (call.method === "POST" && call.url === "/pleiades/admin/workers/registration-codes") return { status: 201, body: code };
    return undefined;
  };

afterEach(() => vi.unstubAllGlobals());

const OLLAMA = {
  tag: null,
  size: null,
  published_at: null,
  fetched_at: null,
  last_check_at: null,
  last_result: null,
  last_cause: null,
  check_enabled: true,
};

const withInstaller = (ollama: Partial<typeof OLLAMA> & { tag?: string | null; last_result?: string | null }): Responder => {
  const base = respond();
  return (call) => (call.url === RUNTIME_INSTALLERS_PATH ? { body: { ollama: { ...OLLAMA, ...ollama } } } : base(call));
};

describe("Ollama installer status line", () => {
  it("says not available yet when the store is empty", async () => {
    stubFetch(withInstaller({}));
    renderWithClient(<WorkerCodesScreen />);
    expect(await screen.findByTestId("ollama-installer-status")).toHaveTextContent("not available yet");
  });

  it("shows the tag and the last check result", async () => {
    stubFetch(withInstaller({ tag: "v0.40.22", last_check_at: "2030-01-02T03:04:05Z", last_result: "updated" }));
    renderWithClient(<WorkerCodesScreen />);
    const line = await screen.findByTestId("ollama-installer-status");
    expect(line).toHaveTextContent("v0.40.22");
    expect(line).toHaveTextContent("last check");
    expect(line).toHaveTextContent("OK");
  });

  it("shows the cause of a failed check", async () => {
    stubFetch(withInstaller({ tag: "v0.40.22", last_check_at: "2030-01-02T03:04:05Z", last_result: "failed", last_cause: "network" }));
    renderWithClient(<WorkerCodesScreen />);
    expect(await screen.findByTestId("ollama-installer-status")).toHaveTextContent("last check failed: network");
  });

  it("says the weekly check is off when it is disabled", async () => {
    stubFetch(withInstaller({ check_enabled: false }));
    renderWithClient(<WorkerCodesScreen />);
    expect(await screen.findByTestId("ollama-installer-status")).toHaveTextContent("weekly check off");
  });
});

describe("WorkerCodesScreen", () => {
  it("shows the install command of each system and the platform certificate fingerprint in groups of two", async () => {
    stubFetch(respond());
    renderWithClient(<WorkerCodesScreen />);

    expect(await screen.findByText(BOOTSTRAP.commands.windows)).toBeInTheDocument();
    expect(screen.getByText(BOOTSTRAP.commands.linux)).toBeInTheDocument();
    expect(screen.getByTestId("ca-fingerprint")).toHaveTextContent("AB:01:CD:02:EF:03");
  });

  it("copies the command that belongs to the button's system", async () => {
    stubFetch(respond());
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    renderWithClient(<WorkerCodesScreen />);

    await userEvent.click(await screen.findByRole("button", { name: "Linux (shell)" }));

    expect(writeText).toHaveBeenCalledWith(BOOTSTRAP.commands.linux);
    expect(await screen.findByRole("button", { name: "Linux (shell)" })).toHaveTextContent("Copied");
  });

  it("asks for a one hour code by default and shows the issued code together with its expiry", async () => {
    const calls = stubFetch(respond());
    renderWithClient(<WorkerCodesScreen />);

    await userEvent.click(await screen.findByRole("button", { name: "Generate the code" }));

    expect(await screen.findByTestId("registration-code")).toHaveTextContent("K7QX-M2PA");
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ ttl_seconds: 3600 });
    expect(screen.getByText("Copy it now. It is not shown again.")).toBeInTheDocument();
    expect(screen.getByText("Expires on 1/2/30, 3:04:05 AM.")).toBeInTheDocument();
  });

  it("sends the chosen lifetime in seconds", async () => {
    const calls = stubFetch(respond());
    renderWithClient(<WorkerCodesScreen />);

    fireEvent.change(await screen.findByLabelText("Valid for"), { target: { value: "168" } });
    await userEvent.click(screen.getByRole("button", { name: "Generate the code" }));

    await screen.findByTestId("registration-code");
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ ttl_seconds: 168 * 3600 });
  });

  it("shows the server's message and no code when the request fails", async () => {
    stubFetch((call) =>
      call.method === "POST"
        ? { status: 500, body: { error: "boom", message: "database unavailable", details: {} } }
        : { body: BOOTSTRAP },
    );
    renderWithClient(<WorkerCodesScreen />);

    await userEvent.click(await screen.findByRole("button", { name: "Generate the code" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("database unavailable");
    expect(screen.queryByTestId("registration-code")).not.toBeInTheDocument();
  });
});
