import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BOOTSTRAP_PATH } from "./InstallWorkerCard";
import { CLUSTER } from "./fleetTestData";
import { renderWithClient, stubFetch, type RecordedCall, type Responder } from "./PleiadesTestUtils";
import WorkersScreen from "./WorkersScreen";

const BOOTSTRAP = {
  host: "pleiades.example.com",
  port: 4443,
  fingerprint: "ab01cd02ef03",
  commands: { windows: "install-windows-command", linux: "install-linux-command" },
};

const respond =
  (cluster = CLUSTER): Responder =>
  (call) => {
    if (call.method === "GET" && call.url === "/pleiades/admin/cluster") return { body: cluster };
    if (call.method === "GET" && call.url === BOOTSTRAP_PATH) return { body: BOOTSTRAP };
    if (call.method === "POST" && call.url === "/pleiades/admin/workers/registration-codes") return { status: 201, body: { code: "K7QX-M2PA", expires_at: "2030-01-02T03:04:05Z" } };
    if (call.method === "POST" && /\/pause$|\/resume$/.test(call.url)) return { body: {} };
    return undefined;
  };

const names = () => screen.getAllByTestId("worker-row").map((row) => within(row).getAllByRole("link")[0].textContent);
const posts = (calls: RecordedCall[]) => calls.filter((call) => call.method === "POST");

afterEach(() => {
  vi.unstubAllGlobals();
  document.documentElement.classList.remove("dark");
});

describe("WorkersScreen list", () => {
  it("sorts online workers first and then by name", async () => {
    stubFetch(respond());
    renderWithClient(<WorkersScreen />);
    await screen.findAllByTestId("worker-row");
    expect(names()).toEqual(["gpu-box", "pause-box", "ana-laptop"]);
  });

  it("shows the state, the owner or Cluster badge, the VRAM bar, the loaded models and the agent version of each row", async () => {
    stubFetch(respond());
    renderWithClient(<WorkersScreen />);
    const [box, pause, laptop] = await screen.findAllByTestId("worker-row");
    expect(within(box).getByText("Online")).toBeInTheDocument();
    expect(within(box).getByText("Cluster")).toBeInTheDocument();
    expect(within(box).getByText("14 GB of 48 GB")).toBeInTheDocument();
    expect(within(box).getByRole("progressbar", { name: "VRAM in use on gpu-box" })).toHaveAttribute("aria-valuenow", "29");
    expect(within(box).getByText("llama-70b")).toBeInTheDocument();
    expect(within(box).queryByText("qwen3")).not.toBeInTheDocument();
    expect(within(box).getByText("1.2.0")).toBeInTheDocument();
    expect(within(laptop).getByText("ana@example.com")).toBeInTheDocument();
    expect(within(laptop).getByText("Offline")).toBeInTheDocument();
    expect(within(laptop).getByText("Outdated")).toBeInTheDocument();
    expect(within(pause).getByText("Updating")).toBeInTheDocument();
  });

  it("shows a paused worker with who paused it and the remaining time", async () => {
    stubFetch(respond());
    renderWithClient(<WorkersScreen />);
    const pause = (await screen.findAllByTestId("worker-row"))[1];
    expect(within(pause).getByText("Paused")).toBeInTheDocument();
    expect(within(pause).getByTestId("pause-indicator")).toHaveTextContent("Use paused by the administrator");
    expect(within(pause).getByTestId("pause-indicator")).toHaveTextContent("1 hr, 30 min left");
    expect(within(pause).getByTestId("pause-icon")).toBeInTheDocument();
  });

  it("shows a progress indicator with the percentage on the row of a worker with an Active_Push", async () => {
    stubFetch(respond());
    renderWithClient(<WorkersScreen />);
    const rows = await screen.findAllByTestId("worker-row");
    expect(within(rows[1]).getByText("Downloading phi-4, 42%")).toBeInTheDocument();
    expect(within(rows[1]).getByRole("progressbar", { name: "Download progress of phi-4" })).toHaveAttribute("aria-valuenow", "42");
    expect(within(rows[0]).queryByTestId("push-progress")).not.toBeInTheDocument();
  });

  it("shows the exact heartbeat time in the tooltip and Never for a worker without one", async () => {
    stubFetch(respond());
    renderWithClient(<WorkersScreen />);
    const [box, , laptop] = await screen.findAllByTestId("worker-row");
    expect(box.querySelector("time")).toHaveAttribute("title", "1/2/30, 3:04:05 AM");
    expect(within(laptop).getByText("Never")).toBeInTheDocument();
  });

  it("shows a loading layout first, then an error with a retry that loads the list", async () => {
    let failing = true;
    stubFetch((call) => (call.url === "/pleiades/admin/cluster" && failing ? { status: 500, body: { error: "boom", message: "database unavailable", details: {} } } : respond()(call)));
    renderWithClient(<WorkersScreen />);
    expect(screen.getByTestId("workers-loading")).toHaveAttribute("aria-busy", "true");
    expect(await screen.findByRole("alert")).toHaveTextContent("database unavailable");
    failing = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findAllByTestId("worker-row")).toHaveLength(3);
  });
});

describe("WorkersScreen search, filters and sort", () => {
  it("filters by state and keeps the filter in the URL", async () => {
    stubFetch(respond());
    const updates: string[] = [];
    renderWithClient(<WorkersScreen />, { onUrlUpdate: ({ queryString }) => updates.push(queryString) });
    await screen.findAllByTestId("worker-row");
    fireEvent.change(screen.getByLabelText("State"), { target: { value: "offline" } });
    await waitFor(() => expect(names()).toEqual(["ana-laptop"]));
    expect(updates.at(-1)).toContain("state=offline");
    await waitFor(() => expect(updates.at(-1)).toContain("state=offline"));
    fireEvent.change(screen.getByLabelText("State"), { target: { value: "paused" } });
    await waitFor(() => expect(names()).toEqual(["pause-box"]));
  });

  it("filters by ownership", async () => {
    stubFetch(respond());
    const updates: string[] = [];
    renderWithClient(<WorkersScreen />, { onUrlUpdate: ({ queryString }) => updates.push(queryString) });
    await screen.findAllByTestId("worker-row");
    fireEvent.change(screen.getByLabelText("Ownership"), { target: { value: "personal" } });
    await waitFor(() => expect(names()).toEqual(["ana-laptop"]));
    await waitFor(() => expect(updates.at(-1)).toContain("ownership=personal"));
    fireEvent.change(screen.getByLabelText("Ownership"), { target: { value: "shared" } });
    await waitFor(() => expect(names()).toEqual(["gpu-box", "pause-box"]));
  });

  it("searches by worker name, owner and model name and keeps the text in the URL", async () => {
    stubFetch(respond());
    const updates: string[] = [];
    renderWithClient(<WorkersScreen />, { onUrlUpdate: ({ queryString }) => updates.push(queryString) });
    await screen.findAllByTestId("worker-row");
    const box = screen.getByRole("searchbox", { name: "Search" });
    fireEvent.change(box, { target: { value: "pause" } });
    await waitFor(() => expect(names()).toEqual(["pause-box"]));
    expect(updates.at(-1)).toContain("q=pause");
    fireEvent.change(box, { target: { value: "ana@" } });
    await waitFor(() => expect(names()).toEqual(["ana-laptop"]));
    await waitFor(() => expect(updates.at(-1)).toContain("q=ana"));
    fireEvent.change(box, { target: { value: "QWEN3" } });
    await waitFor(() => expect(names()).toEqual(["gpu-box"]));
  });

  it("shows only outdated workers with the outdated filter, from the checkbox or from the URL", async () => {
    stubFetch(respond());
    renderWithClient(<WorkersScreen />, { searchParams: "outdated=true" });
    await screen.findAllByTestId("worker-row");
    expect(names()).toEqual(["ana-laptop"]);
    expect(screen.getByRole("checkbox", { name: "Outdated only" })).toBeChecked();
  });

  it("sorts by name, flips the order on a second click and writes both to the URL", async () => {
    stubFetch(respond());
    const updates: string[] = [];
    renderWithClient(<WorkersScreen />, { onUrlUpdate: ({ queryString }) => updates.push(queryString) });
    await screen.findAllByTestId("worker-row");
    await userEvent.click(screen.getByRole("button", { name: "Sort by Name" }));
    await waitFor(() => expect(names()).toEqual(["ana-laptop", "gpu-box", "pause-box"]));
    await waitFor(() => expect(updates.at(-1)).toContain("sort=name"));
    await userEvent.click(screen.getByRole("button", { name: "Sort by Name" }));
    await waitFor(() => expect(names()).toEqual(["pause-box", "gpu-box", "ana-laptop"]));
    await waitFor(() => expect(updates.at(-1)).toContain("order=desc"));
  });

  it("sorts by VRAM with the largest first", async () => {
    stubFetch(respond());
    renderWithClient(<WorkersScreen />, { searchParams: "sort=vram" });
    await screen.findAllByTestId("worker-row");
    expect(names()).toEqual(["gpu-box", "pause-box", "ana-laptop"]);
  });

  it("shows No workers match with a button that clears the filters", async () => {
    stubFetch(respond());
    renderWithClient(<WorkersScreen />, { searchParams: "state=revoked" });
    expect(await screen.findByTestId("no-match")).toHaveTextContent("No workers match");
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(await screen.findAllByTestId("worker-row")).toHaveLength(3);
    expect(screen.getByLabelText("State")).toHaveValue("all");
  });

  it("shows an empty state, with the Add worker button in the header, when no worker exists", async () => {
    stubFetch(respond({ workers: [], upstreams: [] }));
    renderWithClient(<WorkersScreen />);
    expect(await screen.findByTestId("no-workers")).toHaveTextContent("No workers yet");
    expect(screen.getByRole("button", { name: "Add worker" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Clear filters" })).not.toBeInTheDocument();
  });
});

describe("WorkersScreen quick actions", () => {
  it("offers to open the detail, to add a model and to pause a running worker for one of the five durations", async () => {
    const calls = stubFetch(respond());
    renderWithClient(<WorkersScreen />);
    await screen.findAllByTestId("worker-row");
    await userEvent.click(screen.getByRole("button", { name: "Actions for gpu-box" }));
    expect(await screen.findByRole("menuitem", { name: "Open details" })).toHaveAttribute("href", expect.stringContaining("worker=w1"));
    expect(screen.getByRole("menuitem", { name: "Add model" })).toHaveAttribute("href", expect.stringContaining("worker=w1&tab=models&add=1"));
    expect(screen.queryByRole("menuitem", { name: "End pause now" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("menuitem", { name: "Pause use" }));
    const options = await screen.findAllByRole("menuitem", { name: /^Pause for / });
    expect(options.map((option) => option.textContent)).toEqual(["Pause for 30 min", "Pause for 1 hr", "Pause for 2 hr", "Pause for 4 hr", "Pause for 8 hr"]);
    await userEvent.click(options[1]);
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0]).toMatchObject({ url: "/pleiades/admin/workers/w1/pause", body: { duration_seconds: 3600 } });
  });

  it("asks for confirmation that names the worker and the remaining time before it ends a pause", async () => {
    const calls = stubFetch(respond());
    renderWithClient(<WorkersScreen />);
    await screen.findAllByTestId("worker-row");
    await userEvent.click(screen.getByRole("button", { name: "Actions for pause-box" }));
    expect(screen.queryByRole("menuitem", { name: "Pause use" })).not.toBeInTheDocument();
    await userEvent.click(await screen.findByRole("menuitem", { name: "End pause now" }));
    const dialog = await screen.findByRole("alertdialog", { name: "End the pause of pause-box?" });
    expect(dialog).toHaveTextContent("pause-box has 1 hr, 30 min of pause left");
    expect(posts(calls)).toHaveLength(0);
    await userEvent.click(within(dialog).getByRole("button", { name: "End pause" }));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0].url).toBe("/pleiades/admin/workers/w3/resume");
  });

  it("shows the localized reason when the Gateway refuses the pause", async () => {
    stubFetch((call) =>
      call.method === "POST" ? { status: 409, body: { error: "already_paused", code: "already_paused", message: "already paused", details: {} } } : respond()(call),
    );
    renderWithClient(<WorkersScreen />);
    await screen.findAllByTestId("worker-row");
    await userEvent.click(screen.getByRole("button", { name: "Actions for gpu-box" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Pause use" }));
    await userEvent.click((await screen.findAllByRole("menuitem", { name: /^Pause for / }))[0]);
    expect(await screen.findByRole("alert")).toHaveTextContent("This worker is already paused");
  });
});

describe("WorkersScreen Add worker dialog", () => {
  it("opens from the primary button of the header and generates a registration code", async () => {
    const calls = stubFetch(respond());
    renderWithClient(<WorkersScreen />);
    await screen.findAllByTestId("worker-row");
    await userEvent.click(screen.getByRole("button", { name: "Add worker" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a worker" });
    expect(await within(dialog).findByText("install-linux-command")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Generate the code" }));
    expect(await within(dialog).findByTestId("registration-code")).toHaveTextContent("K7QX-M2PA");
    expect(posts(calls)[0].body).toEqual({ ttl_seconds: 3600 });
  });
});

describe("WorkersScreen in both themes", () => {
  it.each([false, true])("shows a text or an icon for each state with the dark class %s and sets no inline color", async (dark) => {
    document.documentElement.classList.toggle("dark", dark);
    stubFetch(respond());
    const { container } = renderWithClient(<WorkersScreen />);
    const rows = await screen.findAllByTestId("worker-row");
    rows.forEach((row) => expect(within(row).getByTestId("state-dot").nextSibling?.textContent).toMatch(/Online|Offline|Paused/));
    expect(within(rows[2]).getByText("Outdated")).toBeInTheDocument();
    const inline = [...container.querySelectorAll("[style]")].map((element) => element.getAttribute("style") ?? "");
    expect(inline.filter((style) => /(?:^|;|\s)(?:color|background(?:-color)?|fill|stroke)\s*:/.test(style))).toEqual([]);
  });
});
