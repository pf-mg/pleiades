import { describe, expect, it } from "vitest";
import { optionsFromForm, optionsToForm, type LlamacppOptionSpec } from "./llamacppOptions";

const SPECS: Record<string, LlamacppOptionSpec> = {
  temp: { type: "float", min: 0, max: 5 },
  top_k: { type: "int", min: 0, max: 1000 },
  jinja: { type: "bool" },
  flash_attn: { type: "enum", values: ["on", "off", "auto"] },
};

describe("optionsFromForm", () => {
  it("turns the typed fields into typed values and skips the empty ones", () => {
    expect(optionsFromForm({ temp: "0.6", top_k: "20", jinja: "true", flash_attn: "auto", ignored: "" }, SPECS)).toEqual({
      temp: 0.6,
      top_k: 20,
      jinja: true,
      flash_attn: "auto",
    });
  });

  it.each([
    { temp: "9" },
    { temp: "abc" },
    { top_k: "1.5" },
    { top_k: "-1" },
    { jinja: "yes" },
    { flash_attn: "maybe" },
    { unknown: "1" },
  ])("refuses %j", (values) => {
    expect(optionsFromForm(values, SPECS)).toBe("invalid");
  });

  it("round-trips saved options through the form", () => {
    const saved = { temp: 0.6, jinja: false, flash_attn: "on" };
    expect(optionsFromForm(optionsToForm(saved), SPECS)).toEqual(saved);
    expect(optionsToForm(undefined)).toEqual({});
  });
});
