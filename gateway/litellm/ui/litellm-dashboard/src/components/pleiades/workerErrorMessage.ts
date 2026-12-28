import { bytesToGigabytes } from "@/lib/pleiades/workerDetailLogic";

export const UNKNOWN_ERROR_KEY = "pleiades.errors.unknown";
export const ERROR_KEY_PREFIX = "pleiades.errors.";

export interface ErrorFormats {
  gigabytes: (value: number) => string;
  duration: (seconds: number) => string;
}

export interface ErrorView {
  key: string;
  values: Record<string, string | number>;
  code: string;
  known: boolean;
}

const MISSING = "-";

const asNumber = (value: unknown): number | null => (typeof value === "number" && Number.isFinite(value) ? value : null);
const asText = (value: unknown): string => (typeof value === "string" && value !== "" ? value : MISSING);

const bytesText = (value: unknown, formats: ErrorFormats): string => {
  const bytes = asNumber(value);
  return bytes === null ? MISSING : formats.gigabytes(bytesToGigabytes(bytes));
};

const gigabytesText = (value: unknown, formats: ErrorFormats): string => {
  const gigabytes = asNumber(value);
  return gigabytes === null ? MISSING : formats.gigabytes(gigabytes);
};

export function workerErrorMessage(
  code: string,
  details: Record<string, unknown>,
  known: (key: string) => boolean,
  formats: ErrorFormats,
): ErrorView {
  const key = `${ERROR_KEY_PREFIX}${code}`;
  const remaining = asNumber(details.remaining_seconds);
  const isKnown = known(key);
  return {
    key: isKnown ? key : UNKNOWN_ERROR_KEY,
    known: isKnown,
    code,
    values: {
      model: asText(details.model),
      version: asText(details.agent_version),
      download: bytesText(details.download_bytes, formats),
      free: bytesText(details.disk_free_bytes, formats),
      reserve: bytesText(details.storage_reserve_bytes, formats),
      vram: gigabytesText(details.vram_gb, formats),
      usable: gigabytesText(details.usable_gb, formats),
      remaining: remaining === null ? MISSING : formats.duration(remaining),
    },
  };
}
