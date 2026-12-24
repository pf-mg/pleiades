import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import i18n from "i18next";
import { afterEach, describe, expect, it, vi } from "vitest";
import ptBR from "@/i18n/locales/pt-BR.json";
import { renderWithClient, stubFetch, type RecordedCall } from "./PleiadesTestUtils";
import UserDetailScreen from "./UserDetailScreen";

i18n.addResourceBundle("pt-BR", "translation", ptBR, true, true);

const ANA = "11111111-1111-4111-8111-111111111111";
const BOB = "22222222-2222-4222-8222-222222222222";
const GHOST = "44444444-4444-4444-8444-444444444444";
const ALIAS = "33333333-3333-4333-8333-333333333333";

const usage = (used: number, limit: number | null) => ({ used, limit, remaining: limit === null ? null : Math.max(limit - used, 0), exceeded: limit !== null && used >= limit });

const detail = (userId: string, known: boolean) => ({
  user_id: userId,
  override: known ? { "5h": null, week: 2000, month: null } : null,
  defaults: { "5h": 1000, week: null, month: null },
  effective: { "5h": 1000, week: 2000, month: null },
  known,
  identity: known ? { email: "ana@example.com", name: "Ana Silva", first_seen_at: "2030-01-01T00:00:00Z", last_seen_at: "2030-01-02T10:00:00Z" } : null,
  key: known ? { exists: true, created_at: "2030-01-01T00:00:00Z", expires_at: null, last_used_at: "2030-01-02T09:00:00Z" } : null,
  windows: { "5h": usage(500, 1000), week: usage(3000, 2000), month: usage(10, null) },
  limits: { "5h": 1000, week: 2000, month: null },
  in_flight: { count: 2, weighted_tokens: 40 },
  duplicates: known ? [{ user_id: ALIAS, email: "ana+work@example.com" }] : [],
  audit: {
    available: true,
    records: known
      ? [
          { id: 2, at: "2030-01-02T08:00:00Z", actor: "admin@example.com", action: "quota.override_deleted", target: userId, result: "success", details: {} },
          { id: 1, at: "2030-01-01T08:00:00Z", actor: "admin@example.com", action: "quota.override_set", target: userId, result: "success", details: { limit_5h: null, limit_week: 2000, limit_month: null } },
        ]
      : [],
  },
});

const base = (overrides: Partial<{ put: { status: number; body: unknown }; missing: boolean }> = {}) => (call: RecordedCall) => {
  const { pathname } = new URL(call.url, "http://localhost");
  if (pathname === `/pleiades/admin/quotas/${GHOST}`) return { status: 404, body: { error: "not_found", message: "no", details: {} } };
  if (call.method === "PUT") return overrides.put ?? { body: { ok: true } };
  if (call.method === "DELETE") return { body: { ok: true } };
  if (pathname === `/pleiades/admin/quotas/${ANA}`) return { body: detail(ANA, true) };
  if (pathname === `/pleiades/admin/quotas/${BOB}`) return { body: detail(BOB, false) };
  if (pathname === "/pleiades/admin/usage/series") {
    return { body: { days: 7, user_id: ANA, series: [{ day: "2030-01-02", requests: 2, input_tokens: 10, output_tokens: 20, weighted_tokens: 400, active_users: 1 }] } };
  }
  if (pathname === "/pleiades/admin/usage/by-model") {
    return { body: { days: 7, user_id: ANA, models: [{ model: "qwen3", requests: 3, input_tokens: 10, output_tokens: 20, weighted_tokens: 75 }] } };
  }
  return undefined;
};

const TEXT = {
  en: { windows: "Limits per window", note: "The Gateway only sees the key when it is used", unknown: "Unknown user", notFound: "User not found", back: "Back to the list", refused: "The Gateway refused the request. Check the values and try again." },
  "pt-BR": { windows: "Limites por janela", note: "O Gateway só vê a chave quando ela é usada", unknown: "Usuário desconhecido", notFound: "Usuário não encontrado", back: "Voltar para a lista", refused: "O Gateway recusou a requisição. Confira os valores e tente de novo." },
} as const;

afterEach(async () => {
  vi.unstubAllGlobals();
  document.documentElement.classList.remove("dark");
  await i18n.changeLanguage("en");
});

describe.each(["light", "dark"])("UserDetailScreen in the %s theme", (theme) => {
  describe.each(["en", "pt-BR"] as const)("in %s", (language) => {
    const text = TEXT[language];
    const setup = async (userId: string, responder = base()) => {
      document.documentElement.classList.toggle("dark", theme === "dark");
      await i18n.changeLanguage(language);
      const calls = stubFetch(responder);
      renderWithClient(<UserDetailScreen userId={userId} />);
      return calls;
    };

    it("shows identity, key facts with the note, windows, duplicates and the latest audit events", async () => {
      await setup(ANA);
      expect(await screen.findByText(text.windows)).toBeInTheDocument();
      expect(screen.getByRole("heading", { name: "Ana Silva" })).toBeInTheDocument();
      expect(screen.getByText(ANA)).toBeInTheDocument();
      expect(screen.getByText("ana@example.com")).toBeInTheDocument();
      expect(screen.getByText(new RegExp(text.note))).toBeInTheDocument();
      expect(screen.getByText(language === "en" ? "3,000 / 2,000" : "3.000 / 2.000")).toBeInTheDocument();
      const duplicate = screen.getByRole("link", { name: "ana+work@example.com" });
      expect(duplicate).toHaveAttribute("href", `?user=${ALIAS}`);
      expect(await screen.findByText("qwen3")).toBeInTheDocument();
      expect(screen.getByRole("link", { name: text.back })).toHaveAttribute("href", "?");
      const rows = screen.getAllByRole("row").filter((row) => row.textContent?.includes("admin@example.com"));
      expect(rows).toHaveLength(2);
    });

    it("shows a user with usage and no identity record as unknown, with the user id", async () => {
      await setup(BOB);
      expect(await screen.findByRole("heading", { name: text.unknown })).toBeInTheDocument();
      expect(screen.getByText(BOB)).toBeInTheDocument();
      expect(screen.queryByText("ana@example.com")).not.toBeInTheDocument();
    });

    it("shows the not-found state with the way back when the Gateway does not know the user", async () => {
      await setup(GHOST);
      expect(await screen.findByRole("heading", { name: text.notFound })).toBeInTheDocument();
      expect(screen.getByRole("link", { name: text.back })).toBeInTheDocument();
    });

    it("shows the Gateway refusal of an override by its error code in the panel language", async () => {
      const calls = await setup(ANA, base({ put: { status: 400, body: { error: "invalid_request", message: "raw english detail", details: {} } } }));
      await screen.findByText(text.windows);
      fireEvent.change(screen.getByLabelText(/(5 hours|5 horas)$/, { selector: "input" }), { target: { value: "800" } });
      await userEvent.click(screen.getByRole("button", { name: /^(Save|Salvar)$/ }));
      const alert = await screen.findByRole("alert");
      expect(alert).toHaveTextContent(text.refused);
      expect(within(alert).queryByText("raw english detail")).not.toBeInTheDocument();
      expect(calls.filter((c) => c.method === "PUT")).toHaveLength(1);
    });
  });
});

describe("UserDetailScreen override form", () => {
  it("saves the three limits to the user id route", async () => {
    const calls = stubFetch(base());
    renderWithClient(<UserDetailScreen userId={ANA} />);
    await screen.findByText("Limits per window");
    expect(screen.getByLabelText("Limit of Week")).toHaveValue("2000");
    fireEvent.change(screen.getByLabelText("Limit of 5 hours"), { target: { value: "800" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await vi.waitFor(() => expect(calls.find((c) => c.method === "PUT")).toBeDefined());
    const put = calls.find((c) => c.method === "PUT");
    expect(put?.url).toBe(`/pleiades/admin/quotas/${ANA}`);
    expect(put?.body).toEqual({ limits: { "5h": 800, week: 2000, month: null } });
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
  });

  it.each(["-5", "abc"])("refuses %s before it sends anything", async (value) => {
    const calls = stubFetch(base());
    renderWithClient(<UserDetailScreen userId={ANA} />);
    await screen.findByText("Limits per window");
    fireEvent.change(screen.getByLabelText("Limit of Month"), { target: { value } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Use numbers that are not negative");
    expect(calls.filter((c) => c.method === "PUT")).toHaveLength(0);
  });

  it("removes the override of the user id", async () => {
    const calls = stubFetch(base());
    renderWithClient(<UserDetailScreen userId={ANA} />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove the adjustment" }));
    await vi.waitFor(() => expect(calls.find((c) => c.method === "DELETE")?.url).toBe(`/pleiades/admin/quotas/${ANA}`));
  });

  it("does not call the Gateway for a user id that is not a UUID", async () => {
    const calls = stubFetch(base());
    renderWithClient(<UserDetailScreen userId="ana@example.com" />);
    expect(await screen.findByRole("heading", { name: "User not found" })).toBeInTheDocument();
    expect(calls).toEqual([]);
  });
});
