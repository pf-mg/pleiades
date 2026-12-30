export const AUTO_MODEL_ID = "auto";
export const AUTO_LABEL = "Auto";

export type ModelRef = string | { readonly id: string; readonly name?: string };

export function modelLabel(model: ModelRef): string {
  const id = typeof model === "string" ? model : model.id;
  if (id === AUTO_MODEL_ID) return AUTO_LABEL;
  return typeof model === "string" ? model : (model.name ?? model.id);
}
