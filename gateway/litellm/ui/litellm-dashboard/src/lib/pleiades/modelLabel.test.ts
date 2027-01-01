import { describe, expect, it } from "vitest";
import { modelLabel } from "./modelLabel";

const seeded = (seed: number) => () => {
  seed = (seed * 1664525 + 1013904223) % 4294967296;
  return seed / 4294967296;
};

const ALPHABET = "abcdefghijklmnopqrstuvwxyzAUTO-_/.:0123456789 ";

const randomText = (next: () => number): string =>
  Array.from({ length: Math.floor(next() * 14) }, () => ALPHABET[Math.floor(next() * ALPHABET.length)]).join("");

describe("modelLabel", () => {
  it("names the Auto model by its identifier, in any casing of the name", () => {
    expect(modelLabel("auto")).toBe("Auto");
    expect(modelLabel({ id: "auto" })).toBe("Auto");
    expect(modelLabel({ id: "auto", name: "automatic" })).toBe("Auto");
  });

  it("does not change a model that merely contains the letters auto", () => {
    expect(modelLabel("my-auto-tuner")).toBe("my-auto-tuner");
    expect(modelLabel("Auto")).toBe("Auto");
    expect(modelLabel("AUTO")).toBe("AUTO");
    expect(modelLabel("auto ")).toBe("auto ");
    expect(modelLabel({ id: "x", name: "auto" })).toBe("auto");
  });

  // Validates: Requirements 7.1, 7.2, 7.3, 7.4, 7.5, 7.6
  it("Property 6: returns Auto if and only if the identifier is exactly auto, otherwise the name or identifier unchanged", () => {
    const next = seeded(20260630);
    for (let run = 0; run < 200; run += 1) {
      const id = next() < 0.2 ? "auto" : randomText(next);
      const name = next() < 0.5 ? undefined : randomText(next);
      const label = modelLabel({ id, name });
      if (id === "auto") expect(label).toBe("Auto");
      else expect(label).toBe(name ?? id);
      expect(modelLabel(id)).toBe(id === "auto" ? "Auto" : id);
    }
  });
});
