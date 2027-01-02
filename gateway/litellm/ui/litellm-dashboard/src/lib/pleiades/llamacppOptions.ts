export type LlamacppOptionSpec =
  | { type: "int" | "float"; min: number; max: number }
  | { type: "enum"; values: string[] }
  | { type: "bool" };

export interface LlamacppSettings {
  builds: string[];
  options: Record<string, LlamacppOptionSpec>;
}

export type LlamacppOptionValue = string | number | boolean;

export const optionsToForm = (options: Record<string, LlamacppOptionValue> | undefined): Record<string, string> =>
  Object.fromEntries(Object.entries(options ?? {}).map(([key, value]) => [key, String(value)]));

export const optionsFromForm = (
  values: Record<string, string>,
  specs: Record<string, LlamacppOptionSpec>,
): Record<string, LlamacppOptionValue> | "invalid" => {
  const result: Record<string, LlamacppOptionValue> = {};
  for (const [key, raw] of Object.entries(values)) {
    const text = raw.trim();
    if (text === "") continue;
    const spec = specs[key];
    if (!spec) return "invalid";
    if (spec.type === "bool") {
      if (text !== "true" && text !== "false") return "invalid";
      result[key] = text === "true";
    } else if (spec.type === "enum") {
      if (!spec.values.includes(text)) return "invalid";
      result[key] = text;
    } else {
      const value = Number(text);
      const whole = spec.type === "int" ? Number.isInteger(value) : true;
      if (!Number.isFinite(value) || !whole || value < spec.min || value > spec.max) return "invalid";
      result[key] = value;
    }
  }
  return result;
};
