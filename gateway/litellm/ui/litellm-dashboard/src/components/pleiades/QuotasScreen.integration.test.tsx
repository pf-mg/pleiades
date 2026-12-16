import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderWithClient, stubFetch } from "./PleiadesTestUtils";
import QuotasScreen from "./QuotasScreen";

const QUOTAS = {
  defaults: { "5h": 1000, week: null, month: null },
  users: [
    {
      email: "ana@example.com",
      windows: {
        "5h": { used: 500, limit: 1000, exceeded: false },
        week: { used: 3000, limit: 2000, exceeded: true },
        month: { used: 10, limit: null, exceeded: false },
      },
      limits: { "5h": null, week: 2000, month: null },
    },
  ],
  local_usage: [
    { worker_id: "w9", worker_name: "ana-laptop", email: "ana@example.com", requests: 1200, input_tokens: 5000, output_tokens: 700 },
  ],
};

const serve = () => stubFetch((call) => (call.method === "GET" ? { body: QUOTAS } : { body: { ok: true } }));

afterEach(() => vi.unstubAllGlobals());

describe("QuotasScreen", () => {
  it("shows the use of each window against its limit, capped at full when the limit is exceeded", async () => {
    serve();
    renderWithClient(<QuotasScreen />);

    expect(await screen.findByText("500 / 1,000")).toBeInTheDocument();
    expect(screen.getByText("3,000 / 2,000")).toBeInTheDocument();
    expect(screen.getByText("10 / no limit")).toBeInTheDocument();

    expect(screen.getByRole("progressbar", { name: "5 hours of ana@example.com" })).toHaveAttribute("aria-valuenow", "50");
    expect(screen.getByRole("progressbar", { name: "Week of ana@example.com" })).toHaveAttribute("aria-valuenow", "100");
    expect(screen.queryByRole("progressbar", { name: "Month of ana@example.com" })).not.toBeInTheDocument();
  });

  it("lists the use of personal workers apart from the quota table", async () => {
    serve();
    renderWithClient(<QuotasScreen />);

    expect(await screen.findByText("ana-laptop")).toBeInTheDocument();
    expect(screen.getByText("1,200")).toBeInTheDocument();
    expect(screen.getByText("Use on a person's own worker does not count against quotas. It is shown apart.")).toBeInTheDocument();
  });

  it("loads the current limits of the person into the form and saves an edited limit", async () => {
    const calls = serve();
    renderWithClient(<QuotasScreen />);

    await userEvent.click(await screen.findByRole("button", { name: "Adjust the limits of ana@example.com" }));
    expect(screen.getByLabelText("E-mail")).toHaveValue("ana@example.com");
    expect(screen.getByLabelText("Limit of Week")).toHaveValue("2000");

    fireEvent.change(screen.getByLabelText("Limit of 5 hours"), { target: { value: "800" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    await vi.waitFor(() => expect(calls.find((c) => c.method === "PUT")).toBeDefined());
    const put = calls.find((c) => c.method === "PUT");
    expect(put?.url).toBe("/pleiades/admin/quotas/ana%40example.com");
    expect(put?.body).toEqual({ limits: { "5h": 800, week: 2000, month: null } });
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
  });

  it("refuses a negative limit without sending a request", async () => {
    const calls = serve();
    renderWithClient(<QuotasScreen />);

    await userEvent.click(await screen.findByRole("button", { name: "Adjust the limits of ana@example.com" }));
    fireEvent.change(screen.getByLabelText("Limit of Month"), { target: { value: "-5" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Use an e-mail address and numbers that are not negative");
    expect(calls.filter((c) => c.method === "PUT")).toHaveLength(0);
  });

  it("removes the adjustment of the typed e-mail address", async () => {
    const calls = serve();
    renderWithClient(<QuotasScreen />);

    fireEvent.change(await screen.findByLabelText("E-mail"), { target: { value: "bia@example.com" } });
    await userEvent.click(screen.getByRole("button", { name: "Remove the adjustment" }));

    await vi.waitFor(() => expect(calls.find((c) => c.method === "DELETE")?.url).toBe("/pleiades/admin/quotas/bia%40example.com"));
  });
});
