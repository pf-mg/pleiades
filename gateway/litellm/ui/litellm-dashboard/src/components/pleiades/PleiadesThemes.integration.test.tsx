import { cleanup, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { UpdateState } from "@/lib/pleiades/types";
import ClusterScreen from "./ClusterScreen";
import { CLUSTER, EMPTY_CHARTS, detailModel, detailWorker, overview, preflight, worker, workerDetail } from "./fleetTestData";
import { renderWithClient, stubFetch, type Responder } from "./PleiadesTestUtils";
import WorkerDetailScreen from "./WorkerDetailScreen";
import WorkersScreen from "./WorkersScreen";

const THEMES = [
  ["light", false],
  ["dark", true],
] as const;

const UPDATE_TEXT: Record<UpdateState, string | null> = {
  current: null,
  outdated: "Outdated",
  updating: "Updating",
  failed: "Update failed",
  rolled_back: "Update rolled back",
  disabled: "Updates off",
};

const noInlineColor = (container: HTMLElement) => {
  const inline = [...container.querySelectorAll("[style]")].map((element) => element.getAttribute("style") ?? "");
  expect(inline.filter((style) => /(?:^|;|\s)(?:color|background(?:-color)?|fill|stroke)\s*:/.test(style))).toEqual([]);
};

const setTheme = (dark: boolean) => document.documentElement.classList.toggle("dark", dark);

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.documentElement.classList.remove("dark");
});

describe.each(THEMES)("Pleiades screens in the %s theme", (_name, dark) => {
  it("WorkersScreen shows every Update_State and the pause as a text, with an icon, and no inline color", async () => {
    setTheme(dark);
    const workers = (Object.keys(UPDATE_TEXT) as UpdateState[]).map((state, index) =>
      worker({ id: `u${index}`, name: `box-${state}`, update_state: state, outdated: state === "outdated" }),
    );
    const paused = CLUSTER.workers[2];
    stubFetch((call) => (call.url === "/pleiades/admin/cluster" ? { body: { ...CLUSTER, workers: [...workers, paused] } } : undefined));
    const { container } = renderWithClient(<WorkersScreen />);
    const rows = await screen.findAllByTestId("worker-row");
    expect(rows).toHaveLength(workers.length + 1);
    for (const [state, text] of Object.entries(UPDATE_TEXT)) {
      const row = rows.find((candidate) => within(candidate).queryByText(`box-${state}`));
      if (!row) throw new Error(`no row for ${state}`);
      if (text === null) expect(within(row).queryByText(/^Update/)).not.toBeInTheDocument();
      else {
        const label = within(row).getByText(text);
        expect(label.parentElement?.querySelector("svg")).not.toBeNull();
      }
    }
    const pausedRow = rows.find((candidate) => within(candidate).queryByText("pause-box"));
    if (!pausedRow) throw new Error("no paused row");
    expect(within(pausedRow).getByTestId("pause-indicator")).toHaveTextContent("Use paused by the administrator");
    expect(within(pausedRow).getByTestId("pause-icon")).toBeInTheDocument();
    noInlineColor(container);
  });

  it("WorkerDetailScreen shows every Fit_Status as a text with an icon and no inline color", async () => {
    setTheme(dark);
    const models = [
      detailModel({ model: "a:1b", fit_status: "fits", allocated: true }),
      detailModel({ model: "b:1b", fit_status: "too_large" }),
      detailModel({ model: "c:1b", fit_status: "unknown_vram" }),
      detailModel({ model: "d:1b", fit_status: "offloaded" }),
    ];
    const detail = workerDetail({ models, worker: detailWorker({ agent: { ...detailWorker().agent, update_state: "failed" } }) });
    stubFetch((call) => (call.url === "/pleiades/admin/workers/w1/detail" ? { body: detail } : undefined));
    const { container } = renderWithClient(<WorkerDetailScreen workerId="w1" onLeave={vi.fn()} />);
    const rows = await screen.findAllByTestId("model-row");
    const labels = ["Fits", "Too large", "VRAM unknown", "Offloaded to RAM"];
    rows.forEach((row, index) => {
      const label = within(row).getByText(labels[index]);
      expect(label.closest("[data-slot=badge]")?.querySelector("svg")).not.toBeNull();
    });
    noInlineColor(container);
  });

  it("AddModelPanel shows the fit and the warning with a text and an icon and no inline color", async () => {
    setTheme(dark);
    const warning = preflight({ verdict: "override_required", code: "override_required", pending_warnings: ["too_large"], fit_status: "too_large" });
    const respond: Responder = (call) => {
      if (call.url === "/pleiades/admin/workers/w1/detail") return { body: workerDetail() };
      if (call.url === "/pleiades/admin/models") return { body: { models: [], states: [], runtimes: ["ollama"], capabilities: [] } };
      if (call.url === "/pleiades/admin/cluster") return { body: CLUSTER };
      if (call.url === "/pleiades/admin/curated-models") return { body: { models: [] } };
      if (call.method === "POST" && /preflight$/.test(call.url)) return { body: warning };
      return undefined;
    };
    stubFetch(respond);
    const { container } = renderWithClient(<WorkerDetailScreen workerId="w1" onLeave={vi.fn()} />, { searchParams: { add: "1" } });
    const input = await screen.findByLabelText("Model");
    await userEvent.type(input, "phi4:14b");
    const warnings = await screen.findByTestId("fit-warnings");
    expect(warnings.querySelector("svg")).not.toBeNull();
    expect(within(warnings).getByText(/needs more VRAM than this worker can use/)).toBeInTheDocument();
    expect(within(await screen.findByTestId("fit-preview")).getByText("Too large")).toBeInTheDocument();
    noInlineColor(container);
  });

  it("ClusterScreen shows each alert severity as a text", async () => {
    setTheme(dark);
    stubFetch((call) => {
      if (call.url.startsWith("/pleiades/admin/overview")) return { body: overview({ charts: EMPTY_CHARTS }) };
      if (call.url === "/pleiades/admin/cluster") return { body: CLUSTER };
      return undefined;
    });
    const { container } = renderWithClient(<ClusterScreen />);
    const items = await screen.findAllByTestId("alert-item");
    expect(items.map((item) => ["Critical", "Warning", "Info"].find((text) => item.textContent?.includes(text)))).toEqual(["Critical", "Warning", "Info"]);
    noInlineColor(container);
  });
});
