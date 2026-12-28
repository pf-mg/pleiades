import { describe, expect, it } from "vitest";
import { UNKNOWN_ERROR_KEY, workerErrorMessage } from "./workerErrorMessage";

const formats = { gigabytes: (value: number) => `${value.toFixed(1)} GB`, duration: (seconds: number) => `${seconds}s` };
const known = (keys: string[]) => (key: string) => keys.includes(key);

describe("workerErrorMessage", () => {
  it("maps a known code to its pleiades.errors key", () => {
    const view = workerErrorMessage("cloud_model", { model: "x-cloud" }, known(["pleiades.errors.cloud_model"]), formats);
    expect(view.key).toBe("pleiades.errors.cloud_model");
    expect(view.known).toBe(true);
    expect(view.values.model).toBe("x-cloud");
  });

  it("falls back to the generic message and keeps the code as detail for an unknown code", () => {
    const view = workerErrorMessage("brand_new_code", {}, known([]), formats);
    expect(view.key).toBe(UNKNOWN_ERROR_KEY);
    expect(view.known).toBe(false);
    expect(view.code).toBe("brand_new_code");
  });

  it("formats the disk figures of insufficient_disk from bytes", () => {
    const view = workerErrorMessage(
      "insufficient_disk",
      { download_bytes: 2 * 1024 ** 3, disk_free_bytes: 1024 ** 3, storage_reserve_bytes: 512 * 1024 ** 2 },
      known(["pleiades.errors.insufficient_disk"]),
      formats,
    );
    expect(view.values).toMatchObject({ download: "2.0 GB", free: "1.0 GB", reserve: "0.5 GB" });
  });

  it("formats the remaining time of already_paused and marks missing figures", () => {
    const view = workerErrorMessage("already_paused", { remaining_seconds: 90 }, known(["pleiades.errors.already_paused"]), formats);
    expect(view.values.remaining).toBe("90s");
    expect(view.values.download).toBe("-");
  });

  it("ignores figures of the wrong type", () => {
    const view = workerErrorMessage("x", { download_bytes: "big", model: 3 }, known([]), formats);
    expect(view.values.download).toBe("-");
    expect(view.values.model).toBe("-");
  });
});
