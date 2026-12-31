import type { BackendInstance, BackendKind } from "./types";

export const BACKENDS_PATH = "/pleiades/admin/backends";
export const BACKEND_KINDS: readonly BackendKind[] = ["chat", "ocr", "speech"];

export const backendPath = (backendId: string): string => `${BACKENDS_PATH}/${encodeURIComponent(backendId)}`;
export const instancesPath = (backendId: string): string => `${backendPath(backendId)}/instances`;
export const instancePath = (backendId: string, instanceId: string): string =>
  `${instancesPath(backendId)}/${encodeURIComponent(instanceId)}`;
export const instanceSyncPath = (backendId: string, instanceId: string): string => `${instancePath(backendId, instanceId)}/sync`;
export const instanceModelsPath = (backendId: string, instanceId: string): string => `${instancePath(backendId, instanceId)}/models`;

export interface InstanceForm {
  baseUrl: string;
  concurrency: string;
  apiKey: string;
  removeKey: boolean;
}

export interface InstanceUpdatePayload {
  base_url?: string;
  concurrency_limit?: number;
  api_key?: string | null;
}

export const formOf = (instance: BackendInstance): InstanceForm => ({
  baseUrl: instance.base_url,
  concurrency: String(instance.concurrency_limit),
  apiKey: "",
  removeKey: false,
});

export const isHttpUrl = (url: string): boolean => url.trim().toLowerCase().startsWith("http://");

export const parseConcurrency = (value: string): number | null => {
  const text = value.trim();
  if (!/^\d+$/.test(text)) return null;
  const parsed = Number(text);
  return parsed >= 1 ? parsed : null;
};

/**
 * The body of `PUT .../instances/{id}`: only the fields that differ from the stored instance. A typed key replaces the
 * stored one, "remove the key" sends null, and an empty key field leaves the stored key alone.
 */
export const updatePayload = (instance: BackendInstance, form: InstanceForm): InstanceUpdatePayload => {
  const payload: InstanceUpdatePayload = {};
  const url = form.baseUrl.trim();
  if (url !== "" && url !== instance.base_url) payload.base_url = url;
  const concurrency = parseConcurrency(form.concurrency);
  if (concurrency !== null && concurrency !== instance.concurrency_limit) payload.concurrency_limit = concurrency;
  const key = form.apiKey.trim();
  if (key !== "") payload.api_key = key;
  else if (form.removeKey && instance.has_api_key) payload.api_key = null;
  return payload;
};

export interface NewInstanceForm {
  kind: BackendKind;
  baseUrl: string;
  concurrency: string;
  apiKey: string;
}

export const newInstancePayload = (form: NewInstanceForm) => {
  const key = form.apiKey.trim();
  return {
    kind: form.kind,
    base_url: form.baseUrl.trim(),
    concurrency_limit: parseConcurrency(form.concurrency) ?? 1,
    ...(key === "" ? {} : { api_key: key }),
  };
};

export const canAddInstance = (form: NewInstanceForm): boolean =>
  form.baseUrl.trim() !== "" && parseConcurrency(form.concurrency) !== null;

export const STATE_AVAILABLE = "available";
export const STATE_BLOCKED = "blocked";
export const EMPTY_NEW_INSTANCE: NewInstanceForm = { kind: "chat", baseUrl: "", concurrency: "4", apiKey: "" };

export const canApprove = (state: string | null): boolean => state !== "available";
export const canBlock = (state: string | null, reason: string): boolean => state !== "blocked" && reason.trim() !== "";
