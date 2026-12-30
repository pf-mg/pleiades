import { describe, expect, it } from "vitest";
import { PRE_PAINT_THEME_SCRIPT, THEME_STORAGE_KEY } from "./themeScript";
import { resolveTheme, type Theme } from "@/i18n/resolve";

type FakeRoot = {
  classList: { add: (name: string) => void; remove: (...names: string[]) => void };
  style: { colorScheme: string };
  classes: Set<string>;
};

const run = (stored: string | null | "throws", system: Theme | "missing") => {
  const classes = new Set<string>(["light", "dark"]);
  const root: FakeRoot = {
    classes,
    classList: {
      add: (name) => void classes.add(name),
      remove: (...names) => names.forEach((name) => classes.delete(name)),
    },
    style: { colorScheme: "" },
  };
  const localStorage = {
    getItem: (key: string) => {
      if (stored === "throws") throw new Error("blocked");
      return key === THEME_STORAGE_KEY ? stored : null;
    },
  };
  const matchMedia = (query: string) => {
    if (system === "missing") throw new Error("unsupported");
    return { matches: query.includes("dark") && system === "dark" };
  };
  new Function("localStorage", "matchMedia", "document", PRE_PAINT_THEME_SCRIPT)(localStorage, matchMedia, {
    documentElement: root,
  });
  return root;
};

describe("pre-paint theme script", () => {
  it.each<[string | null, Theme]>([
    [null, "dark"],
    [null, "light"],
    ["light", "dark"],
    ["dark", "light"],
    ["system", "dark"],
    ["junk", "light"],
  ])("with stored %j and system %s gives the theme the resolver gives", (stored, system) => {
    const root = run(stored, system);
    const expected = resolveTheme(system, stored);
    expect([...root.classes]).toEqual([expected]);
    expect(root.style).toEqual({ colorScheme: expected });
  });

  it("uses light when storage and matchMedia are both unavailable", () => {
    expect([...run("throws", "missing").classes]).toEqual(["light"]);
  });

  it("is small enough to stay inline", () => {
    expect(PRE_PAINT_THEME_SCRIPT.length).toBeLessThan(600);
  });
});
