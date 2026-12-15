import { backendBaseUrl } from "./credits";

/**
 * The prompts a researcher can rewrite for one simulation.
 *
 * The text of every default lives in the backend (backend/utils/prompts.py)
 * and is fetched from /api/prompts, so the editor always prefills with exactly
 * what an unedited run sends. An experiment stores only the prompts it changed,
 * under experiment_data.prompts, keyed by prompt id.
 */

export interface PromptVariable {
  name: string;
  description: string;
  /** Leaving a required variable out means the model never sees that value. */
  required: boolean;
}

export interface EditablePrompt {
  id: string;
  group: "participant" | "evaluator";
  role: "system" | "user";
  label: string;
  description: string;
  default: string;
  variables: PromptVariable[];
}

export interface PromptCatalog {
  prompts: EditablePrompt[];
  max_chars: number;
}

/** experiment_data.prompts: prompt id -> the experiment's own text. */
export type PromptOverrides = Record<string, string>;

let catalogRequest: Promise<PromptCatalog> | null = null;

/** The editable prompts with their defaults. Fetched once per page load. */
export function fetchPromptCatalog(): Promise<PromptCatalog> {
  if (!catalogRequest) {
    catalogRequest = fetch(`${backendBaseUrl()}/api/prompts`)
      .then(async (res) => {
        if (!res.ok) throw new Error(`Could not load prompts (${res.status})`);
        return (await res.json()) as PromptCatalog;
      })
      .catch((err) => {
        // Let the next attempt try again rather than caching the failure.
        catalogRequest = null;
        throw err;
      });
  }
  return catalogRequest;
}

/**
 * Keep only real overrides: a prompt that is blank or identical to its default
 * is dropped, so unedited experiments keep tracking the defaults as they evolve.
 */
export function cleanOverrides(overrides: PromptOverrides, catalog: PromptCatalog | null): PromptOverrides {
  const cleaned: PromptOverrides = {};
  for (const [id, text] of Object.entries(overrides || {})) {
    if (typeof text !== "string" || !text.trim()) continue;
    const prompt = catalog?.prompts.find((p) => p.id === id);
    if (catalog && !prompt) continue;
    if (prompt && text === prompt.default) continue;
    cleaned[id] = text;
  }
  return cleaned;
}

/** Read experiment_data.prompts defensively: older experiments have none. */
export function readStoredOverrides(value: unknown): PromptOverrides {
  if (!value || typeof value !== "object" || Array.isArray(value)) return {};
  const out: PromptOverrides = {};
  for (const [id, text] of Object.entries(value as Record<string, unknown>)) {
    if (typeof text === "string" && text.trim()) out[id] = text;
  }
  return out;
}

/** Fill {{name}} placeholders the same way the backend does. */
export function renderTemplate(template: string, values: Record<string, string>): string {
  let text = template;
  for (const [name, value] of Object.entries(values)) {
    text = text.split(`{{${name}}}`).join(value);
  }
  return text;
}

/** The required variables a template no longer mentions. */
export function missingVariables(prompt: EditablePrompt, text: string): PromptVariable[] {
  return prompt.variables.filter((v) => v.required && !text.includes(`{{${v.name}}}`));
}
