import { describe, expect, it } from "vitest";
import { ollamaStatusParts, type OllamaInstallerStatus } from "./InstallWorkerCard";

const t = (key: string, options?: Record<string, string>) => `${key}${options ? JSON.stringify(options) : ""}`;
const formatDate = (value: string | null) => `date(${value})`;

const status = (overrides: Partial<OllamaInstallerStatus>): OllamaInstallerStatus => ({
  tag: null,
  size: null,
  published_at: null,
  fetched_at: null,
  last_check_at: null,
  last_result: null,
  last_cause: null,
  check_enabled: true,
  ...overrides,
});

describe("ollamaStatusParts", () => {
  it("shows only the not-available text when the store is empty", () => {
    expect(ollamaStatusParts(status({}), t, formatDate)).toEqual(["pleiades.workers.install.ollamaNone"]);
  });

  it("shows the tag and last check date when available", () => {
    const parts = ollamaStatusParts(status({ tag: "v1", last_check_at: "2030-01-02", last_result: "updated" }), t, formatDate);
    expect(parts).toEqual(["v1", 'pleiades.workers.install.ollamaChecked{"when":"date(2030-01-02)"}']);
  });

  it("shows the failure cause instead of the check date when the last check failed", () => {
    const parts = ollamaStatusParts(
      status({ tag: "v1", last_check_at: "2030-01-02", last_result: "failed", last_cause: "network" }),
      t,
      formatDate,
    );
    expect(parts).toEqual(["v1", 'pleiades.workers.install.ollamaFailed{"cause":"network"}']);
  });

  it("falls back to a dash when a failure has no cause", () => {
    const parts = ollamaStatusParts(status({ last_result: "failed" }), t, formatDate);
    expect(parts[1]).toBe('pleiades.workers.install.ollamaFailed{"cause":"-"}');
  });

  it("appends the check-off note when the weekly check is disabled", () => {
    const parts = ollamaStatusParts(status({ check_enabled: false }), t, formatDate);
    expect(parts).toEqual(["pleiades.workers.install.ollamaNone", "pleiades.workers.install.ollamaCheckOff"]);
  });
});
