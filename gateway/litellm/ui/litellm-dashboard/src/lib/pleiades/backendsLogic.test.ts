import { describe, expect, it } from "vitest";
import { canAddInstance, canApprove, canBlock, formOf, newInstancePayload, parseConcurrency, updatePayload } from "./backendsLogic";
import type { BackendInstance } from "./types";

const INSTANCE: BackendInstance = {
  id: "i1",
  backend_id: "b1",
  kind: "chat",
  base_url: "https://llm.example.test/v1",
  concurrency_limit: 4,
  has_api_key: true,
  insecure_channel: false,
  state: "available",
  last_probe_at: null,
  last_error: null,
  in_flight: 0,
  breaker_open: false,
  models: [],
};

describe("updatePayload", () => {
  it("sends nothing while the form equals the stored instance", () => {
    expect(updatePayload(INSTANCE, formOf(INSTANCE))).toEqual({});
  });

  it("sends only the fields that changed, with the URL trimmed", () => {
    const form = { ...formOf(INSTANCE), baseUrl: "  http://other.example.test/v1 ", concurrency: "9" };
    expect(updatePayload(INSTANCE, form)).toEqual({ base_url: "http://other.example.test/v1", concurrency_limit: 9 });
  });

  it("keeps the stored key when the key field is empty and replaces it when a key is typed", () => {
    expect(updatePayload(INSTANCE, { ...formOf(INSTANCE), apiKey: "  " })).not.toHaveProperty("api_key");
    expect(updatePayload(INSTANCE, { ...formOf(INSTANCE), apiKey: " sk-new " })).toEqual({ api_key: "sk-new" });
  });

  it("removes the key with null only when one is stored, and a typed key wins over the removal", () => {
    expect(updatePayload(INSTANCE, { ...formOf(INSTANCE), removeKey: true })).toEqual({ api_key: null });
    expect(updatePayload({ ...INSTANCE, has_api_key: false }, { ...formOf(INSTANCE), removeKey: true })).toEqual({});
    expect(updatePayload(INSTANCE, { ...formOf(INSTANCE), removeKey: true, apiKey: "sk-new" })).toEqual({ api_key: "sk-new" });
  });

  it("ignores a concurrency that is not a positive whole number", () => {
    for (const bad of ["", "0", "-2", "1.5", "abc"]) {
      expect(updatePayload(INSTANCE, { ...formOf(INSTANCE), concurrency: bad })).toEqual({});
    }
  });
});

describe("new instance form", () => {
  it("builds the payload without an api_key when the field is empty", () => {
    const form = { kind: "ocr" as const, baseUrl: " https://ocr.example.test ", concurrency: "2", apiKey: "" };
    expect(newInstancePayload(form)).toEqual({ kind: "ocr", base_url: "https://ocr.example.test", concurrency_limit: 2 });
    expect(newInstancePayload({ ...form, apiKey: " k " })).toHaveProperty("api_key", "k");
  });

  it("needs a URL and a positive concurrency", () => {
    const form = { kind: "chat" as const, baseUrl: "https://x.example.test", concurrency: "1", apiKey: "" };
    expect(canAddInstance(form)).toBe(true);
    expect(canAddInstance({ ...form, baseUrl: " " })).toBe(false);
    expect(canAddInstance({ ...form, concurrency: "0" })).toBe(false);
  });

  it.each([
    ["3", 3],
    [" 12 ", 12],
    ["0", null],
    ["x", null],
  ])("parses concurrency %j", (text, expected) => {
    expect(parseConcurrency(text)).toBe(expected);
  });
});

describe("model actions", () => {
  it("approves any model that is not available yet", () => {
    expect(canApprove("pending_approval")).toBe(true);
    expect(canApprove("blocked")).toBe(true);
    expect(canApprove("available")).toBe(false);
  });

  it("blocks only with a reason and only a model that is not blocked", () => {
    expect(canBlock("available", "")).toBe(false);
    expect(canBlock("available", "  ")).toBe(false);
    expect(canBlock("available", "reviewed")).toBe(true);
    expect(canBlock("blocked", "reviewed")).toBe(false);
  });
});
