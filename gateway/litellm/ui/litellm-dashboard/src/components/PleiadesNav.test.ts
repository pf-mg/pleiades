import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { legacyPageRedirectHref } from "@/app/(dashboard)/legacyPageRoutes";
import { customerPortalGroups, pleiadesGroup } from "./PleiadesNav";
import { pageDescriptions } from "./page_metadata";
import en from "@/i18n/locales/en.json";

const SRC = join(__dirname, "..");
const APP = join(SRC, "app", "(dashboard)");
const REMOVED = ["workers", "allocations", "benchmarks"].map((name) => `pleiades-${name}`);

const sourceFiles = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sourceFiles(path);
    return /\.(tsx?|json)$/.test(entry.name) && !/\.test\.tsx?$/.test(entry.name) ? [path] : [];
  });

describe("Pleiades navigation", () => {
  const items = [...pleiadesGroup.items, ...customerPortalGroups.flatMap((group) => group.items)];

  it.each(items.map((item) => [item.key, item.page]))("menu entry %s resolves to an existing page", (_key, page) => {
    expect(existsSync(join(APP, page, "page.tsx"))).toBe(true);
  });

  it("offers the Workers page as pleiades-fleet and keeps the other Pleiades pages", () => {
    expect(pleiadesGroup.items.map((item) => item.page)).toEqual([
      "pleiades-cluster",
      "pleiades-fleet",
      "pleiades-models",
      "pleiades-quotas",
      "pleiades-auto",
      "pleiades-backends",
      "pleiades-access",
      "pleiades-audit",
    ]);
  });

  it("gives every Pleiades page a title, a description and a deep link", () => {
    for (const item of pleiadesGroup.items) {
      expect(en.pleiades.nav).toHaveProperty(item.label.replace("pleiades.nav.", ""));
      expect(pageDescriptions[item.page]).toBeDefined();
      expect(legacyPageRedirectHref(new URLSearchParams({ page: item.page }))).not.toBeNull();
    }
  });

  it.each(REMOVED)("has no page, menu entry or redirect for %s", (key) => {
    expect(existsSync(join(APP, key))).toBe(false);
    expect(items.map((item) => item.page)).not.toContain(key);
    expect(pageDescriptions[key]).toBeUndefined();
    expect(legacyPageRedirectHref(new URLSearchParams({ page: key }))).toBeNull();
  });

  it("keeps the three removed keys and their screens out of the Panel source", () => {
    const screens = ["WorkerCodes", "Allocations", "Benchmarks"].map((name) => `${name}Screen`);
    const names = [...REMOVED, ...screens];
    const hits = sourceFiles(SRC).flatMap((file) => {
      const text = readFileSync(file, "utf8");
      return names.filter((name) => text.includes(name)).map((name) => `${file.slice(SRC.length)}: ${name}`);
    });
    expect(hits).toEqual([]);
  });
});
