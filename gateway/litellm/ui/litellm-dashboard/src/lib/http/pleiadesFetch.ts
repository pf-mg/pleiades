import { resolveRequestUrl } from "./resolveApiBase";
import { getAuthHeaderName, getAuthToken, getRequestBaseUrl } from "./runtime";

export class PleiadesApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(message: string, status: number, code: string, details: Record<string, unknown>) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export type Method = "GET" | "POST" | "PUT" | "DELETE";

const parseErrorBody = (raw: string): { code: string; message: string; details: Record<string, unknown> } => {
  try {
    const body = JSON.parse(raw) as { error?: unknown; message?: unknown; details?: unknown };
    const details = body.details && typeof body.details === "object" ? (body.details as Record<string, unknown>) : {};
    return {
      code: typeof body.error === "string" ? body.error : "error",
      message: typeof body.message === "string" ? body.message : "",
      details,
    };
  } catch {
    return { code: "error", message: raw, details: {} };
  }
};

export async function pleiadesFetch<T>(method: Method, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = getAuthToken();
  if (token) headers[getAuthHeaderName()] = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const url = resolveRequestUrl(path, { registeredBase: getRequestBaseUrl(), pageOrigin: globalThis.location?.origin });
  const response = await fetch(url, {
    method,
    headers,
    credentials: "same-origin",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const raw = await response.text();
  if (!response.ok) {
    const error = parseErrorBody(raw);
    throw new PleiadesApiError(error.message || `HTTP ${response.status}`, response.status, error.code, error.details);
  }
  return (raw ? JSON.parse(raw) : {}) as T;
}

export interface PleiadesDownload {
  blob: Blob;
  /** The Gateway cut the export at its row limit. */
  truncated: boolean;
}

/** GET a file (the CSV export) with the same authentication as ``pleiadesFetch``. */
export async function pleiadesDownload(path: string): Promise<PleiadesDownload> {
  const headers: Record<string, string> = { Accept: "text/csv" };
  const token = getAuthToken();
  if (token) headers[getAuthHeaderName()] = `Bearer ${token}`;
  const url = resolveRequestUrl(path, { registeredBase: getRequestBaseUrl(), pageOrigin: globalThis.location?.origin });
  const response = await fetch(url, { method: "GET", headers, credentials: "same-origin" });
  if (!response.ok) {
    const error = parseErrorBody(await response.text());
    throw new PleiadesApiError(error.message || `HTTP ${response.status}`, response.status, error.code, error.details);
  }
  return { blob: await response.blob(), truncated: response.headers.get("x-pleiades-truncated") === "true" };
}