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
});
