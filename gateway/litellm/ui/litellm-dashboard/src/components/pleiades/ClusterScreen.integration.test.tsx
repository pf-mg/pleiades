import { screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ClusterScreen from "./ClusterScreen";
import { renderWithClient, stubFetch, type Responder } from "./PleiadesTestUtils";

const hardware = (gpus: { name: string; vram_total_gb: number; vram_free_gb: number }[]) => ({
  gpus,
  cpu_threads: 16,
  ram_total_gb: 64,
});

const CLUSTER = {
  workers: [
    {
      id: "w1",
      name: "gpu-box",
      state: "online",
      connected: true,
      last_heartbeat_at: "2030-01-02T03:04:05Z",
      hardware: hardware([
        { name: "RTX 4090", vram_total_gb: 24, vram_free_gb: 20 },
        { name: "RTX 4090", vram_total_gb: 24, vram_free_gb: 10 },
      ]),
      mode: "cluster",
      owner_email: null,
      sharing: "shared",
      os: "linux",
      models: [{ model: "llama-70b", runtime: "vllm", loaded: true, max_concurrency: 4 }],
      active_jobs: 1,
      capacity: 4,
      local_usage: { requests: 0, input_tokens: 0, output_tokens: 0 },
    },
    {
      id: "w2",
      name: "ana-laptop",
      state: "offline",
      connected: false,
      last_heartbeat_at: null,
      hardware: hardware([]),
      mode: "personal",
      owner_email: "ana@example.com",
      sharing: "private",
      os: null,
      models: [],
      active_jobs: 0,
      capacity: 2,
      local_usage: { requests: 0, input_tokens: 0, output_tokens: 0 },
    },
  ],
  upstreams: [{ name: "cloud-fallback", model: "gpt-x", provider: "openai", host: "api.example.com", max_concurrency: null }],
};

const JOBS = {
  jobs: [
    {
      id: "j1",
      email: "bia@example.com",
      model: "llama-70b",
      state: "failed",
      priority: 0,
      attempt: 2,
      worker_id: "w1",
      created_at: "2030-01-02T03:00:00Z",
      started_at: null,
      finished_at: null,
      error_code: "worker_lost",
    },
  ],
};

const answer =
  (health: unknown): Responder =>
  (call) => {
    if (call.url.endsWith("/admin/cluster")) return { body: CLUSTER };
    if (call.url.includes("/admin/jobs")) return { body: JOBS };
    if (call.url.endsWith("/admin/health")) return { body: health };
    return undefined;
  };

afterEach(() => vi.unstubAllGlobals());

describe("ClusterScreen", () => {
  it("shows the cluster totals, each worker's hardware and load, the upstreams and the latest jobs", async () => {
    stubFetch(answer({ certificate: null }));
    renderWithClient(<ClusterScreen />);

    expect(await screen.findByText("1/2")).toBeInTheDocument();
    expect(screen.getByText("30 GB")).toBeInTheDocument();
    expect(screen.getByText("1/6")).toBeInTheDocument();

    expect(screen.getByText("Total: 30 of 48 GB free")).toBeInTheDocument();
    expect(screen.getAllByText("16 threads, 64 GB RAM", { exact: false })).toHaveLength(2);
    expect(screen.getByText("Personal worker of ana@example.com (private)")).toBeInTheDocument();
    expect(screen.getByText("Cluster worker")).toBeInTheDocument();
    expect(screen.getByText("llama-70b (vllm) (loaded)")).toBeInTheDocument();

    const [busy, idle] = screen.getAllByRole("progressbar", { name: "Load" });
    expect(busy).toHaveAttribute("aria-valuenow", "25");
    expect(idle).toHaveAttribute("aria-valuenow", "0");
    expect(screen.getByText("3 free slots")).toBeInTheDocument();

    const diagram = screen.getByRole("img", { name: /Diagram:/ });
    expect(within(diagram).getAllByTestId("diagram-worker")).toHaveLength(2);
    expect(within(diagram).getByTestId("diagram-upstream")).toHaveTextContent("cloud-fallback");
    expect(screen.getByText("api.example.com")).toBeInTheDocument();
    expect(screen.getByText("not set")).toBeInTheDocument();

    expect(await screen.findByText("bia@example.com")).toBeInTheDocument();
    expect(screen.getByText("worker_lost")).toBeInTheDocument();
    expect(screen.getByText("Failed")).toBeInTheDocument();
  });

  it("warns when the server certificate is close to expiring", async () => {
    stubFetch(answer({ certificate: { expires_at: "2030-02-01T00:00:00Z", days_left: 5, warn: true } }));
    renderWithClient(<ClusterScreen />);

    expect(await screen.findByRole("alert")).toHaveTextContent("The server certificate expires in 5 days");
  });

  it("says that the certificate expired once the days left are negative", async () => {
    stubFetch(answer({ certificate: { expires_at: "2030-02-01T00:00:00Z", days_left: -1, warn: true } }));
    renderWithClient(<ClusterScreen />);

    expect(await screen.findByRole("alert")).toHaveTextContent("The server certificate expired on");
  });

  it("shows no certificate warning while the certificate is healthy", async () => {
    stubFetch(answer({ certificate: { expires_at: "2031-02-01T00:00:00Z", days_left: 400, warn: false } }));
    renderWithClient(<ClusterScreen />);

    await screen.findByText("1/2");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("tells a non-administrator that administrator access is required and offers to retry", async () => {
    stubFetch((call) =>
      call.url.endsWith("/admin/cluster")
        ? { status: 403, body: { error: "forbidden", message: "no", details: {} } }
        : { body: { certificate: null, jobs: [] } },
    );
    renderWithClient(<ClusterScreen />);

    expect(await screen.findAllByText("Administrator access is required.")).not.toHaveLength(0);
    expect(screen.getAllByRole("button", { name: "Try again" })).not.toHaveLength(0);
  });
});
