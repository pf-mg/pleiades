import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import en from "./en.json";
import ptBR from "./pt-BR.json";

type Tree = { [key: string]: string | Tree };

const leaves = (tree: Tree, prefix = ""): string[] =>
  Object.entries(tree).flatMap(([key, value]) =>
    typeof value === "string" ? [`${prefix}${key}`] : leaves(value, `${prefix}${key}.`),
  );

const base = (key: string) => key.replace(/_(zero|one|two|few|many|other)$/, "");

const sourceFiles = (dir: string): string[] =>
  readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    if (entry.isDirectory()) return sourceFiles(join(dir, entry.name));
    return /\.tsx?$/.test(entry.name) && !/\.test\./.test(entry.name) ? [join(dir, entry.name)] : [];
  });

describe("Pleiades screens texts", () => {
  const english = leaves(en.pleiades as Tree);
  const portuguese = new Set(leaves(ptBR.pleiades as Tree).map(base));

  it("are translated to Portuguese, key by key", () => {
    expect(english.map(base).filter((key) => !portuguese.has(key))).toEqual([]);
  });

  it("are all used with a key that exists in English", () => {
    const known = new Set(english.map((key) => `pleiades.${base(key)}`));
    const used = sourceFiles(join(__dirname, "../../components/pleiades"))
      .concat(sourceFiles(join(__dirname, "../../app/(dashboard)")).filter((file) => file.includes("pleiades-")))
      .flatMap((file) => [...readFileSync(file, "utf8").matchAll(/["'`](pleiades\.[A-Za-z0-9_.]+)["'`]/g)].map((m) => m[1]))
      .filter((key) => !key.endsWith(".") && !key.includes("${"));
    expect(used.filter((key) => !known.has(key) && ![...known].some((k) => k.startsWith(`${key}.`)))).toEqual([]);
  });
  describe("Quotas page and User_Detail", () => {
    const componentDir = join(__dirname, "../../components/pleiades");
    const files = ["QuotasScreen.tsx", "UserDetailScreen.tsx", "QuotaParts.tsx"];
    const source = files.map((file) => readFileSync(join(componentDir, file), "utf8")).join("\n");

    it("keeps its component files under the scanned directory", () => {
      const scanned = new Set(sourceFiles(componentDir).map((file) => file.split(/[\\/]/).pop()));
      expect(files.filter((file) => !scanned.has(file))).toEqual([]);
    });

    it("uses every pleiades.quotas key of English in one of its components", () => {
      const keys = leaves(en.pleiades.quotas as Tree, "pleiades.quotas.").map(base);
      const shared = readFileSync(join(componentDir, "PleiadesShared.tsx"), "utf8");
      expect(keys.filter((key) => !source.includes(`"${key}"`) && !shared.includes(`"${key}"`))).toEqual([]);
    });

    it("translates the error codes it shows, including too_many_requests, in both languages", () => {
      expect(en.pleiades.errors.too_many_requests).toBeTruthy();
      expect(ptBR.pleiades.errors.too_many_requests).toBeTruthy();
      expect(Object.keys(ptBR.pleiades.errors).sort()).toEqual(Object.keys(en.pleiades.errors).sort());
    });

    it("keeps the new texts out of zh-CN, which has no pleiades namespace", () => {
      const zh = JSON.parse(readFileSync(join(__dirname, "zh-CN.json"), "utf8")) as { pleiades?: unknown };
      expect(zh.pleiades).toBeUndefined();
    });
  });});
