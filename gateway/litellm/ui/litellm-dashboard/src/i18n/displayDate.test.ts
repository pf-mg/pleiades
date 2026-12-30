import { describe, expect, it } from "vitest";
import { displayDate, displayTime, displayTimestamp } from "./displayDate";

describe("dashboard date display", () => {
  const date = new Date(2026, 11, 12, 13, 45, 23);

  it("formats dates and clocks in Portuguese regardless of the browser locale", () => {
    expect(displayDate(date, "pt-BR")).toBe("12 de dez. de 2026");
    expect(displayTime(date, "pt-BR")).toBe("13:45");
    expect(displayTimestamp(date, "pt-BR")).toBe("12 de dez. de 2026, 13:45:23");
  });

  it("formats English with the en-US conventions regardless of the browser locale", () => {
    const timeOptions = { hour: "2-digit", minute: "2-digit" } as const;
    expect(displayDate(date, "en-US")).toBe(date.toLocaleDateString("en-US"));
    expect(displayTime(date, "en-US")).toBe(date.toLocaleTimeString("en-US", timeOptions));
    expect(displayTimestamp(date, "en-US")).toBe(date.toLocaleString("en-US"));
  });

  it("formats Spanish and Chinese with their own conventions", () => {
    expect(displayDate(date, "es-ES")).toBe(
      new Intl.DateTimeFormat("es-ES", { year: "numeric", month: "short", day: "numeric" }).format(date),
    );
    expect(displayDate(date, "zh-CN")).toBe(
      new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "short", day: "numeric" }).format(date),
    );
  });
});
