import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BOOTSTRAP_PATH } from "./InstallWorkerCard";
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
