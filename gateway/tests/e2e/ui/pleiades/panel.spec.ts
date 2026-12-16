import { expect, test, type Page } from "@playwright/test";

const PANEL_URL = process.env.PLEIADES_E2E_PANEL_URL;
const USERNAME = process.env.PLEIADES_E2E_USERNAME;
const PASSWORD = process.env.PLEIADES_E2E_PASSWORD;
const ENGLISH = "IP allowlist";
const PORTUGUESE = "Lista de IPs";
const LANGUAGE_KEY = "pleiades_language";

test.skip(
  !PANEL_URL || !USERNAME || !PASSWORD,
  "Set PLEIADES_E2E_PANEL_URL, PLEIADES_E2E_USERNAME and PLEIADES_E2E_PASSWORD to run against a stack with the development Keycloak",
);

async function signIn(page: Page): Promise<void> {
  const origin = new URL(PANEL_URL ?? "").origin;
  await page.goto("/pleiades/sso/login");
  await expect(page, "the panel sends the browser to the identity provider").not.toHaveURL((url) => url.origin === origin);
  await page.getByLabel("Username or email").fill(USERNAME ?? "");
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD ?? "");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await page.waitForURL((url) => url.origin === origin && url.pathname.startsWith("/ui"));
}

async function chooseLanguage(page: Page, option: RegExp): Promise<void> {
  await page.getByRole("button", { name: /Account menu|Menu da conta/ }).click();
  await page.locator("#account-menu-language").click();
  await page.getByRole("option", { name: option }).click();
  await page.waitForLoadState("load");
}

test.beforeEach(async ({ page }) => {
  await signIn(page);
});

test("SSO login through the development Keycloak opens the panel and authorizes the administration API", async ({ page }) => {
  const cluster = page.waitForResponse((response) => new URL(response.url()).pathname === "/pleiades/admin/cluster");
  await page.goto("/ui/pleiades-cluster");

  expect((await cluster).status()).toBe(200);
  await expect(page.getByRole("heading", { level: 1, name: "Cluster" })).toBeVisible();
});

test("the language switch changes the panel between pt-BR and en and remembers the choice", async ({ page }) => {
  await page.goto("/ui/pleiades-access");
  await expect(page.getByRole("heading", { level: 1, name: PORTUGUESE })).toBeVisible();
  expect(await page.evaluate((key) => window.localStorage.getItem(key), LANGUAGE_KEY)).toBeNull();

  await chooseLanguage(page, /^English/);
  await expect(page.getByRole("heading", { level: 1, name: ENGLISH })).toBeVisible();
  expect(await page.evaluate((key) => window.localStorage.getItem(key), LANGUAGE_KEY)).toBe("en");

  await page.goto("/ui/pleiades-access");
  await expect(page.getByRole("heading", { level: 1, name: ENGLISH })).toBeVisible();

  await chooseLanguage(page, /^Português/);
  await expect(page.getByRole("heading", { level: 1, name: PORTUGUESE })).toBeVisible();
  expect(await page.evaluate((key) => window.localStorage.getItem(key), LANGUAGE_KEY)).toBe("pt-BR");
});

test("the IP allowlist screen lists the entries and the address of the administrator", async ({ page }) => {
  const list = page.waitForResponse((response) => new URL(response.url()).pathname === "/pleiades/admin/ip-allowlist");
  await page.goto("/ui/pleiades-access");

  const body: { entries: { cidr: string }[]; using_bootstrap: boolean; bootstrap_ranges: string[]; client_ip: string } = await (
    await list
  ).json();
  expect(body.client_ip, "the gateway reports the address the browser connects from").not.toBe("");
  await expect(page.getByText(body.client_ip, { exact: false }).first()).toBeVisible();

  if (body.entries.length > 0) {
    for (const entry of body.entries) await expect(page.getByRole("cell", { name: entry.cidr, exact: true })).toBeVisible();
    return;
  }
  expect(body.using_bootstrap, "an empty list means the initial ranges apply").toBe(true);
  for (const range of body.bootstrap_ranges) await expect(page.getByText(range, { exact: false }).first()).toBeVisible();
});
