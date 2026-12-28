import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import "@/i18n/i18n";
import type { PauseInfo } from "@/lib/pleiades/types";
import { PauseIndicator } from "./PauseIndicator";

const START = new Date("2030-01-02T10:00:00Z").getTime();

const pause = (overrides: Partial<PauseInfo> = {}): PauseInfo => ({
  paused_by: "owner",
  started_at: "2030-01-02T09:00:00Z",
  paused_until: "2030-01-02T11:30:00Z",
  duration_seconds: 7200,
  remaining_seconds: 5400,
  ...overrides,
});

beforeEach(() => {
  vi.useFakeTimers({ now: START });
});

afterEach(() => {
  vi.useRealTimers();
});

describe("PauseIndicator", () => {
  it("shows an icon, who paused and the time left, from the figure of the Gateway", () => {
    render(<PauseIndicator pause={pause()} fetchedAt={START} />);
    const indicator = screen.getByTestId("pause-indicator");
    expect(screen.getByTestId("pause-icon")).toBeInTheDocument();
    expect(indicator).toHaveTextContent("GPU supply paused by the owner");
    expect(indicator).toHaveTextContent("1 hr, 30 min left");
  });

  it("names the administrator when an administrator paused", () => {
    render(<PauseIndicator pause={pause({ paused_by: "admin" })} fetchedAt={START} />);
    expect(screen.getByTestId("pause-indicator")).toHaveTextContent("Use paused by the administrator");
  });

  it("counts down between refreshes", () => {
    render(<PauseIndicator pause={pause()} fetchedAt={START} />);
    act(() => {
      vi.advanceTimersByTime(10 * 60 * 1000);
    });
    expect(screen.getByTestId("pause-indicator")).toHaveTextContent("1 hr, 20 min left");
  });

  it("corrects itself at a refresh that brings a different remaining time", () => {
    const { rerender } = render(<PauseIndicator pause={pause()} fetchedAt={START} />);
    act(() => {
      vi.advanceTimersByTime(10 * 60 * 1000);
    });
    expect(screen.getByTestId("pause-indicator")).toHaveTextContent("1 hr, 20 min left");
    rerender(<PauseIndicator pause={pause({ remaining_seconds: 3000 })} fetchedAt={Date.now()} />);
    expect(screen.getByTestId("pause-indicator")).toHaveTextContent("50 min left");
  });

  it("never shows a negative time when the countdown passes the deadline before the next refresh", () => {
    render(<PauseIndicator pause={pause({ remaining_seconds: 60 })} fetchedAt={START} />);
    act(() => {
      vi.advanceTimersByTime(5 * 60 * 1000);
    });
    expect(screen.getByTestId("pause-indicator")).not.toHaveTextContent("-");
  });
});
