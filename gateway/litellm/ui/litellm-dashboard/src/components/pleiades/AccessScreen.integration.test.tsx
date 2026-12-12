import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import AccessScreen from "./AccessScreen";
import { renderWithClient, stubFetch } from "./PleiadesTestUtils";

const LIST = {
  entries: [
    { id: 1, cidr: "10.0.0.0/24", description: "office", created_by: "admin", created_at: null },
    { id: 2, cidr: "198.51.100.7/32", description: "home", created_by: "admin", created_at: null },
  ],
  using_bootstrap: false,
  bootstrap_ranges: [],
  client_ip: "10.0.0.5",
};

afterEach(() => vi.unstubAllGlobals());

describe("AccessScreen", () => {
  it("asks for confirmation before removing the entry that covers the administrator's own address", async () => {
    const calls = stubFetch((call) => {
      if (call.method === "GET") return { body: LIST };
      if (call.url.endsWith("/ip-allowlist/1")) {
        return { status: 409, body: { error: "confirmation_required", message: "covers you", details: {} } };
      }
      if (call.url.endsWith("/ip-allowlist/1?confirm_self_removal=true")) return { body: { removed: true } };
      return undefined;
    });
    renderWithClient(<AccessScreen />);

    await userEvent.click(await screen.findByRole("button", { name: "Remove 10.0.0.0/24" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("10.0.0.0/24");
    expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(1);

    await userEvent.click(screen.getByRole("button", { name: "Remove it anyway" }));

    await vi.waitFor(() =>
      expect(calls.filter((c) => c.method === "DELETE").map((c) => c.url)).toEqual([
        "/pleiades/admin/ip-allowlist/1",
        "/pleiades/admin/ip-allowlist/1?confirm_self_removal=true",
      ]),
    );
    await vi.waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
  });

  it("removes an entry that does not cover the administrator with a single request", async () => {
    const calls = stubFetch((call) => (call.method === "GET" ? { body: LIST } : { body: { removed: true } }));
    renderWithClient(<AccessScreen />);

    await userEvent.click(await screen.findByRole("button", { name: "Remove 198.51.100.7/32" }));

    await vi.waitFor(() => expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(1));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("sends the new range and description", async () => {
    const calls = stubFetch((call) => (call.method === "GET" ? { body: LIST } : { status: 201, body: {} }));
    renderWithClient(<AccessScreen />);

    await userEvent.type(await screen.findByLabelText("Address or range"), "203.0.113.0/24");
    await userEvent.type(screen.getByLabelText("Description"), "branch");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));

    await vi.waitFor(() =>
      expect(calls.find((c) => c.method === "POST")?.body).toEqual({ cidr: "203.0.113.0/24", description: "branch" }),
    );
  });
});
