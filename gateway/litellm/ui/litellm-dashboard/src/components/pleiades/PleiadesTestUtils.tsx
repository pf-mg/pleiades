import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { NuqsTestingAdapter, type OnUrlUpdateFunction } from "nuqs/adapters/testing";
import type { ReactElement } from "react";
import { vi } from "vitest";
import "@/i18n/i18n";

export interface RecordedCall {
  method: string;
  url: string;
  body: unknown;
}

export type Responder = (call: RecordedCall) => { status?: number; body: unknown } | undefined;

export function stubFetch(responder: Responder): RecordedCall[] {
  const calls: RecordedCall[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
      const call: RecordedCall = {
        method: init?.method ?? "GET",
        url: new URL(String(input), "http://localhost").pathname + new URL(String(input), "http://localhost").search,
        body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined,
      };
      calls.push(call);
      const answer = responder(call) ?? { status: 404, body: { error: "not_found", message: "no stub", details: {} } };
      return new Response(JSON.stringify(answer.body), {
        status: answer.status ?? 200,
        headers: { "content-type": "application/json" },
      });
    }),
  );
  return calls;
}

export interface RenderOptions {
  searchParams?: string | Record<string, string>;
  onUrlUpdate?: OnUrlUpdateFunction;
}

export function renderWithClient(ui: ReactElement, options: RenderOptions = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <NuqsTestingAdapter searchParams={options.searchParams} onUrlUpdate={options.onUrlUpdate} hasMemory>
      <QueryClientProvider client={client}>{ui}</QueryClientProvider>
    </NuqsTestingAdapter>,
  );
}
