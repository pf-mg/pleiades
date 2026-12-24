import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithClient, stubFetch, type RecordedCall } from "./PleiadesTestUtils";
import { QuotasOverview } from "./QuotasScreen";

const ANA = "11111111-1111-4111-8111-111111111111";
const BOB = "22222222-2222-4222-8222-222222222222";
const ANA_ALIAS = "33333333-3333-4333-8333-333333333333";

const usage = (used: number, limit: number | null) => ({ used, limit, remaining: limit === null ? null : Math.max(limit - used, 0), exceeded: limit !== null && used >= limit });

const USERS = [
  {
    user_id: ANA,
    email: "ana@example.com",
    name: "Ana Silva",
    first_seen_at: "2030-01-01T00:00:00Z",
    last_seen_at: "2030-01-02T10:00:00Z",
    windows: { "5h": usage(500, 1000), week: usage(3000, 2000), month: usage(10, null) },
    limits: { "5h": 1000, week: 2000, month: null },
    override: { "5h": null, week: 2000, month: null },
    duplicates: [{ user_id: ANA_ALIAS, email: "ana+work@example.com" }],
  },
  {
    user_id: BOB,
    email: null,
    name: null,
    first_seen_at: null,
    last_seen_at: null,
    windows: { "5h": usage(5, 1000), week: usage(6, null), month: usage(7, null) },
    limits: { "5h": 1000, week: null, month: null },
    override: null,
    duplicates: [],
  },
];

const list = (page: number, total = 60) => ({
  unit: "weighted_tokens",
  timezone: "UTC",
  defaults: { "5h": 1000, week: null, month: null },
  page,
  page_size: 25,
  total,
  sort: "name",
  order: "asc",
  users: USERS,
  local_usage: [
    { worker_id: "w9", worker_name: "ana-laptop", user_id: ANA, email: "ana@example.com", requests: 1200, input_tokens: 5000, output_tokens: 700 },
  ],
});

const day = (date: string, weighted: number) => ({ day: date, requests: 2, input_tokens: 10, output_tokens: 20, weighted_tokens: weighted, active_users: 1 });

const respond = (call: RecordedCall) => {
  const { pathname, searchParams } = new URL(call.url, "http://localhost");
  if (pathname === "/pleiades/admin/quotas") return { body: list(Number(searchParams.get("page") ?? "1")) };
  if (pathname === "/pleiades/admin/usage/summary") {
    return { body: { days: 7, user_id: null, requests: 4321, input_tokens: 1000, output_tokens: 500, real_tokens: 1500, weighted_tokens: 9000, active_users: 7 } };
  }
  if (pathname === "/pleiades/admin/usage/series") {
    return { body: { days: 7, user_id: null, series: [day("2030-01-01", 100), day("2030-01-02", 400)] } };
  }
  if (pathname === "/pleiades/admin/usage/by-model") {
    return { body: { days: 7, user_id: null, models: [{ model: "qwen3", requests: 3, input_tokens: 10, output_tokens: 20, weighted_tokens: 75 }, { model: "llama", requests: 1, input_tokens: 1, output_tokens: 2, weighted_tokens: 25 }] } };
  }
  if (pathname === "/pleiades/admin/usage/top") {
    return { body: { days: 7, user_id: null, users: [{ user_id: ANA, email: "ana@example.com", name: "Ana Silva", requests: 3, input_tokens: 1, output_tokens: 1, weighted_tokens: 800 }] } };
  }
  if (pathname === "/pleiades/admin/usage/export") return { body: "user_id,email\n" };
  return undefined;
};

const gets = (calls: RecordedCall[], path: string) => calls.filter((c) => c.url.startsWith(path));
const lastList = (calls: RecordedCall[]) => new URL(gets(calls, "/pleiades/admin/quotas?").at(-1)!.url, "http://localhost").searchParams;

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => "blob:usage");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  vi.unstubAllGlobals();
  document.documentElement.classList.remove("dark");
});

describe("QuotasScreen", () => {
  it("shows the summary cards, the daily chart with its text table, the use per model and the top users", async () => {
    stubFetch(respond);
    renderWithClient(<QuotasOverview />);
    expect(await screen.findByText("9,000")).toBeInTheDocument();
    expect(screen.getByText("1,500")).toBeInTheDocument();
    expect(screen.getByText("4,321")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Weighted tokens per day over the last 7 days" })).toBeInTheDocument();
    const table = await screen.findByText("Show as a table");
    expect(table).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "400" })).toBeInTheDocument();
    expect(await screen.findByText("qwen3")).toBeInTheDocument();
    expect(screen.getByText("75%")).toBeInTheDocument();
    const top = screen.getByRole("list");
    expect(within(top).getByRole("link", { name: "Ana Silva" })).toHaveAttribute("href", `?user=${ANA}`);
  });

  it("asks the Gateway for the chosen range", async () => {
    const calls = stubFetch(respond);
    renderWithClient(<QuotasOverview />);
    await screen.findByText("9,000");
    await userEvent.click(screen.getByRole("button", { name: "Last 90 days" }));
    await vi.waitFor(() => expect(gets(calls, "/pleiades/admin/usage/summary?days=90")).not.toHaveLength(0));
    expect(gets(calls, "/pleiades/admin/usage/top?days=90")).not.toHaveLength(0);
  });

  it.each(["light", "dark"])("marks over-limit, unknown and duplicate users with text in the %s theme", async (theme) => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    stubFetch(respond);
    renderWithClient(<QuotasOverview />);
    expect(await screen.findByText("Over the limit: Week")).toBeInTheDocument();
    expect(screen.getByText("Unknown user")).toBeInTheDocument();
    expect(screen.getByText("Possible duplicate account")).toBeInTheDocument();
    expect(screen.getByText("3,000 / 2,000")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Week of Ana Silva" })).toHaveAttribute("aria-valuenow", "100");
    expect(screen.getAllByText("Over the limit: Week")).toHaveLength(1);
  });

  it("searches, sorts, pages and changes the page size through the list route", async () => {
    const calls = stubFetch(respond);
    renderWithClient(<QuotasOverview />);
    await screen.findByText("Over the limit: Week");
    expect(lastList(calls).get("page_size")).toBe("25");
    fireEvent.change(screen.getByLabelText("Search by e-mail, name or user id"), { target: { value: "ana" } });
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    await vi.waitFor(() => expect(lastList(calls).get("search")).toBe("ana"));
    await userEvent.click(screen.getByRole("button", { name: "Sort by Week" }));
    await vi.waitFor(() => expect(lastList(calls).get("sort")).toBe("used_week"));
    expect(lastList(calls).get("order")).toBe("asc");
    await userEvent.click(screen.getByRole("button", { name: "Sort by Week" }));
    await vi.waitFor(() => expect(lastList(calls).get("order")).toBe("desc"));
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await vi.waitFor(() => expect(lastList(calls).get("page")).toBe("2"));
    expect(await screen.findByText("Page 2 of 3")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Rows per page"), { target: { value: "100" } });
    await vi.waitFor(() => expect(lastList(calls).get("page_size")).toBe("100"));
    expect(lastList(calls).get("page")).toBe("1");
  });

  it("downloads the export of the chosen range and search filter", async () => {
    const calls = stubFetch(respond);
    renderWithClient(<QuotasOverview />);
    await screen.findByText("Over the limit: Week");
    fireEvent.change(screen.getByLabelText("Search by e-mail, name or user id"), { target: { value: "ana" } });
    await userEvent.click(screen.getByRole("button", { name: "Search" }));
    await vi.waitFor(() => expect(lastList(calls).get("search")).toBe("ana"));
    await userEvent.click(screen.getByRole("button", { name: "Last 30 days" }));
    await userEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    await vi.waitFor(() => expect(gets(calls, "/pleiades/admin/usage/export")).toHaveLength(1));
    const exported = new URL(gets(calls, "/pleiades/admin/usage/export")[0].url, "http://localhost").searchParams;
    expect(exported.get("days")).toBe("30");
    expect(exported.get("search")).toBe("ana");
    expect(exported.get("sort")).toBe("name");
    await vi.waitFor(() => expect(URL.createObjectURL).toHaveBeenCalledTimes(1));
  });

  it("never asks for a quota by e-mail", async () => {
    const calls = stubFetch(respond);
    renderWithClient(<QuotasOverview />);
    await screen.findByText("Over the limit: Week");
    expect(calls.filter((c) => /\/pleiades\/admin\/quotas\/[^?]/.test(c.url))).toEqual([]);
  });

  it("shows the Gateway error and a retry button when the list fails", async () => {
    stubFetch((call) => (call.url.startsWith("/pleiades/admin/quotas?") ? { status: 500, body: { error: "internal_error", message: "boom", details: {} } } : respond(call)));
    renderWithClient(<QuotasOverview />);
    expect(await screen.findAllByText("boom")).not.toHaveLength(0);
    expect(screen.getAllByRole("button", { name: "Try again" }).length).toBeGreaterThan(0);
  });

  it("lists the use of personal workers apart from the quota table", async () => {
    stubFetch(respond);
    renderWithClient(<QuotasOverview />);
    expect(await screen.findByText("ana-laptop")).toBeInTheDocument();
    expect(screen.getByText("1,200")).toBeInTheDocument();
  });
});
