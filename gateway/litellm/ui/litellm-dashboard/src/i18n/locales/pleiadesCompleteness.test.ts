import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import en from "./en.json";
import esES from "./es-ES.json";
import ptBR from "./pt-BR.json";
import zhCN from "./zh-CN.json";

type Tree = { [key: string]: string | Tree };

const leaves = (tree: Tree, prefix = ""): [string, string][] =>
  Object.entries(tree).flatMap(([key, value]) => (typeof value === "string" ? [[`${prefix}${key}`, value] as [string, string]] : leaves(value, `${prefix}${key}.`)));

const placeholders = (text: string): string => [...new Set([...text.matchAll(/\{\{\s*(\w+)\s*\}\}/g)].map((match) => match[1]))].sort().join(",");

const english = new Map(leaves(en.pleiades as Tree));
const portuguese = new Map(leaves(ptBR.pleiades as Tree));

const GATEWAY_ERROR_CODES = resolve(__dirname, "../../../../../../..", "server/admin/error_codes.py");
const NEW_GROUPS = ["detail", "useScope", "opState", "opKind", "errors", "models", "fleet", "pause", "updateState", "cluster", "backends", "workerAdmin"];

const gatewayCodes = (): string[] => {
  const source = readFileSync(GATEWAY_ERROR_CODES, "utf8");
  const body = source.slice(source.indexOf("ERROR_CODES"), source.indexOf(")", source.indexOf("ERROR_CODES")));
  return [...body.matchAll(/"([a-z_]+)"/g)].map((match) => match[1]);
};

describe("Pleiades Panel text completeness", () => {
  it("holds in pt-BR every key of English, with the same placeholders", () => {
    const missing = [...english.keys()].filter((key) => !portuguese.has(key));
    const mismatched = [...english].filter(([key, text]) => portuguese.has(key) && placeholders(text) !== placeholders(portuguese.get(key) ?? ""));
    expect(missing).toEqual([]);
    expect(mismatched.map(([key]) => key)).toEqual([]);
  });

  it("holds no pt-BR key that English lacks, so no key is orphaned", () => {
    const portugueseOnlyPlural = /_many$/;
    expect([...portuguese.keys()].filter((key) => !english.has(key) && !portugueseOnlyPlural.test(key))).toEqual([]);
  });

  it("has the same plural forms in both languages", () => {
    const forms = (map: Map<string, string>) => [...map.keys()].filter((key) => /_(one|other)$/.test(key)).sort();
    expect(forms(portuguese)).toEqual(forms(english));
  });

  it.each(NEW_GROUPS)("gives no empty text under pleiades.%s in either language", (group) => {
    const empty = [english, portuguese].flatMap((map) => [...map].filter(([key, text]) => key.startsWith(`${group}.`) && text.trim() === "").map(([key]) => key));
    expect(empty).toEqual([]);
  });

  it("translates every Error_Code of the Gateway routes and worker_updating in both languages", () => {
    const codes = [...gatewayCodes(), "worker_updating"];
    expect(codes.length).toBeGreaterThan(20);
    const missing = codes.flatMap((code) => [`errors.${code}`].filter((key) => !english.get(key)?.trim() || !portuguese.get(key)?.trim()));
    expect(missing).toEqual([]);
  });

  it("translates the error codes that an operation result can carry", () => {
    const missing = ["stalled", "timeout", "worker_lost", "worker_updating", "unknown", "codeDetail"].filter((code) => !english.get(`errors.${code}`) || !portuguese.get(`errors.${code}`));
    expect(missing).toEqual([]);
  });

  it("keeps the removed menus and the old sharing wording out of both languages", () => {
    const removed = ["nav.workers", "nav.allocations", "nav.benchmarks", "pages.workers", "pages.allocations", "pages.benchmarks"];
    expect(removed.filter((key) => english.has(key) || portuguese.has(key))).toEqual([]);
    const wording = /shar(e|ed|ing)\b|compartilh/i;
    const hits = [...english, ...portuguese].filter(([key, text]) => NEW_GROUPS.some((group) => key.startsWith(`${group}.`)) && wording.test(text)).map(([key]) => key);
    expect(hits).toEqual([]);
  });

  it("shows the use scope as the spec words it", () => {
    expect(english.get("detail.settings.useScope")?.replace("{{scope}}", english.get("useScope.owner") ?? "")).toBe("Use scope: Owner only");
    expect(portuguese.get("detail.settings.useScope")?.replace("{{scope}}", portuguese.get("useScope.cluster") ?? "")).toBe("Escopo de uso: todo o cluster");
    expect(english.get("pause.byOwner")).toBe("GPU supply paused by the owner");
    expect(english.get("pause.byAdmin")).toBe("Use paused by the administrator");
  });

});

describe.each([
  ["es-ES", esES],
  ["zh-CN", zhCN],
])("Pleiades Panel text completeness in %s", (_name, locale) => {
  const translated = new Map(leaves(locale.pleiades as Tree));

  it("holds every key of English, with the same placeholders and no empty text", () => {
    const missing = [...english.keys()].filter((key) => !translated.has(key));
    const mismatched = [...english].filter(([key, text]) => placeholders(text) !== placeholders(translated.get(key) ?? ""));
    expect(missing).toEqual([]);
    expect(mismatched.map(([key]) => key)).toEqual([]);
    expect([...translated].filter(([, text]) => text.trim() === "").map(([key]) => key)).toEqual([]);
  });

  it("translates every Error_Code of the Gateway routes and worker_updating", () => {
    const codes = [...gatewayCodes(), "worker_updating"];
    expect(codes.filter((code) => !translated.get(`errors.${code}`)?.trim())).toEqual([]);
  });
});
