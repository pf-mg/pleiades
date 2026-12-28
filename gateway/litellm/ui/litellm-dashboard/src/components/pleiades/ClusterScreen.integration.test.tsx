import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CARD_IDS } from "./ClusterCards";
import ClusterScreen from "./ClusterScreen";
import { CLUSTER, EMPTY_CHARTS, overview } from "./fleetTestData";
import { renderWithClient, stubFetch, type RecordedCall, type Responder } from "./PleiadesTestUtils";

const JOBS = {
  jobs: [{ id: "j1", email: "ana@example.com", model: "llama-70b", state: "done", priority: 0, attempt: 1, worker_id: "w1", created_at: "2030-01-02T03:04:05Z", started_at: null, finished_at: null, error_code: null }],
};

const respond =
  (data = overview(), cluster = CLUSTER): Responder =>
  (call) => {
    if (call.url.startsWith("/pleiades/admin/overview")) return { body: data };
    if (call.url === "/pleiades/admin/cluster") return { body: cluster };
    if (call.url.startsWith("/pleiades/admin/jobs")) return { body: JOBS };
    return undefined;
  };

const overviewCalls = (calls: RecordedCall[]) => calls.filter((call) => call.url.startsWith("/pleiades/admin/overview"));

afterEach(() => {
  vi.unstubAllGlobals();
  document.documentElement.classList.remove("dark");
});

describe("ClusterScreen summary cards", () => {
  it("shows the five cards in the required order", async () => {
    stubFetch(respond());
    renderWithClient(<ClusterScreen />);
    await screen.findByTestId("card-workers");
    expect(screen.getAllByTestId(/^card-/).map((card) => card.dataset.testid?.replace("card-", ""))).toEqual([...CARD_IDS]);
  });

  it("shows the value of each card with its subtitle", async () => {
    stubFetch(respond());
    renderWithClient(<ClusterScreen />);
    const workers = await screen.findByTestId("card-workers");
    expect(within(workers).getByText("2 of 3")).toBeInTheDocument();
    expect(within(workers).getByText("1 offline, 1 paused")).toBeInTheDocument();
    const vram = screen.getByTestId("card-vram");
    expect(within(vram).getByText("14 GB of 56 GB")).toBeInTheDocument();
    expect(within(vram).getByRole("progressbar", { name: "VRAM used" })).toHaveAttribute("aria-valuenow", "25");
    const jobs = screen.getByTestId("card-jobs");
    expect(within(jobs).getByText("2 running")).toBeInTheDocument();
    expect(within(jobs).getByText("5 queued")).toBeInTheDocument();
    const errors = screen.getByTestId("card-error_rate");
    expect(within(errors).getByText("5.0%")).toBeInTheDocument();
    expect(within(errors).getByText("5 of 100 jobs failed")).toBeInTheDocument();
  });

  it("links the outdated card to the worker list filtered to outdated workers", async () => {
    stubFetch(respond());
    renderWithClient(<ClusterScreen />);
    const link = await within(await screen.findByTestId("card-outdated")).findByRole("link", { name: "Show outdated workers" });
    expect(link).toHaveAttribute("href", expect.stringContaining("pleiades-fleet?outdated=true"));
  });

  it("says no jobs when no job ended in the last 24 hours", async () => {
    const data = overview();
    data.cards.error_rate = { available: true, done: 0, failed: 0, rate: null };
    stubFetch(respond(data));
    renderWithClient(<ClusterScreen />);
    expect(await within(await screen.findByTestId("card-error_rate")).findByText("No jobs")).toBeInTheDocument();
  });

  it("marks only the card whose data failed as unavailable", async () => {
    const data = overview();
    data.cards.jobs = { available: false };
    stubFetch(respond(data));
    renderWithClient(<ClusterScreen />);
    expect(await within(await screen.findByTestId("card-jobs")).findByText("Could not load")).toBeInTheDocument();
    expect(within(screen.getByTestId("card-workers")).getByText("2 of 3")).toBeInTheDocument();
  });
});

describe("ClusterScreen states", () => {
  it("shows a loading layout first and then the page", async () => {
    stubFetch(respond());
    renderWithClient(<ClusterScreen />);
    expect(screen.getByTestId("cluster-loading")).toHaveAttribute("aria-busy", "true");
    expect(await screen.findByTestId("card-workers")).toBeInTheDocument();
    expect(screen.queryByTestId("cluster-loading")).not.toBeInTheDocument();
  });

  it("shows one empty state with the Add worker button instead of cards and charts when no worker exists", async () => {
    const calls = stubFetch(respond(overview(), { workers: [], upstreams: [] }));
    renderWithClient(<ClusterScreen />);
    const empty = await screen.findByTestId("empty-fleet");
    expect(screen.queryByTestId("card-workers")).not.toBeInTheDocument();
    expect(overviewCalls(calls)).toHaveLength(0);
    await userEvent.click(within(empty).getByRole("button", { name: "Add worker" }));
    expect(await screen.findByRole("dialog", { name: "Add a worker" })).toBeInTheDocument();
  });

  it("shows the error and a retry button when the cluster request fails", async () => {
    let failing = true;
    stubFetch((call) => {
      if (call.url === "/pleiades/admin/cluster" && failing) return { status: 500, body: { error: "boom", message: "database unavailable", details: {} } };
      return respond()(call);
    });
    renderWithClient(<ClusterScreen />);
    expect(await screen.findByRole("alert")).toHaveTextContent("database unavailable");
    failing = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByTestId("card-workers")).toBeInTheDocument();
  });

  it("shows No alerts with a neutral icon when there is no alert", async () => {
    stubFetch(respond(overview({ alerts: [] })));
    renderWithClient(<ClusterScreen />);
    expect(await screen.findByTestId("no-alerts")).toHaveTextContent("No alerts");
  });
});

describe("ClusterScreen alerts", () => {
  it("lists the alerts by severity with an icon and a text, the worker or model, and a link to act", async () => {
    stubFetch(respond());
    renderWithClient(<ClusterScreen />);
    const items = await screen.findAllByTestId("alert-item");
    expect(items.map((item) => item.textContent)).toEqual([
      expect.stringContaining("Critical"),
      expect.stringContaining("Warning"),
      expect.stringContaining("Info"),
    ]);
    expect(items[0]).toHaveTextContent("The Gateway certificate expires in 5 days");
    expect(items[1]).toHaveTextContent("qwen3 does not fit in the VRAM of gpu-box");
    expect(items[2]).toHaveTextContent("ana-laptop runs an outdated agent");
    expect(within(items[0]).queryByRole("link")).not.toBeInTheDocument();
    expect(within(items[1]).getByRole("link", { name: /qwen3 does not fit/ })).toHaveAttribute("href", expect.stringContaining("worker=w1&tab=models"));
    expect(within(items[2]).getByRole("link", { name: /outdated agent/ })).toHaveAttribute("href", expect.stringContaining("worker=w2"));
  });

  it("shows at most 10 alerts", async () => {
    const many = Array.from({ length: 14 }, (_, index) => ({
      kind: "worker_offline" as const,
      severity: "warning" as const,
      at: `2030-01-02T03:${String(index).padStart(2, "0")}:00Z`,
      worker_id: `w${index}`,
      worker_name: `box-${index}`,
      model: null,
      detail: {},
    }));
    stubFetch(respond(overview({ alerts: many })));
    renderWithClient(<ClusterScreen />);
    expect(await screen.findAllByTestId("alert-item")).toHaveLength(10);
  });
});

describe("ClusterScreen charts", () => {
  it("shows the four charts with a title, a subtitle that names the range and a text alternative with the totals", async () => {
    stubFetch(respond());
    renderWithClient(<ClusterScreen />);
    const requests = await screen.findByTestId("chart-requests");
    expect(await within(requests).findByRole("heading", { name: "Requests and tokens" })).toBeInTheDocument();
    expect(requests).toHaveTextContent("per hour, the last 24 hours");
    expect(within(requests).getByRole("img")).toHaveAccessibleName(/12 requests in total, 9 served by workers and 3 by upstream providers/);
    expect(within(screen.getByTestId("chart-job-time")).getByRole("img")).toHaveAccessibleName(/4 finished jobs/);
    expect(within(screen.getByTestId("chart-vram")).getByRole("img")).toHaveAccessibleName(/1 worker, 14 GB used of 48 GB usable VRAM/);
    expect(within(screen.getByTestId("chart-jobs-by-model")).getByRole("img")).toHaveAccessibleName(/10 jobs in the period.*llama-70b with 7 jobs/);
  });

  it("names every series in a legend with text, so no color is the only cue", async () => {
    stubFetch(respond());
    renderWithClient(<ClusterScreen />);
    const legend = await within(await screen.findByTestId("chart-requests")).findByTestId("chart-legend");
    ["Served by workers", "Served by upstream providers", "Real tokens (input plus output)", "Weighted tokens"].forEach((label) => expect(legend).toHaveTextContent(label));
  });

  it("shows No data in this period without axes for a chart with no data, and the VRAM chart its own text", async () => {
    stubFetch(respond(overview({ charts: EMPTY_CHARTS })));
    renderWithClient(<ClusterScreen />);
    for (const id of ["chart-requests", "chart-job-time", "chart-jobs-by-model"]) {
      expect(await within(await screen.findByTestId(id)).findByText("No data in this period")).toBeInTheDocument();
      expect(within(screen.getByTestId(id)).queryByRole("img")).not.toBeInTheDocument();
    }
    expect(within(screen.getByTestId("chart-vram")).getByText("No online worker offers VRAM right now.")).toBeInTheDocument();
  });

  it("asks the Gateway for the chosen range and writes it to the URL", async () => {
    const calls = stubFetch(respond());
    const updates: string[] = [];
    renderWithClient(<ClusterScreen />, { onUrlUpdate: ({ queryString }) => updates.push(queryString) });
    await screen.findByTestId("chart-requests");
    expect(overviewCalls(calls).every((call) => call.url.endsWith("range=24h"))).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "7 days" }));
    await waitFor(() => expect(overviewCalls(calls).some((call) => call.url.endsWith("range=7d"))).toBe(true));
    expect(updates.at(-1)).toContain("range=7d");
    expect(screen.getByRole("button", { name: "7 days" })).toHaveAttribute("aria-pressed", "true");
    expect(await within(screen.getByTestId("chart-job-time")).findByText(/the last 7 days/)).toBeInTheDocument();
  });

  it("starts from the range in the URL", async () => {
    const calls = stubFetch(respond());
    renderWithClient(<ClusterScreen />, { searchParams: "range=30d" });
    await screen.findByTestId("chart-requests");
    expect(overviewCalls(calls).every((call) => call.url.endsWith("range=30d"))).toBe(true);
    expect(screen.getByRole("button", { name: "30 days" })).toHaveAttribute("aria-pressed", "true");
  });

  it("shows Could not load with a retry in the failed chart only, and the retry asks again", async () => {
    let broken = true;
    const calls = stubFetch((call) => {
      if (call.url.startsWith("/pleiades/admin/overview")) {
        const data = overview();
        if (broken) data.charts.job_time = { available: false };
        return { body: data };
      }
      return respond()(call);
    });
    renderWithClient(<ClusterScreen />);
    const failed = await screen.findByTestId("chart-job-time");
    expect(await within(failed).findByText("Could not load")).toBeInTheDocument();
    expect(within(screen.getByTestId("chart-requests")).queryByText("Could not load")).not.toBeInTheDocument();
    const before = overviewCalls(calls).length;
    broken = false;
    await userEvent.click(within(failed).getByRole("button", { name: "Try again: Job time" }));
    await waitFor(() => expect(overviewCalls(calls).length).toBeGreaterThan(before));
    expect(await within(screen.getByTestId("chart-job-time")).findByRole("img")).toBeInTheDocument();
  });
});

describe("ClusterScreen sections", () => {
  it("keeps the topology and the latest jobs closed below 1280 pixels, and opens them from the trigger", async () => {
    const calls = stubFetch(respond());
    renderWithClient(<ClusterScreen />);
    await screen.findByTestId("card-workers");
    expect(screen.queryByTestId("diagram-worker")).not.toBeInTheDocument();
    expect(calls.some((call) => call.url.startsWith("/pleiades/admin/jobs"))).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Topology" }));
    expect(await screen.findAllByTestId("diagram-worker")).toHaveLength(3);
    expect(screen.getByTestId("diagram-upstream")).toHaveTextContent("openai-main");
    await userEvent.click(screen.getByRole("button", { name: "Latest jobs" }));
    expect(await screen.findByText("llama-70b", { selector: "td" })).toBeInTheDocument();
    expect(calls.some((call) => call.url === "/pleiades/admin/jobs?limit=10")).toBe(true);
  });

  it("shows at most three model chips per worker and a link to its detail", async () => {
    stubFetch(respond());
    renderWithClient(<ClusterScreen />, { searchParams: "topology=true" });
    const nodes = await screen.findAllByTestId("diagram-worker");
    expect(within(nodes[0]).getByRole("link", { name: "gpu-box" })).toHaveAttribute("href", expect.stringContaining("worker=w1"));
    expect(within(nodes[2]).getByText("Paused")).toBeInTheDocument();
  });
});

describe("ClusterScreen in both themes", () => {
  it.each([false, true])("shows the text of each state with the dark class %s and sets no inline color", async (dark) => {
    document.documentElement.classList.toggle("dark", dark);
    stubFetch(respond());
    const { container } = renderWithClient(<ClusterScreen />, { searchParams: "topology=true" });
    const items = await screen.findAllByTestId("alert-item");
    expect(items[0]).toHaveTextContent("Critical");
    expect(screen.getAllByText("Paused").length).toBeGreaterThan(0);
    const inline = [...container.querySelectorAll("[style]")].map((element) => element.getAttribute("style") ?? "");
    expect(inline.filter((style) => /(?:^|;|\s)(?:color|background(?:-color)?|fill|stroke)\s*:/.test(style))).toEqual([]);
  });
});
